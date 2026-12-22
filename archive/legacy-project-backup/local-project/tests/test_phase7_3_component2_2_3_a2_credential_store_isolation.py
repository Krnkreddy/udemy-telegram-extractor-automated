"""
Phase 7.3 C2.2.3-A.2 — Complete test credential isolation (F-1, F-2, F-3).

F-1  The DPAPI credential store of the real data root can never be selected or
     opened during pytest collection or test execution.
F-2  The environment actually handed to every child process is verified, not
     merely the source text that builds it.
F-3  Synthetic credential values written during one test never reappear in a
     later test, whatever the fixture teardown order.

Security rules for this module:
* Only clearly synthetic values and temporary files are used.
* Scenarios needing a credential store "in the project root" run against a
  throwaway copy of the source tree under ``tmp_path``. The actual project's
  ``credentials.dpapi`` and ``.env`` are never opened, created or modified, and
  the tests do not depend on whether those files exist.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import config.settings as _collection_settings
from udemy_common.paths import resolve_runtime_paths
from tests import conftest as _test_conftest

_REPO_ROOT = Path(__file__).resolve().parent.parent

# Clearly synthetic values, approved for child processes in tests/conftest.py.
SYNTHETIC_ID = "424200002"
SYNTHETIC_HASH = "c2231a1synthetic00000osenvhash00"
# Clearly synthetic and deliberately NOT approved for child processes.
UNAPPROVED_ID = "424299999"
UNAPPROVED_HASH = "c2231a2synthetic00unapprovedhash"

# Captured while pytest imports this module, i.e. during collection.
_COLLECTION = {
    "source": _collection_settings.API_CREDENTIALS_SOURCE,
    "store_status": _collection_settings.CREDENTIAL_STORE_STATUS,
    "has_id": bool(_collection_settings.API_ID),
    "has_hash": bool(_collection_settings.API_HASH),
    "data_root": Path(_collection_settings.DATA_ROOT),
    "credentials_file": Path(_collection_settings.CREDENTIALS_FILE),
    "session_name": Path(_collection_settings.SESSION_NAME),
    "env_data_dir": os.environ.get("UDEMY_DATA_DIR"),
}

_CREDENTIAL_KEYS = ("TELEGRAM_API_ID", "TELEGRAM_API_HASH")
_HOOK_KEYS = ("UDEMY_DATA_DIR", "UDEMY_ENV_FILE")


def _norm(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


# ── Throwaway project copy ──────────────────────────────────────────────────

# Runs inside a child process whose project root is the throwaway copy. Counts
# opens of the copy's credential files, then either imports the configuration
# directly ("control") or runs pytest ("pytest" / "pytest_twice").
_LAUNCHER = r'''
import json, os, sys
from pathlib import Path

spec = json.loads(sys.argv[1])
project = Path(spec["project"])
sys.dont_write_bytecode = True
sys.path[:0] = [str(project / "src"), str(project)]
os.chdir(project)
for key in ("UDEMY_DATA_DIR", "UDEMY_ENV_FILE", "TELEGRAM_API_ID", "TELEGRAM_API_HASH"):
    os.environ.pop(key, None)
os.environ.update(spec["developer_env"])

import udemy_common.credential_store as store_mod

class SyntheticBackend:
    def is_available(self): return True
    def protect(self, data): return b"SYNTH:" + bytes(b ^ 0x5A for b in data)
    def unprotect(self, data): return bytes(b ^ 0x5A for b in data[6:])

store_mod.WindowsDpapiBackend = lambda *a, **kw: SyntheticBackend()
real_store = project / "credentials.dpapi"
if spec["store"] == "valid":
    store_mod.CredentialStore(real_store, backend=SyntheticBackend()).save_credentials(
        424200003, "c2231a2synthetic0000dpapihash000")
elif spec["store"] == "corrupt":
    real_store.write_bytes(b"\x00not a credential store\xff")

watched = {os.path.normcase(str(real_store)): "dpapi", os.path.normcase(str(project / ".env")): "env"}
opens = {"dpapi": 0, "env": 0}
def count_opens(event, args):
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        label = watched.get(os.path.normcase(os.path.abspath(os.fsdecode(args[0]))))
        if label:
            opens[label] += 1
sys.addaudithook(count_opens)

keys = ("UDEMY_DATA_DIR", "UDEMY_ENV_FILE", "TELEGRAM_API_ID", "TELEGRAM_API_HASH")
before = {key: os.environ.get(key) for key in keys}
result = {}
if spec["mode"] == "control":
    import config.settings as cs
    result["source"] = cs.API_CREDENTIALS_SOURCE
else:
    import pytest
    argv = ["-q", "-p", "no:cacheprovider", "--basetemp", spec["basetemp"], "tests"]
    result["exit_codes"] = [int(pytest.main(argv))]
    if spec["mode"] == "pytest_twice":
        result["exit_codes"].append(int(pytest.main(argv)))
    result["environment_restored"] = {key: os.environ.get(key) for key in keys} == before
result["opens"] = opens
Path(spec["report"]).write_text(json.dumps(result), encoding="utf-8")
'''


@pytest.fixture
def project_copy(tmp_path):
    """Return ``run(...)``, which runs a scenario in a throwaway source-tree copy."""
    project = tmp_path / "project"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for folder in ("src", "config"):
        shutil.copytree(_REPO_ROOT / folder, project / folder, ignore=ignore)
    (project / "tests").mkdir()
    for name in ("main.py", "open_link_manager.py", "conftest.py", "pyproject.toml", "tests/__init__.py", "tests/conftest.py"):
        shutil.copyfile(_REPO_ROOT / name, project / name)

    def run(mode, *, store="none", test_files=None, developer_env=None, env_file=False):
        for name, body in (test_files or {}).items():
            (project / "tests" / name).write_text(body, encoding="utf-8")
        if env_file:
            (project / ".env").write_text(
                f"TELEGRAM_API_ID={SYNTHETIC_ID}\nTELEGRAM_API_HASH={SYNTHETIC_HASH}\n", encoding="utf-8"
            )
        report = tmp_path / f"report_{mode}.json"
        spec = {
            "project": str(project),
            "mode": mode,
            "store": store,
            "developer_env": developer_env or {},
            "basetemp": str(tmp_path / "child_basetemp"),
            "report": str(report),
        }
        proc = subprocess.run(
            [sys.executable, "-c", _LAUNCHER, json.dumps(spec)],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=300,
        )
        assert report.exists(), f"launcher failed (exit {proc.returncode}): {proc.stderr[-1500:]}"
        result = json.loads(report.read_text(encoding="utf-8"))
        result["output"] = proc.stdout
        return result

    run.project = project
    return run


# Collected inside the throwaway project: observes collection and execution.
_PROBE_TEST = r'''
import json, os, subprocess, sys
from pathlib import Path
import config.settings as cs

PROJECT = Path(__file__).resolve().parent.parent
AT_COLLECTION = (cs.API_CREDENTIALS_SOURCE, cs.CREDENTIAL_STORE_STATUS, cs.API_ID, cs.API_HASH)
COLLECTION_ROOT = Path(cs.DATA_ROOT)

def test_collection_saw_no_credential_source():
    assert AT_COLLECTION == ("none", "missing", 0, "")
    assert COLLECTION_ROOT.resolve() != PROJECT

def test_execution_and_reload_see_no_credential_source():
    import importlib
    from udemy_common.credential_store import CredentialStore
    assert CredentialStore().inspect_status().status.value == "missing"
    importlib.reload(cs)
    assert cs.API_CREDENTIALS_SOURCE == "none"

def test_child_process_sees_no_credential_source():
    code = (
        "import json, os, sys\n"
        "sys.path[:0] = [sys.argv[1] + '/src', sys.argv[1]]\n"
        "import config.settings as cs\n"
        "print(json.dumps([cs.API_CREDENTIALS_SOURCE, cs.CREDENTIAL_STORE_STATUS, str(cs.DATA_ROOT)]))\n"
    )
    proc = subprocess.run([sys.executable, "-c", code, str(PROJECT)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    source, status, root = json.loads(proc.stdout.strip().splitlines()[-1])
    assert (source, status) == ("none", "missing")
    assert Path(root).resolve() != PROJECT
'''


# ── F-1: DPAPI credential-store isolation ───────────────────────────────────

@pytest.mark.parametrize("store, control_source", [("valid", "dpapi"), ("corrupt", "dpapi_error")])
def test_store_in_project_root_is_never_selected_or_opened(project_copy, store, control_source):
    # Control: without the test bootstrap, this very store IS found and opened.
    control = project_copy("control", store=store)
    assert control["source"] == control_source
    assert control["opens"]["dpapi"] > 0

    run = project_copy("pytest", store=store, env_file=True, test_files={"test_probe.py": _PROBE_TEST})
    assert run["exit_codes"] == [0], run["output"][-3000:]
    assert run["opens"] == {"dpapi": 0, "env": 0}


def test_developer_configured_data_dir_is_never_selected_or_opened(project_copy, tmp_path):
    """A store reached through the developer's own UDEMY_DATA_DIR is isolated too."""
    developer_env = {"UDEMY_DATA_DIR": str(project_copy.project)}
    control = project_copy("control", store="valid", developer_env=developer_env)
    assert control["source"] == "dpapi" and control["opens"]["dpapi"] > 0

    run = project_copy(
        "pytest", store="valid", developer_env=developer_env, test_files={"test_probe.py": _PROBE_TEST}
    )
    assert run["exit_codes"] == [0], run["output"][-3000:]
    assert run["opens"]["dpapi"] == 0
    assert run["environment_restored"] is True


