"""
Phase 7.3 C2.2.3-A.1 — Test credential-value isolation (finding N-1).

Proves that the test process, test collection and child processes never load,
inherit or propagate Telegram API credentials from a developer's real data-root
``.env`` or operating-system environment, while synthetic credentials, missing
credential behaviour and production precedence (OS env > DPAPI > .env) remain
fully testable.

Security rules for this module:
* Only clearly synthetic sentinel values are used.
* Assertions compare presence, sources and synthetic sentinels only; no real
  credential value is ever read, compared, printed or logged.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

# Imported at collection time on purpose: this is exactly the import that leaked
# real credentials before C2.2.3-A.1 (Test 2 evidence is captured right here).
import config.settings as _collection_settings
from udemy_common import paths as _paths_mod
from udemy_common.env_config import (
    TelegramConfigurationError,
    resolve_telegram_credentials,
    validate_telegram_credentials,
)
from tests import conftest as _test_conftest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"

# Clearly synthetic sentinels (never real credentials).
SYNTHETIC_ENV_FILE_ID = "424200001"
SYNTHETIC_ENV_FILE_HASH = "c2231a1synthetic0000envfilehash0"
SYNTHETIC_OS_ID = "424200002"
SYNTHETIC_OS_HASH = "c2231a1synthetic00000osenvhash00"

# Snapshot of what collection-time configuration captured (Test 2).
_COLLECTION_SNAPSHOT = {
    "env_file": Path(_collection_settings.ENV_FILE),
    "source": _collection_settings.API_CREDENTIALS_SOURCE,
    "api_id_set": bool(_collection_settings.API_ID),
    "api_hash_set": bool(_collection_settings.API_HASH),
    "process_env_has_id": "TELEGRAM_API_ID" in os.environ,
    "process_env_has_hash": "TELEGRAM_API_HASH" in os.environ,
}

_CHILD_REPORT_CODE = (
    "import json, os, sys\n"
    "repo, src = sys.argv[1], sys.argv[2]\n"
    "sys.path[:0] = [src, repo]\n"
    "if sys.argv[3] == 'bootstrap':\n"
    "    import tests.conftest  # executes the C2.2.3-A.1 isolation bootstrap\n"
    "import config.settings as cs\n"
    "print(json.dumps({\n"
    "    'source': cs.API_CREDENTIALS_SOURCE,\n"
    "    'api_id_is_env_file_sentinel': str(cs.API_ID) == sys.argv[4],\n"
    "    'api_id_is_os_sentinel': str(cs.API_ID) == sys.argv[5],\n"
    "    'api_id_set': bool(cs.API_ID),\n"
    "    'api_hash_set': bool(cs.API_HASH),\n"
    "    'env_has_id': 'TELEGRAM_API_ID' in os.environ,\n"
    "    'env_has_hash': 'TELEGRAM_API_HASH' in os.environ,\n"
    "    'env_file_is_data_root_env': os.path.normcase(str(cs.ENV_FILE)) == os.path.normcase(str(cs.DATA_ROOT / '.env')),\n"
    "}))\n"
)


def _write_sentinel_env(data_root: Path) -> None:
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / ".env").write_text(
        f"TELEGRAM_API_ID={SYNTHETIC_ENV_FILE_ID}\n"
        f"TELEGRAM_API_HASH={SYNTHETIC_ENV_FILE_HASH}\n",
        encoding="utf-8",
    )


def _base_child_env(data_root: Path) -> dict:
    """Explicit child environment simulating a developer's machine."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        # Points the *real* data root at a synthetic folder whose .env holds sentinels.
        "UDEMY_DATA_DIR": str(data_root),
    }
    return env


def _run_child(env: dict, mode: str, cwd: Path) -> dict:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            _CHILD_REPORT_CODE,
            str(_REPO_ROOT),
            str(_SRC_DIR),
            mode,
            SYNTHETIC_ENV_FILE_ID,
            SYNTHETIC_OS_ID,
        ],
        cwd=str(cwd),
        env={**env, "UDEMY_DATA_DIR": env["UDEMY_DATA_DIR"]},  # explicit isolated data root required
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert proc.returncode == 0, f"child failed (exit {proc.returncode}); stderr tail: {proc.stderr[-400:]}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ── Bootstrap ordering ──────────────────────────────────────────────────────

def test_isolation_established_before_application_configuration_import():
    assert _test_conftest.CONFIG_SETTINGS_PREIMPORTED_AT_BOOTSTRAP is False
    assert _test_conftest.TEST_ENV_FILE_HOOK_VAR == _paths_mod.ENV_FILE_ENV_VAR
    assert not _test_conftest.TEST_ABSENT_ENV_FILE.exists()


# ── Test 1: real project .env isolation ─────────────────────────────────────

