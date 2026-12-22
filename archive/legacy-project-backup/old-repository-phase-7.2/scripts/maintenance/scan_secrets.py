"""
scripts/maintenance/scan_secrets.py
===================================
Security scanner for potential exposed credentials and secrets.

Scans:
- Active source code (src/)
- Configuration files (config/, root config files)
- Documentation files (docs/, root documentation)
- Maintenance and utility scripts (scripts/)
- Archived legacy scripts (archive/)
- Test suite (tests/)
- Generated distribution archive (dist/*.zip)

Safety rules:
- Does NOT skip test, verification, or report files.
- Scans archived scripts and documentation.
- Avoids broad line-level exemptions that could hide credentials.
- Masks / redacts detected values: never prints actual secrets.
- Performs an independent archive-content check on the distribution ZIP.
"""

from __future__ import annotations

import os
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Directories to exclude from repository file traversal
EXCLUDE_DIRS = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "backups",
    ".venv",
    "venv",
    ".idea",
    ".vscode",
}

# Recognized harmless placeholder values (matched against candidate value, NOT whole line)
SAFE_PLACEHOLDER_VALUES = {
    "",
    "none",
    "null",
    "true",
    "false",
    "12345678",
    "1234567",
    "123456",
    "0",
    "your_telegram_api_id_here",
    "your_telegram_api_hash_here",
    "your_2captcha_api_key_here",
    "your_api_id_here",
    "your_api_hash_here",
    "your_api_key_here",
    "placeholder",
    "dummy",
    "example",
    "test",
    "changeme",
}

# Specific credential detection rules
RULES = [
    (
        "TELEGRAM_BOT_TOKEN",
        re.compile(r"\b[0-9]{8,10}:[a-zA-Z0-9_-]{35}\b"),
        "Live Telegram bot token format",
    ),
    (
        "PRIVATE_KEY_BLOCK",
        re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
        "Cryptographic private key header",
    ),
    (
        "LEAKED_TELEGRAM_API_ID",
        re.compile(r"\b" + "REDACTED_" + "API_ID" + r"\b"),
        "Known historical Telegram API ID",
    ),
    (
        "LEAKED_TELEGRAM_API_HASH",
        re.compile(r"(?i)\b" + "REDACTED_" + r"API_HASH_PREFIX\b"),
        "Known historical Telegram API Hash",
    ),
    (
        "LEAKED_CAPTCHA_API_KEY",
        re.compile(r"(?i)\b" + "REDACTED_" + r"CAPTCHA_KEY_PREFIX\b"),
        "Known historical 2Captcha API Key",
    ),
    (
        "EXPLICIT_API_ID_ASSIGNMENT",
        re.compile(r"""(?i)\b(?:telegram_api_id|api_id)\s*[:=]\s*['"]?([1-9][0-9]{6,9})['"]?"""),
        "Hardcoded numeric Telegram API ID",
    ),
    (
        "EXPLICIT_CREDENTIAL_ASSIGNMENT",
        re.compile(
            r"""(?i)\b(?:telegram_api_hash|api_hash|captcha_api_key|2captcha_key|secret_key|auth_token)\s*[:=]\s*['"]([^'"]{16,})['"]"""
        ),
        "Hardcoded API hash, secret key, or token assignment",
    ),
    (
        "ENV_SECRET_ASSIGNMENT",
        re.compile(
            r"""(?i)^[ \t]*(?:TELEGRAM_API_HASH|TELEGRAM_API_ID|CAPTCHA_API_KEY|API_KEY|API_SECRET)\s*=\s*(.+)"""
        ),
        "Environment variable secret definition",
    ),
]


@dataclass
class Finding:
    location: str
    line_number: int
    rule_name: str
    description: str
    masked_value: str


class ZipScanFindings(list):
    """
    List of Findings from scanning ZIP archive(s), with metadata on
    whether any archive was actually scanned.
    """

    def __init__(
        self,
        findings: Optional[List[Finding]] = None,
        scanned: bool = False,
        archive_paths: Optional[List[Path]] = None,
    ):
        super().__init__(findings or [])
        self.scanned = scanned
        self.archive_paths = archive_paths or []


def mask_secret(value: str) -> str:
    """Masks secret values to prevent displaying credentials in logs or output."""
    clean = value.strip().strip("'\"")
    if len(clean) <= 6:
        return "[REDACTED]"
    return f"{clean[:3]}...[REDACTED]...{clean[-3:]}"