def test_collection_time_data_root_isolated_before_configuration_import():
    production = resolve_runtime_paths(environ={})
    assert _test_conftest.CONFIG_SETTINGS_PREIMPORTED_AT_BOOTSTRAP is False
    assert _COLLECTION["env_data_dir"] == str(_test_conftest.TEST_ISOLATED_DATA_ROOT)
    assert _norm(_COLLECTION["data_root"]) == _norm(_test_conftest.TEST_ISOLATED_DATA_ROOT)
    assert _norm(_COLLECTION["credentials_file"]) != _norm(production.credentials_file)
    assert _norm(_COLLECTION["session_name"]) != _norm(production.session_file_stem)
    assert not _test_conftest.TEST_ISOLATED_DATA_ROOT.exists()


def test_collection_time_configuration_reports_no_credential_source():
    assert _COLLECTION["source"] == "none"
    assert _COLLECTION["store_status"] == "missing"
    assert _COLLECTION["has_id"] is False and _COLLECTION["has_hash"] is False


def test_child_process_receives_isolated_data_directory(tmp_path):
    seen = _child_environment(None, tmp_path)
    assert seen["UDEMY_DATA_DIR"] == str(tmp_path / "isolated_data_root")
    assert _norm(seen["UDEMY_DATA_DIR"]) != _norm(_REPO_ROOT)