def test_real_project_env_file_is_never_selected_or_injected():
    real_env_file = _paths_mod.resolve_runtime_paths(environ={}).env_file
    assert os.path.normcase(str(_COLLECTION_SNAPSHOT["env_file"])) != os.path.normcase(str(real_env_file))

    import udemy_common.env_config as env_config_mod

    injected_sources = {
        os.path.normcase(src)
        for _value, src in getattr(env_config_mod, "_ENV_INJECTED_VALUES", {}).values()
    }
    assert os.path.normcase(str(real_env_file.resolve())) not in injected_sources


# ── Test 2: collection-time capture ─────────────────────────────────────────

def test_collection_time_configuration_captured_no_credentials():
    assert _COLLECTION_SNAPSHOT["source"] == "none"  # A.2: also rules out "dpapi" and "dpapi_error"
    assert _COLLECTION_SNAPSHOT["api_id_set"] is False and _COLLECTION_SNAPSHOT["api_hash_set"] is False
    assert _COLLECTION_SNAPSHOT["process_env_has_id"] is False
    assert _COLLECTION_SNAPSHOT["process_env_has_hash"] is False


@pytest.mark.parametrize("vector", ["data_root_env_file", "os_environment"])
def test_collection_time_import_cannot_capture_developer_credentials(tmp_path, vector):
    data_root = tmp_path / "developer_data_root"
    env = _base_child_env(data_root)
    data_root.mkdir(parents=True)
    if vector == "data_root_env_file":
        _write_sentinel_env(data_root)
    else:
        env["TELEGRAM_API_ID"] = SYNTHETIC_OS_ID
        env["TELEGRAM_API_HASH"] = SYNTHETIC_OS_HASH

    control = _run_child(env, "control", tmp_path)
    if vector == "data_root_env_file":
        assert control["source"] == "env_file" and control["api_id_is_env_file_sentinel"]
    else:
        assert control["source"] == "os_env" and control["api_id_is_os_sentinel"]

    protected = _run_child(env, "bootstrap", tmp_path)
    assert protected["source"] == "none"
    assert protected["api_id_set"] is False and protected["api_hash_set"] is False
    assert not protected["api_id_is_env_file_sentinel"] and not protected["api_id_is_os_sentinel"]
    assert protected["env_has_id"] is False and protected["env_has_hash"] is False
    assert protected["env_file_is_data_root_env"] is False


# ── Test 3: subprocess isolation ────────────────────────────────────────────

def test_child_process_inheriting_test_environment_sees_no_credentials(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_REPORT_CODE, str(_REPO_ROOT), str(_SRC_DIR), "control", "0", "0"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )  # no env= : inherits the test process environment
    assert proc.returncode == 0, f"stderr tail: {proc.stderr[-400:]}"
    child = json.loads(proc.stdout.strip().splitlines()[-1])
    assert child["env_has_id"] is False and child["env_has_hash"] is False
    assert child["source"] == "none"
    assert child["api_id_set"] is False and child["api_hash_set"] is False


def _is_os_environ(node: ast.AST) -> bool:
    return ast.unparse(node) == "os.environ"


def _expression_isolates_data_dir(node: ast.AST) -> bool:
    """
    True only if ``node`` builds a *whole* environment that carries the isolated
    data directory: a full copy of ``os.environ``, or a dict that sets
    UDEMY_DATA_DIR. Merely reading ``os.environ`` (e.g. PATH) does not count.
    """
    if isinstance(node, ast.Constant) and node.value is None:
        return True  # env=None: the child inherits the test process environment
    if _is_os_environ(node):
        return True
    if isinstance(node, ast.Dict):
        return any(
            _expression_isolates_data_dir(value) if key is None
            else isinstance(key, ast.Constant) and key.value == "UDEMY_DATA_DIR"
            for key, value in zip(node.keys, node.values)
        )
    if isinstance(node, ast.Call):
        name = ast.unparse(node.func)
        if name == "dict":
            return any(_expression_isolates_data_dir(arg) for arg in node.args) or any(
                kw.arg == "UDEMY_DATA_DIR" for kw in node.keywords
            )
        return name in {"os.environ.copy", "_base_child_env"}
    return False