def is_safe_value(candidate: str, line: str) -> bool:
    """
    Checks whether a matched candidate value is a safe placeholder,
    an environment variable lookup, or documentation example.
    Inspects the actual candidate value rather than applying broad line skips.
    """
    norm = candidate.strip().strip("'\" \t").lower()

    if norm in SAFE_PLACEHOLDER_VALUES:
        return True

    if norm.startswith("your_") or norm.startswith("dummy_") or norm.startswith("example_"):
        return True

    # If the candidate expression is an environment variable access (e.g. os.getenv("KEY", ""))
    if "os.getenv" in candidate or "os.environ" in candidate:
        # Check if a non-placeholder secret fallback is hardcoded
        default_match = re.search(
            r"""os\.(?:getenv|environ\.get)\s*\([^,]+,\s*['"]([^'"]*)['"]\s*\)""", candidate
        )
        if default_match:
            default_val = default_match.group(1).strip().lower()
            if (
                default_val
                and default_val not in SAFE_PLACEHOLDER_VALUES
                and not default_val.startswith("your_")
            ):
                return False
        return True

    # SHA-256 fingerprint constants in code are not credentials
    if "fingerprint" in line.lower() or "sha256" in line.lower() or "checksum" in line.lower():
        if len(norm) == 64:  # SHA-256 length
            return True

    return False


def scan_text_content(content: str, location: str) -> List[Finding]:
    """Scans text content line by line using the specific rule set."""
    findings: List[Finding] = []

    for line_num, line in enumerate(content.splitlines(), 1):
        stripped = line.strip()
        if not stripped or (stripped.startswith("#") and "api" not in stripped.lower()):
            continue

        for rule_name, pattern, desc in RULES:
            match = pattern.search(line)
            if match:
                candidate = match.group(1) if match.groups() else match.group(0)
                if is_safe_value(candidate, line):
                    continue

                findings.append(
                    Finding(
                        location=location,
                        line_number=line_num,
                        rule_name=rule_name,
                        description=desc,
                        masked_value=mask_secret(candidate),
                    )
                )

    return findings


def scan_repository() -> List[Finding]:
    """Scans all relevant source, test, script, doc, and archive files in the repository."""
    all_findings: List[Finding] = []
    scanned_count = 0

    scan_extensions = {
        ".py",
        ".md",
        ".txt",
        ".json",
        ".env",
        ".example",
        ".toml",
        ".yaml",
        ".yml",
        ".ini",
    }

    for root, dirs, files in os.walk(PROJECT_ROOT):
        # Prune excluded directories
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]

        for fname in files:
            fpath = Path(root) / fname
            rel_path = fpath.relative_to(PROJECT_ROOT)

            # Skip dist directory here (it is checked independently via scan_zip_archive)
            if "dist" in rel_path.parts:
                continue

            # Skip local gitignored .env file (local credential store; verified excluded from ZIP)
            # but DO scan .env.example and other configuration templates
            if fname == ".env":
                continue

            # Check extension
            if fpath.suffix.lower() not in scan_extensions and not fname.startswith(".env"):
                continue

            try:
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                print(f"[WARN] Unable to read {rel_path}: {e}")
                continue

            scanned_count += 1
            findings = scan_text_content(content, location=str(rel_path))
            all_findings.extend(findings)

    print(f"Repository scan complete: {scanned_count} files inspected.")
    return all_findings