def test_live_guard_protects_the_actual_project_store():
    """Paths only: the actual project's credential files are never touched here."""
    guard = _test_conftest.CREDENTIAL_ISOLATION_GUARD
    assert guard.active is True
    assert guard.violations == []
    assert guard.is_protected(_REPO_ROOT / "credentials.dpapi")
    assert guard.is_protected(_REPO_ROOT / ".env")
    assert not guard.is_protected(_REPO_ROOT / ".env.example")


def test_guard_blocks_every_access_route_to_a_production_store(tmp_path):
    root = tmp_path / "production_root"
    guard = _test_conftest.CredentialIsolationGuard([root], [root / ".env"])
    store, elsewhere = str(root / "credentials.dpapi"), str(tmp_path / "credentials.dpapi")
    blocked = [
        ("open", (store, "r", 0)),
        ("open", (os.fsencode(store), "r", 0)),
        ("open", (Path(store), "w", 0)),
        ("open", (str(root / "sub" / ".." / "credentials.dpapi"), "r", 0)),
        ("open", (str(root / ".env"), "r", 0)),
        ("open", (str(root / ".credentials.dpapi.lock"), None, 0)),
        ("shutil.copyfile", (store, elsewhere)),
        ("os.rename", (elsewhere, store, -1, -1)),
        ("os.remove", (store, -1)),
    ]
    for event, args in blocked:
        with pytest.raises(_test_conftest.CredentialIsolationViolation):
            guard.audit(event, args)
    assert len(guard.violations) == len(blocked)

    guard.audit("open", (elsewhere, "r", 0))
    guard.audit("open", (7, "r", 0))  # an already open file descriptor
    guard.active = False
    guard.audit("open", (store, "r", 0))
    assert len(guard.violations) == len(blocked)