def _env_is_isolated_in_scope(func: ast.AST, name: str, before_line: int) -> bool:
    """
    Replay the statements touching variable ``name`` in source order up to the
    child-process call, so a later removal of UDEMY_DATA_DIR is noticed.
    """

    def is_name(node):
        return isinstance(node, ast.Name) and node.id == name

    def is_data_dir(node):
        return isinstance(node, ast.Constant) and node.value == "UDEMY_DATA_DIR"

    steps = []
    for node in ast.walk(func):
        if getattr(node, "lineno", before_line) >= before_line:
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if is_name(target):
                    steps.append((node.lineno, node.col_offset, _expression_isolates_data_dir(node.value)))
                elif isinstance(target, ast.Subscript) and is_name(target.value) and is_data_dir(target.slice):
                    steps.append((node.lineno, node.col_offset, True))
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and is_name(target.value) and is_data_dir(target.slice):
                    steps.append((node.lineno, node.col_offset, False))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and is_name(node.func.value):
            removes = node.func.attr == "clear" or (
                node.func.attr == "pop" and node.args and is_data_dir(node.args[0])
            )
            if removes:
                steps.append((node.lineno, node.col_offset, False))
    return bool(steps) and max(steps)[2]


def _find_unisolated_child_environments(source: str) -> list:
    """Line numbers of child-process calls whose explicit ``env=`` is not provably isolated."""
    offenders = set()
    calls = {"run", "Popen", "call", "check_call", "check_output"}
    for func in ast.walk(ast.parse(source)):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        parameters = {arg.arg for arg in func.args.args + func.args.kwonlyargs}
        for node in ast.walk(func):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name not in calls:
                continue
            for kw in node.keywords:
                if kw.arg != "env":
                    continue
                if isinstance(kw.value, ast.Name):
                    # A helper's own ``env`` parameter cannot be judged from source; the
                    # audit hook in tests/conftest.py checks its actual value at run time.
                    ok = kw.value.id in parameters or _env_is_isolated_in_scope(func, kw.value.id, node.lineno)
                else:
                    ok = _expression_isolates_data_dir(kw.value)
                if not ok:
                    offenders.add(node.lineno)
    return sorted(offenders)


