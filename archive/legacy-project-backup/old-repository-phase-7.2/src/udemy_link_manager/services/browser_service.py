"""
udemy_link_manager/services/browser_service.py — Browser integration service
============================================================================

Handles safe, read-only discovery of installed browsers on Windows and centralized
launching of Udemy course URLs in either the user's system default browser or an
explicitly selected browser. Ensures browser windows/tabs remain open, refuses
silent fallback when a configured browser is unavailable, and provides an
interchangeable mock launcher for automated testing.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

from udemy_link_manager.services.link_validator import validate_udemy_url

SYSTEM_DEFAULT_BROWSER_ID = "system_default"
SYSTEM_DEFAULT_DISPLAY_NAME = "System Default Browser"


@dataclass(frozen=True)
class BrowserSpec:
    """Descriptor for safely discovering and launching a supported browser."""

    browser_id: str
    display_name: str
    executable_names: Tuple[str, ...]
    start_menu_keys: Tuple[str, ...]
    relative_install_paths: Tuple[Tuple[str, str], ...]


@dataclass(frozen=True)
class BrowserInfo:
    """Discovered or resolved availability metadata for a browser choice."""

    browser_id: str
    display_name: str
    executable_path: Optional[Path] = None
    available: bool = False
    discovery_source: str = "unavailable"
    is_system_default: bool = False


SUPPORTED_BROWSER_SPECS: Dict[str, BrowserSpec] = {
    "chrome": BrowserSpec(
        browser_id="chrome",
        display_name="Google Chrome",
        executable_names=("chrome.exe",),
        start_menu_keys=("Google Chrome",),
        relative_install_paths=(
            ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
            ("PROGRAMFILES", "Google/Chrome/Application/chrome.exe"),
            ("PROGRAMFILES(X86)", "Google/Chrome/Application/chrome.exe"),
        ),
    ),
    "edge": BrowserSpec(
        browser_id="edge",
        display_name="Microsoft Edge",
        executable_names=("msedge.exe",),
        start_menu_keys=("Microsoft Edge",),
        relative_install_paths=(
            ("PROGRAMFILES(X86)", "Microsoft/Edge/Application/msedge.exe"),
            ("PROGRAMFILES", "Microsoft/Edge/Application/msedge.exe"),
            ("LOCALAPPDATA", "Microsoft/Edge/Application/msedge.exe"),
        ),
    ),
    "firefox": BrowserSpec(
        browser_id="firefox",
        display_name="Mozilla Firefox",
        executable_names=("firefox.exe",),
        start_menu_keys=("FIREFOX.EXE", "Mozilla Firefox"),
        relative_install_paths=(
            ("PROGRAMFILES", "Mozilla Firefox/firefox.exe"),
            ("PROGRAMFILES(X86)", "Mozilla Firefox/firefox.exe"),
            ("LOCALAPPDATA", "Mozilla Firefox/firefox.exe"),
        ),
    ),
    "brave": BrowserSpec(
        browser_id="brave",
        display_name="Brave",
        executable_names=("brave.exe",),
        start_menu_keys=("BraveSoftware\\Brave-Browser", "Brave"),
        relative_install_paths=(
            ("PROGRAMFILES", "BraveSoftware/Brave-Browser/Application/brave.exe"),
            ("PROGRAMFILES(X86)", "BraveSoftware/Brave-Browser/Application/brave.exe"),
            ("LOCALAPPDATA", "BraveSoftware/Brave-Browser/Application/brave.exe"),
        ),
    ),
}

SUPPORTED_BROWSER_IDS: Tuple[str, ...] = (
    SYSTEM_DEFAULT_BROWSER_ID,
    *SUPPORTED_BROWSER_SPECS.keys(),
)


def get_browser_display_name(browser_id: str) -> str:
    """Return canonical display name for a supported browser ID."""
    if browser_id == SYSTEM_DEFAULT_BROWSER_ID:
        return SYSTEM_DEFAULT_DISPLAY_NAME
    spec = SUPPORTED_BROWSER_SPECS.get(browser_id)
    return spec.display_name if spec else browser_id


def extract_executable_from_command(
    raw_value: Optional[str],
    allowed_exe_names: Tuple[str, ...],
) -> Optional[Path]:
    """
    Parse a Windows command/App Paths registry string into a Path without executing it.

    Handles quoted executables (e.g. ``"C:\\...\\chrome.exe" --flag %1``) and unquoted
    paths containing spaces as long as they end at one of ``allowed_exe_names``.
    """
    if not raw_value or not isinstance(raw_value, str):
        return None
    if "\x00" in raw_value or "\n" in raw_value or "\r" in raw_value:
        return None

    text = raw_value.strip()
    if not text:
        return None

    candidate_str: Optional[str] = None
    if text.startswith('"'):
        closing = text.find('"', 1)
        if closing <= 1:
            return None
        candidate_str = text[1:closing].strip()
    else:
        lowered = text.lower()
        for exe_name in allowed_exe_names:
            target = exe_name.lower()
            pos = lowered.find(target)
            if pos != -1:
                end_idx = pos + len(target)
                if end_idx == len(text) or text[end_idx].isspace():
                    candidate_str = text[:end_idx].strip()
                    break
        if candidate_str is None:
            candidate_str = text

    if not candidate_str:
        return None

    expanded = os.path.expandvars(candidate_str)
    if "%" in expanded:
        return None

    candidate = Path(expanded)
    if candidate.name.lower() not in {n.lower() for n in allowed_exe_names}:
        return None
    return candidate


def is_valid_browser_executable(
    candidate: Optional[Path],
    allowed_exe_names: Tuple[str, ...],
) -> bool:
    """Validate that candidate points to an existing regular browser executable file."""
    if candidate is None:
        return False
    try:
        path = Path(candidate)
    except (TypeError, ValueError):
        return False

    path_str = str(path)
    if not path_str or "\x00" in path_str or "\n" in path_str or "\r" in path_str:
        return False

    allowed = {name.lower() for name in allowed_exe_names}
    if path.name.lower() not in allowed:
        return False

    try:
        return path.exists() and path.is_file()
    except OSError:
        return False


def _read_windows_registry_browser(spec: BrowserSpec) -> Tuple[Optional[Path], str]:
    """Read-only Windows registry lookup under App Paths and StartMenuInternet."""
    try:
        import winreg
    except ImportError:
        return None, ""

    roots = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)

    # 1. HKCU/HKLM App Paths\<exe>
    for exe_name in spec.executable_names:
        subkey_path = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        for hive in roots:
            try:
                with winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ) as key:
                    value, _ = winreg.QueryValueEx(key, None)
                    candidate = extract_executable_from_command(value, spec.executable_names)
                    if is_valid_browser_executable(candidate, spec.executable_names):
                        return candidate, "registry_app_paths"
            except OSError:
                continue

    # 2. HKCU/HKLM StartMenuInternet\<client>\shell\open\command
    for client_key in spec.start_menu_keys:
        subkey_path = rf"Software\Clients\StartMenuInternet\{client_key}\shell\open\command"
        for hive in roots:
            try:
                with winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ) as key:
                    value, _ = winreg.QueryValueEx(key, None)
                    candidate = extract_executable_from_command(value, spec.executable_names)
                    if is_valid_browser_executable(candidate, spec.executable_names):
                        return candidate, "registry_start_menu"
            except OSError:
                continue

    return None, ""


class BrowserDiscoveryService:
    """
    Safe, read-only browser discovery service for Link Manager.

    Never launches browsers during detection, never alters OS default browser
    settings, requires no elevated privileges, and verifies executable files
    strictly before reporting a browser as available.
    """

    def __init__(
        self,
        registry_lookup_fn: Optional[Callable[[BrowserSpec], Tuple[Optional[Path], str]]] = None,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
        env: Optional[Mapping[str, str]] = None,
        discover_fn: Optional[Callable[[], Sequence[BrowserInfo]]] = None,
    ):
        self._registry_lookup_fn = registry_lookup_fn or _read_windows_registry_browser
        self._which_fn = which_fn or shutil.which
        self._env = os.environ if env is None else env
        self._discover_fn = discover_fn

    def _probe_spec(self, spec: BrowserSpec) -> BrowserInfo:
        # 1. Read-only registry lookup
        try:
            reg_path, reg_source = self._registry_lookup_fn(spec)
        except Exception:
            reg_path, reg_source = None, ""
        if is_valid_browser_executable(reg_path, spec.executable_names):
            return BrowserInfo(
                browser_id=spec.browser_id,
                display_name=spec.display_name,
                executable_path=Path(reg_path),
                available=True,
                discovery_source=reg_source or "registry",
            )

        # 2. Standard known Windows installation directories
        for env_var, rel_subpath in spec.relative_install_paths:
            base_dir = self._env.get(env_var)
            if not base_dir:
                continue
            candidate = Path(base_dir) / rel_subpath
            if is_valid_browser_executable(candidate, spec.executable_names):
                return BrowserInfo(
                    browser_id=spec.browser_id,
                    display_name=spec.display_name,
                    executable_path=candidate,
                    available=True,
                    discovery_source="standard_path",
                )

        # 3. Read-only PATH lookup via shutil.which
        for exe_name in spec.executable_names:
            try:
                found = self._which_fn(exe_name)
            except Exception:
                found = None
            if found:
                candidate = Path(found)
                if is_valid_browser_executable(candidate, spec.executable_names):
                    return BrowserInfo(
                        browser_id=spec.browser_id,
                        display_name=spec.display_name,
                        executable_path=candidate,
                        available=True,
                        discovery_source="which",
                    )

        return BrowserInfo(
            browser_id=spec.browser_id,
            display_name=spec.display_name,
            executable_path=None,
            available=False,
            discovery_source="unavailable",
        )

    def discover_browsers(self, include_unavailable: bool = False) -> List[BrowserInfo]:
        """Return System Default Browser followed by safely discovered installed browsers."""
        system_entry = BrowserInfo(
            browser_id=SYSTEM_DEFAULT_BROWSER_ID,
            display_name=SYSTEM_DEFAULT_DISPLAY_NAME,
            executable_path=None,
            available=True,
            discovery_source="system",
            is_system_default=True,
        )

        if self._discover_fn is not None:
            discovered_by_id: Dict[str, BrowserInfo] = {}
            for raw_entry in self._discover_fn() or ():
                if raw_entry.browser_id == SYSTEM_DEFAULT_BROWSER_ID:
                    continue
                spec = SUPPORTED_BROWSER_SPECS.get(raw_entry.browser_id)
                if spec is None:
                    continue
                valid_exe = (
                    raw_entry.available
                    and is_valid_browser_executable(raw_entry.executable_path, spec.executable_names)
                )
                discovered_by_id[spec.browser_id] = BrowserInfo(
                    browser_id=spec.browser_id,
                    display_name=spec.display_name,
                    executable_path=Path(raw_entry.executable_path) if valid_exe and raw_entry.executable_path else None,
                    available=valid_exe,
                    discovery_source=raw_entry.discovery_source if valid_exe else "unavailable",
                )
            results = [system_entry]
            for bid, spec in SUPPORTED_BROWSER_SPECS.items():
                info = discovered_by_id.get(
                    bid,
                    BrowserInfo(
                        browser_id=bid,
                        display_name=spec.display_name,
                        executable_path=None,
                        available=False,
                        discovery_source="unavailable",
                    ),
                )
                if info.available or include_unavailable:
                    results.append(info)
            return results

        results = [system_entry]
        for spec in SUPPORTED_BROWSER_SPECS.values():
            info = self._probe_spec(spec)
            if info.available or include_unavailable:
                results.append(info)
        return results

    def resolve_browser(self, browser_id: str) -> BrowserInfo:
        """Resolve a single supported browser ID and verify its live availability."""
        if browser_id == SYSTEM_DEFAULT_BROWSER_ID:
            return BrowserInfo(
                browser_id=SYSTEM_DEFAULT_BROWSER_ID,
                display_name=SYSTEM_DEFAULT_DISPLAY_NAME,
                executable_path=None,
                available=True,
                discovery_source="system",
                is_system_default=True,
            )

        spec = SUPPORTED_BROWSER_SPECS.get(browser_id)
        if spec is None:
            return BrowserInfo(
                browser_id=browser_id,
                display_name=get_browser_display_name(browser_id),
                executable_path=None,
                available=False,
                discovery_source="unavailable",
            )

        for entry in self.discover_browsers(include_unavailable=False):
            if entry.browser_id == browser_id and entry.available:
                if is_valid_browser_executable(entry.executable_path, spec.executable_names):
                    return entry

        return BrowserInfo(
            browser_id=spec.browser_id,
            display_name=spec.display_name,
            executable_path=None,
            available=False,
            discovery_source="unavailable",
        )


class BrowserLauncherInterface(Protocol):
    """Protocol for browser launchers."""

    def launch(self, url: str) -> Tuple[bool, str]:
        """
        Launch the given URL in the default browser.

        Returns:
            Tuple of (success: bool, message: str).
        """
        ...


class DefaultBrowserLauncher:
    """
    Standard launcher using Python's standard `webbrowser` module.

    - Opens links in new tabs of the system default web browser.
    - Never closes browser windows or tabs.
    - Never automates login, enrollment, or user interactions.
    - Pre-validates links to prevent arbitrary scheme or shell injection.
    """

    def launch(self, url: str) -> Tuple[bool, str]:
        valid, reason = validate_udemy_url(url)
        if not valid:
            return False, f"Refused to launch invalid URL: {reason}"

        try:
            # open_new_tab() instructs the default browser to open a new tab
            # Returns True if a browser was successfully launched, False otherwise
            success = webbrowser.open_new_tab(url)
            if success:
                return True, "Launched in default browser"
            # On some platforms open_new_tab returns False or None even if launched
            # We treat execution without exception as successful launch request
            return True, "Launch request submitted to system browser"
        except webbrowser.Error as err:
            return False, f"Browser launcher error: {err}"
        except OSError as err:
            return False, f"OS error opening browser: {err}"
        except Exception as err:
            return False, f"Unexpected launcher error: {err}"


class MockBrowserLauncher:
    """
    Mock launcher for testing that records launch requests in memory
    without opening any real browser windows or tabs.
    """

    def __init__(self, should_fail_urls: Optional[set[str]] = None):
        self.launched_urls: List[str] = []
        self.should_fail_urls: set[str] = should_fail_urls or set()

    def launch(self, url: str) -> Tuple[bool, str]:
        valid, reason = validate_udemy_url(url)
        if not valid:
            return False, f"Validation failure: {reason}"

        if url in self.should_fail_urls:
            return False, "Simulated browser launch failure"

        self.launched_urls.append(url)
        return True, "Mock launch successful"

    def clear(self) -> None:
        self.launched_urls.clear()


def _spawn_browser_process(argv: List[str]) -> Any:
    """Spawn a configured browser process safely without invoking a shell."""
    return subprocess.Popen(
        argv,
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


class ConfiguredBrowserLauncher:
    """
    Centralized browser launcher honoring the active BrowserPreferenceManager.

    - System Default Browser delegates cleanly to DefaultBrowserLauncher.
    - Explicit named browsers validate both the Udemy URL and the verified
      browser executable path, spawning with explicit argv and shell=False.
    - Never silently falls back to another browser if an explicit selection is
      unavailable or fails to start.
    """

    def __init__(
        self,
        preference_manager: Optional[Any] = None,
        discovery_service: Optional[BrowserDiscoveryService] = None,
        default_launcher: Optional[BrowserLauncherInterface] = None,
        process_spawner: Optional[Callable[[List[str]], Any]] = None,
    ):
        self.preference_manager = preference_manager
        self.discovery_service = discovery_service or BrowserDiscoveryService()
        self.default_launcher = default_launcher or DefaultBrowserLauncher()
        self._process_spawner = process_spawner or _spawn_browser_process

    def get_active_preference(self) -> Tuple[str, str]:
        """Return (browser_id, display_name) for the active preference safely."""
        if self.preference_manager is None:
            return SYSTEM_DEFAULT_BROWSER_ID, SYSTEM_DEFAULT_DISPLAY_NAME
        pref = self.preference_manager.get_current_preference()
        browser_id = getattr(pref, "browser_id", SYSTEM_DEFAULT_BROWSER_ID) or SYSTEM_DEFAULT_BROWSER_ID
        display_name = getattr(pref, "display_name", "") or get_browser_display_name(browser_id)
        return browser_id, display_name

    def check_ready(self) -> Tuple[bool, str]:
        """Check whether the currently selected browser can launch URLs cleanly."""
        browser_id, display_name = self.get_active_preference()
        if browser_id == SYSTEM_DEFAULT_BROWSER_ID:
            return True, SYSTEM_DEFAULT_DISPLAY_NAME

        spec = SUPPORTED_BROWSER_SPECS.get(browser_id)
        if spec is None:
            return (
                False,
                f"Configured browser '{display_name}' is not supported. "
                "Open Preferences to select another browser or System Default Browser.",
            )

        info = self.discovery_service.resolve_browser(browser_id)
        if not info.available or not is_valid_browser_executable(info.executable_path, spec.executable_names):
            return (
                False,
                f"Selected browser '{info.display_name}' is unavailable on this system. "
                "Open Preferences to select an available browser or reset to System Default Browser.",
            )

        return True, f"{info.display_name}"

    def active_browser_label(self) -> str:
        """Human-readable label describing active browser and availability."""
        browser_id, display_name = self.get_active_preference()
        if browser_id == SYSTEM_DEFAULT_BROWSER_ID:
            return SYSTEM_DEFAULT_DISPLAY_NAME
        ready, _ = self.check_ready()
        return display_name if ready else f"{display_name} (Unavailable)"

    def launch(self, url: str) -> Tuple[bool, str]:
        """Validate URL and launch via the user's selected browser without silent fallback."""
        valid, reason = validate_udemy_url(url)
        if not valid:
            return False, f"Refused to launch invalid URL: {reason}"

        browser_id, display_name = self.get_active_preference()
        if browser_id == SYSTEM_DEFAULT_BROWSER_ID:
            return self.default_launcher.launch(url)

        spec = SUPPORTED_BROWSER_SPECS.get(browser_id)
        if spec is None:
            return (
                False,
                f"Selected browser '{display_name}' is unsupported; refusing silent fallback. "
                "Open Preferences to choose an available browser or System Default Browser.",
            )

        info = self.discovery_service.resolve_browser(browser_id)
        if not info.available or info.executable_path is None or not is_valid_browser_executable(
            info.executable_path, spec.executable_names
        ):
            return (
                False,
                f"Selected browser '{info.display_name}' is not available on this system; "
                "refusing silent fallback. Open Preferences to switch browsers.",
            )

        argv = [str(info.executable_path), url]
        try:
            self._process_spawner(argv)
            return True, f"Launched in {info.display_name}"
        except FileNotFoundError:
            return (
                False,
                f"Selected browser '{info.display_name}' executable was not found at "
                f"'{info.executable_path}'; refusing silent fallback.",
            )
        except PermissionError as err:
            return (
                False,
                f"Permission denied launching '{info.display_name}': {err}",
            )
        except OSError as err:
            return (
                False,
                f"OS error launching '{info.display_name}': {err}",
            )
        except Exception as err:
            return (
                False,
                f"Unexpected error launching '{info.display_name}': {err}",
            )


def create_configured_launcher(
    db: Optional[Any] = None,
    preference_manager: Optional[Any] = None,
    discovery_service: Optional[BrowserDiscoveryService] = None,
    default_launcher: Optional[BrowserLauncherInterface] = None,
    process_spawner: Optional[Callable[[List[str]], Any]] = None,
) -> ConfiguredBrowserLauncher:
    """Factory creating a ConfiguredBrowserLauncher backed by persistent preferences."""
    discovery = discovery_service or BrowserDiscoveryService()
    if preference_manager is None:
        from udemy_link_manager.services.preferences_service import BrowserPreferenceManager

        preference_manager = BrowserPreferenceManager(db=db, discovery_service=discovery)
    return ConfiguredBrowserLauncher(
        preference_manager=preference_manager,
        discovery_service=discovery,
        default_launcher=default_launcher,
        process_spawner=process_spawner,
    )