def test_swallowed_store_access_still_fails_the_test_and_never_opens_it(project_copy):
    body = (
        "from pathlib import Path\n"
        "STORE = Path(__file__).resolve().parent.parent / 'credentials.dpapi'\n"
        "def test_swallows_violation():\n"
        "    try:\n"
        "        STORE.read_bytes()\n"
        "    except Exception:\n"
        "        pass\n"
    )
    run = project_copy("pytest", store="corrupt", test_files={"test_swallow.py": body})
    assert run["exit_codes"] == [1]
    assert "1 passed, 1 error" in run["output"], run["output"][-2000:]


def test_store_access_during_collection_stops_the_run(project_copy):
    body = (
        "from pathlib import Path\n"
        "try:\n"
        "    (Path(__file__).resolve().parent.parent / 'credentials.dpapi').read_bytes()\n"
        "except Exception:\n"
        "    pass\n"
        "def test_never_runs(): pass\n"
    )
    run = project_copy("pytest", store="corrupt", test_files={"test_collect.py": body})
    assert run["exit_codes"] == [4]
    assert "1 passed" not in run["output"]
    assert run["environment_restored"] is True


# ── Environment restoration at the end of the session ───────────────────────

@pytest.mark.parametrize(
    "scenario, body, exit_code",
    [
        ("normal", "def test_ok(): pass\n", 0),
        ("test_failure", "def test_bad(): raise RuntimeError('synthetic')\n", 1),
        ("collection_error", "raise RuntimeError('synthetic collection error')\n", 2),
    ],
)
def test_original_environment_restored_after_session(project_copy, tmp_path, scenario, body, exit_code):
    developer_env = {
        "UDEMY_DATA_DIR": str(tmp_path / "developer_root"),
        "UDEMY_ENV_FILE": str(tmp_path / "developer.env"),
        "TELEGRAM_API_ID": SYNTHETIC_ID,
        "TELEGRAM_API_HASH": SYNTHETIC_HASH,
    }
    run = project_copy("pytest", developer_env=developer_env, test_files={"test_scenario.py": body})
    assert run["exit_codes"] == [exit_code], run["output"][-2000:]
    assert run["environment_restored"] is True


def test_unset_variables_stay_unset_and_second_session_is_isolated_again(project_copy):
    run = project_copy("pytest_twice", store="valid", test_files={"test_probe.py": _PROBE_TEST})
    assert run["exit_codes"] == [0, 0], run["output"][-3000:]
    assert run["environment_restored"] is True
    assert run["opens"]["dpapi"] == 0


# ── F-2: environment actually supplied to child processes ───────────────────

_CHILD_ENV_CODE = (
    "import json, os\n"
    "keys = ('TELEGRAM_API_ID', 'TELEGRAM_API_HASH', 'UDEMY_DATA_DIR', 'UDEMY_ENV_FILE')\n"
    "print(json.dumps({k: os.environ.get(k) for k in keys}))\n"
)