def test_every_explicit_subprocess_environment_in_tests_is_isolated():
    """
    Static guard: a test that hands a child process an explicit ``env=`` must copy
    the whole (sanitised) test ``os.environ`` or set UDEMY_DATA_DIR itself, and must
    not remove it again; otherwise the child would resolve the real data root.
    The run-time counterpart is ``CredentialIsolationGuard`` in tests/conftest.py.
    """
    offenders = [
        f"{path.relative_to(_REPO_ROOT)}:{line}"
        for path in sorted((_REPO_ROOT / "tests").rglob("*.py"))
        for line in _find_unisolated_child_environments(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"unisolated explicit subprocess env in: {offenders}"


@pytest.mark.parametrize(
    "build, isolated",
    [
        ("env = dict(os.environ)", True),
        ("env = os.environ.copy()", True),
        ("env = {**os.environ, 'EXTRA': '1'}", True),
        ("env = {'PATH': os.environ.get('PATH', ''), 'UDEMY_DATA_DIR': str(tmp)}", True),
        ("env = {'PATH': 'x'}\n    env['UDEMY_DATA_DIR'] = str(tmp)", True),
        ("env = dict(os.environ)\n    env.pop('UDEMY_DATA_DIR')\n    env['UDEMY_DATA_DIR'] = str(tmp)", True),
        ("env = {'PATH': os.environ.get('PATH', '')}", False),
        ("env = {'PATH': os.environ['PATH']}", False),
        ("env = {'PATH': 'x'}\n    env['UDEMY_ENV_FILE'] = 'absent'", False),
        ("env = {'NOTE': 'UDEMY_DATA_DIR and os.environ'}", False),
        ("env = dict(os.environ)\n    env.pop('UDEMY_DATA_DIR')\n    env.pop('UDEMY_ENV_FILE')", False),
        ("env = dict(os.environ)\n    del env['UDEMY_DATA_DIR']", False),
        ("env = os.environ.copy()\n    env.clear()", False),
        ("env = {k: v for k, v in os.environ.items() if k == 'PATH'}", False),
    ],
)
def test_static_guard_judges_the_environment_not_the_text(build, isolated):
    source = f"def test_x(tmp):\n    {build}\n    subprocess.run(['x'], env=env)\n"
    assert _find_unisolated_child_environments(source) == ([] if isolated else [source.count("\n")])


# ── Test 4: synthetic credential support ────────────────────────────────────

def test_synthetic_credentials_supported_from_os_env_and_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_API_ID", SYNTHETIC_OS_ID)
    monkeypatch.setenv("TELEGRAM_API_HASH", SYNTHETIC_OS_HASH)
    res_os = resolve_telegram_credentials(
        os_environ=os.environ, credentials_file=tmp_path / "absent.dpapi", env_file=tmp_path / "absent.env"
    )
    assert res_os.source == "os_env"
    assert res_os.api_id == int(SYNTHETIC_OS_ID) and res_os.api_hash == SYNTHETIC_OS_HASH

    env_root = tmp_path / "synthetic_root"
    _write_sentinel_env(env_root)
    res_file = resolve_telegram_credentials(
        os_environ={}, credentials_file=tmp_path / "absent.dpapi", env_file=env_root / ".env"
    )
    assert res_file.source == "env_file"
    assert res_file.api_id == int(SYNTHETIC_ENV_FILE_ID) and res_file.api_hash == SYNTHETIC_ENV_FILE_HASH


# ── Test 5: missing credential behaviour ────────────────────────────────────

def test_missing_credentials_detected_without_loading_real_env(tmp_path):
    res_default = resolve_telegram_credentials(
        os_environ=None, credentials_file=tmp_path / "absent.dpapi", env_file=None
    )
    assert res_default.source == "none"
    assert res_default.api_id_error == "missing" and res_default.api_hash_error == "missing"

    res = resolve_telegram_credentials(
        os_environ={}, credentials_file=tmp_path / "absent.dpapi", env_file=tmp_path / "absent.env"
    )
    assert res.source == "none"
    with pytest.raises(TelegramConfigurationError):
        validate_telegram_credentials(
            res.api_id, res.api_hash, api_id_error=res.api_id_error, api_hash_error=res.api_hash_error
        )


# ── Test 6: production precedence preserved ─────────────────────────────────

def test_precedence_os_env_over_env_file_and_no_partial_borrowing(tmp_path):
    env_root = tmp_path / "prec_root"
    _write_sentinel_env(env_root)
    absent_store = tmp_path / "absent.dpapi"

    full_os = {"TELEGRAM_API_ID": SYNTHETIC_OS_ID, "TELEGRAM_API_HASH": SYNTHETIC_OS_HASH}
    res = resolve_telegram_credentials(os_environ=full_os, credentials_file=absent_store, env_file=env_root / ".env")
    assert res.source == "os_env" and res.api_id == int(SYNTHETIC_OS_ID)

    partial_os = {"TELEGRAM_API_ID": SYNTHETIC_OS_ID}
    res_partial = resolve_telegram_credentials(
        os_environ=partial_os, credentials_file=absent_store, env_file=env_root / ".env"
    )
    assert res_partial.source == "os_env"
    assert res_partial.api_hash == "" and res_partial.api_hash_error == "missing"

    res_file = resolve_telegram_credentials(os_environ={}, credentials_file=absent_store, env_file=env_root / ".env")
    assert res_file.source == "env_file"


# ── Test 7: environment restoration ─────────────────────────────────────────

def test_isolation_helpers_restore_environment_exactly():
    original = {
        "TELEGRAM_API_ID": SYNTHETIC_OS_ID,
        "TELEGRAM_API_HASH": SYNTHETIC_OS_HASH,
        "UNRELATED_SETTING": "kept",
    }
    environ = dict(original)
    absent = Path("absent-for-restoration-test.env")
    saved = _test_conftest.isolate_test_credential_environment(environ, absent)
    assert "TELEGRAM_API_ID" not in environ and "TELEGRAM_API_HASH" not in environ
    assert environ["UDEMY_ENV_FILE"] == str(absent) and environ["UNRELATED_SETTING"] == "kept"
    _test_conftest.restore_test_credential_environment(environ, saved)
    assert environ == original

    environ_without = {"UNRELATED_SETTING": "kept"}
    saved_without = _test_conftest.isolate_test_credential_environment(environ_without, absent)
    _test_conftest.restore_test_credential_environment(environ_without, saved_without)
    assert environ_without == {"UNRELATED_SETTING": "kept"}


def test_restoration_fixture_step_1_leaks_synthetic_value_directly():
    os.environ["TELEGRAM_API_ID"] = SYNTHETIC_OS_ID  # deliberate direct write (no monkeypatch)
    assert os.environ["TELEGRAM_API_ID"] == SYNTHETIC_OS_ID


def test_restoration_fixture_step_2_sees_no_leak_from_previous_test():
    assert "TELEGRAM_API_ID" not in os.environ


# ── Test 8: no dependency on the developer's real credentials ───────────────

def test_bootstrapped_outcome_identical_with_and_without_developer_credentials(tmp_path):
    outcomes = []
    for scenario in ("none", "env_file", "os_env", "both"):
        root = tmp_path / f"root_{scenario}"
        root.mkdir()
        env = _base_child_env(root)
        if scenario in ("env_file", "both"):
            _write_sentinel_env(root)
        if scenario in ("os_env", "both"):
            env["TELEGRAM_API_ID"] = SYNTHETIC_OS_ID
            env["TELEGRAM_API_HASH"] = SYNTHETIC_OS_HASH
        outcomes.append(_run_child(env, "bootstrap", tmp_path))
    assert all(outcome == outcomes[0] for outcome in outcomes), "isolation outcome depends on developer configuration"
    assert outcomes[0]["source"] == "none"