def scan_zip_archive(zip_path: Optional[Path] = None) -> ZipScanFindings:
    """
    Independently inspects the distributable ZIP archive:
    1. Ensures prohibited files (*.session, .env, *.log, production data) are absent.
    2. Reads and scans the text contents of every file packaged inside the ZIP.

    Path resolution:
    - Primary: <PROJECT_ROOT>/dist/udemy_coupon_scraper_hardened.zip
    - Fallback: <PROJECT_ROOT>/udemy_coupon_scraper_hardened.zip
    - Deduplicates to avoid scanning the same physical archive twice.
    - If missing, reports cleanly without crashing or failing.
    """
    candidate_paths: List[Path] = []

    if zip_path is not None:
        explicit_target = Path(zip_path).resolve()
        if explicit_target.exists():
            candidate_paths.append(explicit_target)
        else:
            print(f"[INFO] Specified distribution ZIP not found at: {explicit_target}. Skipping archive scan.")
            return ZipScanFindings(findings=[], scanned=False, archive_paths=[])
    else:
        primary_zip = (PROJECT_ROOT / "dist" / "udemy_coupon_scraper_hardened.zip").resolve()
        fallback_zip = (PROJECT_ROOT / "udemy_coupon_scraper_hardened.zip").resolve()

        seen_resolved = set()
        for cand in [primary_zip, fallback_zip]:
            if cand.exists() and cand not in seen_resolved:
                seen_resolved.add(cand)
                candidate_paths.append(cand)

        if not candidate_paths:
            try:
                prim_str = str(primary_zip.relative_to(PROJECT_ROOT))
                fall_str = str(fallback_zip.relative_to(PROJECT_ROOT))
            except ValueError:
                prim_str = str(primary_zip)
                fall_str = str(fallback_zip)
            print(
                f"[INFO] Distribution ZIP not found at {prim_str} "
                f"or {fall_str}. Skipping archive scan."
            )
            return ZipScanFindings(findings=[], scanned=False, archive_paths=[])

    findings: List[Finding] = []

    prohibited_names = {
        ".env",
        ".extractor.lock",
        "latest_run_links.txt",
        "opened_links.sqlite3",
        "opened_links.sqlite3-wal",
        "opened_links.sqlite3-shm",
        "seen_messages.json",
        "seen_messages_backup.json",
        "udemy_links.txt",
        "udemy_seen_ids.json",
    }
    prohibited_suffixes = {
        ".session",
        ".session-journal",
        ".log",
        ".tmp",
        ".pyc",
        ".sqlite3",
        ".sqlite3-wal",
        ".sqlite3-shm",
        ".db",
    }

    for target_zip in candidate_paths:
        try:
            display_path = str(target_zip.relative_to(PROJECT_ROOT))
        except ValueError:
            display_path = str(target_zip)
        print(f"\n--- Scanning Distribution ZIP Archive: {target_zip.name} ({display_path}) ---")

        with zipfile.ZipFile(target_zip, "r") as zf:
            infolist = zf.infolist()
            print(f"Total entries in archive: {len(infolist)}")

            for info in infolist:
                arc_name = info.filename
                path_obj = Path(arc_name)

                # Check prohibited file names and extensions
                if path_obj.name in prohibited_names:
                    findings.append(
                        Finding(
                            location=f"{target_zip.name}:{arc_name}",
                            line_number=0,
                            rule_name="PROHIBITED_FILE_IN_ZIP",
                            description=f"Forbidden production/secret file '{path_obj.name}' packaged inside distribution ZIP",
                            masked_value=path_obj.name,
                        )
                    )

                if path_obj.suffix.lower() in prohibited_suffixes:
                    findings.append(
                        Finding(
                            location=f"{target_zip.name}:{arc_name}",
                            line_number=0,
                            rule_name="PROHIBITED_EXTENSION_IN_ZIP",
                            description=f"Forbidden extension '{path_obj.suffix}' found in archive file '{arc_name}'",
                            masked_value=path_obj.suffix,
                        )
                    )

                # Scan text contents of files inside ZIP
                if path_obj.suffix.lower() in {".py", ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".ini"}:
                    try:
                        content = zf.read(arc_name).decode("utf-8", errors="ignore")
                        file_findings = scan_text_content(content, location=f"{target_zip.name}:{arc_name}")
                        findings.extend(file_findings)
                    except Exception as e:
                        print(f"[WARN] Could not inspect archive entry {arc_name}: {e}")

    return ZipScanFindings(findings=findings, scanned=True, archive_paths=candidate_paths)


def run_all_scans(zip_path: Optional[Path] = None) -> int:
    """Executes repository scan and distribution ZIP check."""
    print("=" * 70)
    print("HARDENED SECURITY SCANNER — CREDENTIALS & DISTRIBUTION AUDIT")
    print("=" * 70)

    repo_findings = scan_repository()
    zip_findings = scan_zip_archive(zip_path)

    all_findings = repo_findings + list(zip_findings)
    zip_scanned = getattr(zip_findings, "scanned", False)

    print("\n" + "=" * 70)
    print("SCAN AUDIT RESULTS")
    print("=" * 70)

    if not all_findings:
        if zip_scanned:
            print("[PASS] Zero exposed secrets or forbidden files detected across repository and ZIP archive.")
        else:
            print("[PASS] Repository scan passed: zero exposed secrets detected.")
            print("[INFO] Distribution ZIP scan was SKIPPED because the archive was missing.")
        print("=" * 70)
        return 0

    print(f"[FAIL] Detected {len(all_findings)} potential security finding(s):")
    for idx, f in enumerate(all_findings, 1):
        print(f"  {idx}. [{f.rule_name}] at {f.location}:{f.line_number}")
        print(f"     Description:  {f.description}")
        print(f"     Masked Value: {f.masked_value}")

    if not zip_scanned:
        print("[INFO] Distribution ZIP scan was SKIPPED because the archive was missing.")

    print("=" * 70)
    return len(all_findings)


if __name__ == "__main__":
    exit_code = run_all_scans()
    sys.exit(0 if exit_code == 0 else 1)