def _child_environment(env, cwd) -> dict:
    """Spawn a real child and return the four variables as the child sees them."""
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_ENV_CODE], env=env, cwd=str(cwd), capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr[-400:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("form", ["inherited", "dict_copy", "copy_method", "merged_override", "from_scratch"])
def test_actual_child_environment_is_isolated(tmp_path, form):
    override = str(tmp_path / "override_root")
    env = {
        "inherited": lambda: None,
        "dict_copy": lambda: dict(os.environ),
        "copy_method": lambda: os.environ.copy(),
        "merged_override": lambda: {**os.environ, "UDEMY_DATA_DIR": override},
        "from_scratch": lambda: {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "UDEMY_DATA_DIR": override,
        },
    }[form]()
    seen = _child_environment(env, tmp_path)

    assert seen["TELEGRAM_API_ID"] is None and seen["TELEGRAM_API_HASH"] is None
    production = resolve_runtime_paths(environ={})
    child_paths = resolve_runtime_paths(environ={k: v for k, v in seen.items() if v is not None})
    for attribute in ("data_root", "credentials_file", "env_file", "session_file_stem"):
        assert _norm(getattr(child_paths, attribute)) != _norm(getattr(production, attribute)), attribute
    assert _norm(tmp_path) in _norm(child_paths.credentials_file)
    assert _norm(tmp_path) in _norm(child_paths.env_file)


def test_qprocess_system_environment_is_isolated(tmp_path):
    """ScraperRunner starts children from QProcessEnvironment.systemEnvironment()."""
    qtcore = pytest.importorskip("PySide6.QtCore")
    env = qtcore.QProcessEnvironment.systemEnvironment()
    assert not env.contains("TELEGRAM_API_ID") and not env.contains("TELEGRAM_API_HASH")
    assert env.value("UDEMY_DATA_DIR") == str(tmp_path / "isolated_data_root")
    assert env.value("UDEMY_ENV_FILE") == str(tmp_path / "isolated_data_root" / ".env")


@pytest.fixture
def synthetic_guard(tmp_path):
    root = tmp_path / "production_root"
    return _test_conftest.CredentialIsolationGuard([root], [root / ".env", tmp_path / "developer.env"])


@pytest.mark.parametrize(
    "case, problem_key",
    [
        ("isolated", None),
        ("approved_synthetic_credentials", None),
        ("env_file_hook_removed_but_data_dir_isolated", None),
        ("empty_environment", "UDEMY_DATA_DIR"),
        ("both_hooks_removed_after_copy", "UDEMY_DATA_DIR"),
        ("only_path_taken_from_os_environ", "UDEMY_DATA_DIR"),
        ("blank_data_dir", "UDEMY_DATA_DIR"),
        ("relative_data_dir", "UDEMY_DATA_DIR"),
        ("production_data_dir", "UDEMY_DATA_DIR"),
        ("production_data_dir_other_spelling", "UDEMY_DATA_DIR"),
        ("production_env_file", "UDEMY_ENV_FILE"),
        ("relative_production_env_file", "UDEMY_ENV_FILE"),
        ("unapproved_api_id", "TELEGRAM_API_ID"),
        ("unapproved_api_hash", "TELEGRAM_API_HASH"),
        ("unapproved_api_id_lower_case_key", "TELEGRAM_API_ID"),
        ("bytes_environment", "TELEGRAM_API_ID"),
    ],
)
def test_child_environment_check(tmp_path, synthetic_guard, case, problem_key):
    root = tmp_path / "production_root"
    good = {**os.environ}
    without_hooks = {k: v for k, v in good.items() if k.upper() not in _HOOK_KEYS}
    env = {
        "isolated": good,
        "approved_synthetic_credentials": {
            **good, "TELEGRAM_API_ID": SYNTHETIC_ID, "TELEGRAM_API_HASH": SYNTHETIC_HASH,
        },
        "env_file_hook_removed_but_data_dir_isolated": {
            **without_hooks, "UDEMY_DATA_DIR": str(tmp_path / "isolated"),
        },
        "empty_environment": {},
        "both_hooks_removed_after_copy": without_hooks,
        "only_path_taken_from_os_environ": {"PATH": os.environ.get("PATH", "")},
        "blank_data_dir": {**good, "UDEMY_DATA_DIR": "  "},
        "relative_data_dir": {**good, "UDEMY_DATA_DIR": "."},
        "production_data_dir": {**good, "UDEMY_DATA_DIR": str(root)},
        "production_data_dir_other_spelling": {
            **good, "UDEMY_DATA_DIR": str(root / "x" / "..") + os.sep,
        },
        "production_env_file": {**good, "UDEMY_ENV_FILE": str(tmp_path / "developer.env")},
        "relative_production_env_file": {
            **good, "UDEMY_DATA_DIR": str(tmp_path / "isolated"), "UDEMY_ENV_FILE": "../developer.env",
        },
        "unapproved_api_id": {**good, "TELEGRAM_API_ID": UNAPPROVED_ID},
        "unapproved_api_hash": {**good, "TELEGRAM_API_HASH": UNAPPROVED_HASH},
        "unapproved_api_id_lower_case_key": {**good, "telegram_api_id": UNAPPROVED_ID},
        "bytes_environment": {
            b"UDEMY_DATA_DIR": os.fsencode(tmp_path / "isolated"), b"TELEGRAM_API_ID": UNAPPROVED_ID.encode(),
        },
    }[case]

    problems = synthetic_guard.child_environment_problems(env)
    if problem_key is None:
        assert problems == []
        synthetic_guard.audit("subprocess.Popen", ("exe", ["exe"], None, env))
        return
    assert len(problems) == 1 and problems[0].startswith(problem_key)
    with pytest.raises(_test_conftest.CredentialIsolationViolation) as caught:
        synthetic_guard.audit("subprocess.Popen", ("exe", ["exe"], None, env))
    # Diagnostics name the variable, never its value.
    assert UNAPPROVED_ID not in str(caught.value) and UNAPPROVED_HASH not in str(caught.value)


def test_inherited_environment_is_checked_when_no_env_is_given(tmp_path, monkeypatch, synthetic_guard):
    synthetic_guard.audit("subprocess.Popen", ("exe", ["exe"], None, None))
    monkeypatch.setenv("UDEMY_DATA_DIR", str(tmp_path / "production_root"))
    with pytest.raises(_test_conftest.CredentialIsolationViolation):
        synthetic_guard.audit("subprocess.Popen", ("exe", ["exe"], None, None))
    with pytest.raises(_test_conftest.CredentialIsolationViolation):
        synthetic_guard.audit("os.system", ("command",))


def test_unisolated_child_is_never_started(project_copy, tmp_path):
    """End to end: the live hook stops the spawn, even if the test hides the error."""
    marker = tmp_path / "child_started.txt"
    body = (
        "import os, subprocess, sys\n"
        "import pytest\n"
        f"CODE = {f'open({str(marker)!r}, chr(119)).close()'!r}\n"
        "def copy_then_pop():\n"
        "    env = dict(os.environ)\n"
        "    env.pop('UDEMY_DATA_DIR'); env.pop('UDEMY_ENV_FILE')\n"
        "    return env\n"
        "def path_only():\n"
        "    return {'PATH': os.environ.get('PATH', ''), 'SYSTEMROOT': os.environ.get('SYSTEMROOT', '')}\n"
        "def unapproved_credentials():\n"
        f"    return {{**os.environ, 'TELEGRAM_API_ID': {UNAPPROVED_ID!r}}}\n"
        "@pytest.mark.parametrize('build', [copy_then_pop, path_only, unapproved_credentials])\n"
        "def test_spawn(build):\n"
        "    try:\n"
        "        subprocess.run([sys.executable, '-c', CODE], env=build())\n"
        "    except Exception:\n"
        "        pass\n"
    )
    run = project_copy("pytest", store="valid", test_files={"test_spawn.py": body})
    assert run["exit_codes"] == [1]
    assert "3 passed, 3 errors" in run["output"], run["output"][-2000:]
    assert not marker.exists()
    assert UNAPPROVED_ID not in run["output"]


# ── F-3: synthetic values never leak between tests ──────────────────────────

# Runs in the throwaway project; each "leaves" test is followed by a check.
_LEAK_SEQUENCE = r'''
import os
import pytest

HOOKS = ("UDEMY_DATA_DIR", "UDEMY_ENV_FILE")
SEEN_FIRST = {key: os.environ.get(key) for key in HOOKS}  # collection baseline

@pytest.fixture(autouse=True)
def nothing_leaked_into_this_test(request):
    assert "TELEGRAM_API_ID" not in os.environ and "TELEGRAM_API_HASH" not in os.environ
    yield

@pytest.fixture(scope="module", autouse=True)
def baseline_hooks_before_function_fixtures():
    assert {key: os.environ.get(key) for key in HOOKS} == SEEN_FIRST
    yield

def write_both(value):
    os.environ["TELEGRAM_API_ID"] = value
    os.environ["TELEGRAM_API_HASH"] = value

def test_01_direct_write():
    write_both("1")

def test_02_direct_write_then_monkeypatch(monkeypatch):
    write_both("1")
    monkeypatch.setenv("TELEGRAM_API_ID", "2")
    monkeypatch.setenv("TELEGRAM_API_HASH", "2")

def test_03_monkeypatch_then_direct_write(monkeypatch):
    monkeypatch.setenv("TELEGRAM_API_ID", "2")
    write_both("1")

def test_04_direct_write_then_monkeypatch_delenv(monkeypatch):
    write_both("1")
    monkeypatch.delenv("TELEGRAM_API_ID")
    monkeypatch.delenv("TELEGRAM_API_HASH")

def test_05_expected_failure_after_writes(monkeypatch):
    write_both("1")
    monkeypatch.setenv("TELEGRAM_API_ID", "2")
    raise RuntimeError("synthetic")

@pytest.fixture
def writes_during_teardown():
    yield
    write_both("3")

def test_06_fixture_teardown_write(writes_during_teardown):
    pass

@pytest.fixture
def expected_teardown_error():
    yield
    write_both("3")
    raise RuntimeError("synthetic")

def test_07_teardown_error(expected_teardown_error):
    pass

@pytest.fixture
def expected_setup_error():
    write_both("4")
    raise RuntimeError("synthetic")

def test_08_setup_error(expected_setup_error):
    pass

def test_09_hooks_removed_directly():
    for key in HOOKS:
        os.environ.pop(key, None)
    write_both("5")

def test_10_last_check():
    assert all(os.environ.get(key) for key in HOOKS)
'''


def test_synthetic_values_never_reach_a_later_test(project_copy, tmp_path):
    # The "developer" values must stay invisible all session and return at the end.
    developer_env = {"TELEGRAM_API_ID": SYNTHETIC_ID, "TELEGRAM_API_HASH": SYNTHETIC_HASH}
    run = project_copy("pytest", developer_env=developer_env, test_files={"test_sequence.py": _LEAK_SEQUENCE})
    # Exactly the deliberate failure (05), teardown error (07) and setup error (08).
    assert "1 failed, 8 passed, 2 errors" in run["output"], run["output"][-3000:]
    for name in ("test_05_expected_failure", "test_07_teardown_error", "test_08_setup_error"):
        assert name in run["output"]
    assert run["environment_restored"] is True


def test_restoration_step_1_direct_write_then_monkeypatch(monkeypatch):
    os.environ["TELEGRAM_API_ID"] = SYNTHETIC_ID  # deliberate direct write
    monkeypatch.setenv("TELEGRAM_API_ID", SYNTHETIC_ID + "0")


def test_restoration_step_2_sees_no_leak():
    assert not any(key in os.environ for key in _CREDENTIAL_KEYS)
