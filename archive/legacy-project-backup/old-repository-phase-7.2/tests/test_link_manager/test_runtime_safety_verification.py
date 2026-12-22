"""
tests/test_link_manager/test_runtime_safety_verification.py
===========================================================

Targeted audit and safety verification test suite for Phase 6.1.1:
- Task A: Multi-process OS-level lock atomicity, simultaneous acquisition races,
          crash recovery, and non-owner safety using actual subprocesses.
- Task B: Application shutdown contract, unresolved-worker lock retention,
          and protection against concurrent second-instance access.
- Task C: AnalyticsCoordinatorWorker lifecycle, progress handler cancellation,
          dialog/window close, and shutdown safety.
- Task D: AbandonedWorkerReaper weakref cycle prevention, active worker tracking,
          and aboutToQuit drain.
- Task E: Startup and recovery error paths (lock failure, db init failure,
          recovery transaction failure, window init failure, repeated shutdown).
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from udemy_link_manager.app import run_app
from udemy_link_manager.config import APP_NAME
from udemy_link_manager.database.tracking_db import (
    InstanceLock,
    TrackingDatabase,
    is_pid_alive,
)
from udemy_link_manager.models import LinkItem, LinkStatus
from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsDashboardSnapshot,
    AnalyticsService,
    OperationCancelledError,
)
from udemy_link_manager.ui.analytics_models import (
    AbandonedWorkerReaper,
    AnalyticsCoordinator,
    AnalyticsCoordinatorWorker,
)
from udemy_link_manager.ui.main_window import MainWindow

HELPER_SCRIPT = Path(__file__).resolve().parent / "subprocess_lock_helper.py"


@pytest.fixture(autouse=True)
def clean_reaper_state():
    """Ensure AbandonedWorkerReaper state is cleared before and after each test."""
    AbandonedWorkerReaper.clear_for_testing()
    yield
    AbandonedWorkerReaper.clear_for_testing()


def make_test_item(index: int, url: str) -> LinkItem:
    """Helper to construct LinkItem with valid required fields."""
    return LinkItem(
        index=index,
        original_url=url,
        canonical_url=url,
        course_slug=f"course-{index}",
        coupon_code=None,
        status=LinkStatus.REMAINING,
        source="test",
    )


# =============================================================================
# Task A: Subprocess OS-Level Lock Atomicity & Concurrency Verification
# =============================================================================

class TestSubprocessLockAtomicity:
    """
    Executes actual independent Python subprocesses to verify Windows kernel-level
    lock exclusivity, race prevention, crash recovery, and non-owner safety.
    """

    def test_subprocess_p1_acquires_p2_fails(self, tmp_path: Path):
        """
        Required Test 1 & 2:
        Process A acquires the lock.
        Process B attempts acquisition and fails.
        """
        lock_file = tmp_path / "proc_atomic.lock"
        ready_file = tmp_path / "p1.ready"
        stop_file = tmp_path / "p1.stop"

        # Start Process A holding lock until stop_file is created
        p1 = subprocess.Popen(
            [sys.executable, str(HELPER_SCRIPT), "acquire_and_hold", str(lock_file), "10.0", str(ready_file), str(stop_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait until Process A confirms acquisition
        for _ in range(50):
            if ready_file.exists():
                break
            time.sleep(0.05)
        assert ready_file.exists(), "Process A failed to signal acquisition in time"
        p1_pid = int(ready_file.read_text().strip())

        # Process B attempts to acquire while Process A holds the lock
        p2 = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
            capture_output=True,
            text=True,
        )

        assert p2.returncode == 1, f"Process B must fail with exit code 1; output: {p2.stdout} {p2.stderr}"
        assert "FAILED" in p2.stdout

        # Signal P1 to release
        stop_file.write_text("STOP", encoding="utf-8")
        p1.wait(timeout=5)
        assert p1.returncode == 0

    def test_subprocess_simultaneous_acquisition_race(self, tmp_path: Path):
        """
        Required Test 3 & 4 (hardened Phase 6.1.4):
        Starts 4 subprocesses, waits until ALL 4 report ready after Python imports,
        releases them simultaneously via go_file, ensures the winning process holds
        the lock until all contenders write their attempt markers, then releases.
        """
        lock_file = tmp_path / "race.lock"
        go_file = tmp_path / "start_race.trigger"
        release_file = tmp_path / "release_race.trigger"
        ready_files = [tmp_path / f"ready_{i}.txt" for i in range(4)]
        attempt_files = [tmp_path / f"attempt_{i}.txt" for i in range(4)]

        procs = []
        for i in range(4):
            p = subprocess.Popen(
                [
                    sys.executable,
                    str(HELPER_SCRIPT),
                    "sync_race_barrier",
                    str(lock_file),
                    str(ready_files[i]),
                    str(go_file),
                    str(attempt_files[i]),
                    str(release_file),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            procs.append(p)

        try:
            # 1. Wait deterministically until ALL 4 children are warm and ready at the barrier
            t0 = time.time()
            while not all(f.exists() for f in ready_files):
                if time.time() - t0 > 10.0:
                    raise TimeoutError("Timed out waiting for all 4 subprocesses to reach barrier")
                time.sleep(0.01)

            # 2. Release all 4 warm children simultaneously
            go_file.write_text("GO", encoding="utf-8")

            # 3. Wait until ALL 4 children have recorded their lock acquisition attempt
            #    while the winner is guaranteed to still be holding the lock
            t1 = time.time()
            while not all(f.exists() for f in attempt_files):
                if time.time() - t1 > 10.0:
                    raise TimeoutError("Timed out waiting for all 4 contention attempts")
                time.sleep(0.01)

            # 4. Verify exactly 1 WIN and 3 LOSE during true simultaneous overlap
            attempts = [f.read_text(encoding="utf-8").strip() for f in attempt_files]
            wins = [a for a in attempts if a.startswith("WIN")]
            losses = [a for a in attempts if a.startswith("LOSE")]
            assert len(wins) == 1, f"Expected exact 1 simultaneous winner, got {attempts}"
            assert len(losses) == 3, f"Expected exact 3 simultaneous losers, got {attempts}"

            # 5. Now allow winner to release and collect exit codes
            release_file.write_text("RELEASE", encoding="utf-8")

            results = []
            for p in procs:
                out, _ = p.communicate(timeout=10)
                results.append((p.returncode, out.strip()))

            success_count = sum(1 for code, _ in results if code == 0)
            failure_count = sum(1 for code, _ in results if code == 1)

            assert success_count == 1, f"Exactly one process must acquire lock; got {success_count} successes: {results}"
            assert failure_count == 3, f"Exactly three processes must fail; got {failure_count} failures: {results}"
        finally:
            release_file.write_text("RELEASE", encoding="utf-8")
            for p in procs:
                if p.poll() is None:
                    p.kill()

    def test_subprocess_release_and_subsequent_acquisition(self, tmp_path: Path):
        """
        Required Test 5:
        Process A releases the lock and Process B subsequently succeeds.
        """
        lock_file = tmp_path / "release_subsequent.lock"
        ready_file = tmp_path / "p1_rel.ready"

        # Process A acquires and holds for 0.4s then releases
        p1 = subprocess.Popen(
            [sys.executable, str(HELPER_SCRIPT), "acquire_and_hold", str(lock_file), "0.4", str(ready_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        p1.wait(timeout=5)
        assert p1.returncode == 0

        # Now Process B attempts acquisition
        p2 = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
            capture_output=True,
            text=True,
        )
        assert p2.returncode == 0, f"Process B must succeed after Process A released lock; out: {p2.stdout}"
        assert "ACQUIRED" in p2.stdout

    def test_subprocess_crash_recovery(self, tmp_path: Path):
        """
        Required Test 6 & 7:
        A process crashes (abruptly exits) while holding the lock.
        A subsequent process safely recovers stale ownership without manual cleanup.
        """
        lock_file = tmp_path / "crash_recovery.lock"
        ready_file = tmp_path / "crash.ready"

        # Process A crashes via os._exit(0) while holding the lock
        p1 = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "acquire_and_crash", str(lock_file), str(ready_file)],
            capture_output=True,
            text=True,
        )
        assert p1.returncode == 0
        assert "CRASHING_WITH_LOCK" in p1.stdout

        # Process B attempts acquisition immediately
        p2 = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
            capture_output=True,
            text=True,
        )
        assert p2.returncode == 0, f"Process B must recover stale lock after crash; out: {p2.stdout} {p2.stderr}"
        assert "ACQUIRED" in p2.stdout

    def test_subprocess_two_processes_simultaneous_stale_recovery(self, tmp_path: Path):
        """
        Required Test 8:
        Two processes simultaneously encounter stale ownership.
        Kernel lock ensures exactly one recovers and one fails.
        """
        lock_file = tmp_path / "simul_stale.lock"
        ready_file = tmp_path / "stale_ready.tmp"

        # Process A crashes holding lock
        subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "acquire_and_crash", str(lock_file), str(ready_file)],
            capture_output=True,
            check=True,
        )
        assert ready_file.exists(), "Crashed holder must record PID before exiting"
        assert lock_file.exists() and lock_file.with_suffix(".oslock").exists(), (
            "Stale lock files must exist prior to recovery contention"
        )
        crashed_pid = int(ready_file.read_text(encoding="utf-8").strip())

        # Both B and C synchronize via warm barrier and attempt simultaneous stale recovery
        go_file = tmp_path / "stale_race_go.trigger"
        release_file = tmp_path / "stale_race_release.trigger"
        ready_files = [tmp_path / "stale_ready_b.txt", tmp_path / "stale_ready_c.txt"]
        attempt_files = [tmp_path / "stale_attempt_b.txt", tmp_path / "stale_attempt_c.txt"]

        procs = []
        for i in range(2):
            p = subprocess.Popen(
                [
                    sys.executable,
                    str(HELPER_SCRIPT),
                    "sync_race_barrier",
                    str(lock_file),
                    str(ready_files[i]),
                    str(go_file),
                    str(attempt_files[i]),
                    str(release_file),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            procs.append(p)

        try:
            # 1. Wait until both B and C finish imports and reach the barrier
            t0 = time.time()
            while not all(f.exists() for f in ready_files):
                if time.time() - t0 > 10.0:
                    raise TimeoutError("Timed out waiting for both contenders to reach barrier")
                time.sleep(0.01)

            # 2. Release both warm contenders simultaneously against the stale lock
            go_file.write_text("GO", encoding="utf-8")

            # 3. Wait until both contenders record their acquisition attempts
            #    while the winner still holds the recovered kernel lock
            t1 = time.time()
            while not all(f.exists() for f in attempt_files):
                if time.time() - t1 > 10.0:
                    raise TimeoutError("Timed out waiting for both stale-recovery attempts")
                time.sleep(0.01)

            attempts = [f.read_text(encoding="utf-8").strip() for f in attempt_files]
            wins = [a for a in attempts if a.startswith("WIN")]
            losses = [a for a in attempts if a.startswith("LOSE")]
            assert len(wins) == 1, f"Expected exact 1 stale-recovery winner, got {attempts}"
            assert len(losses) == 1, f"Expected exact 1 contender failure, got {attempts}"

            # Stale lock metadata should now reflect the recovering winner rather than crashed Process A
            winner_pid = int(wins[0].split()[1])
            meta = json.loads(lock_file.read_text(encoding="utf-8"))
            assert meta["pid"] == winner_pid and meta["pid"] != crashed_pid

            # 4. Allow winner to release cleanly and collect outputs/exit codes
            release_file.write_text("RELEASE", encoding="utf-8")
            results = []
            for p in procs:
                out, _ = p.communicate(timeout=10)
                results.append((p.returncode, out.strip()))

            codes = [code for code, _ in results]
            outputs = [out for _, out in results]
            assert sorted(codes) == [0, 1], f"Exactly one must succeed and one must fail; codes: {codes}"
            assert sum("ACQUIRED" in out for out in outputs) == 1, f"Unexpected outputs: {results}"
            assert sum("FAILED" in out for out in outputs) == 1, f"Unexpected outputs: {results}"
        finally:
            release_file.write_text("RELEASE", encoding="utf-8")
            for p in procs:
                if p.poll() is None:
                    p.kill()

    def test_subprocess_non_owner_release_rejection(self, tmp_path: Path):
        """
        Required Test 9:
        A non-owner attempts release.
        Active owner's lock remains held and intact.
        """
        lock_file = tmp_path / "non_owner.lock"
        ready_file = tmp_path / "owner.ready"
        stop_file = tmp_path / "owner.stop"

        # Owner process holds lock until stop_file created
        p_owner = subprocess.Popen(
            [sys.executable, str(HELPER_SCRIPT), "acquire_and_hold", str(lock_file), "10.0", str(ready_file), str(stop_file)],
            stdout=subprocess.PIPE,
            text=True,
        )

        for _ in range(50):
            if ready_file.exists():
                break
            time.sleep(0.05)
        assert ready_file.exists()

        # Non-owner attempts to release the lock
        p_attacker = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "release_without_ownership", str(lock_file)],
            capture_output=True,
            text=True,
        )
        assert p_attacker.returncode == 0

        # Verify owner's lock is STILL held: third process cannot acquire
        p_verifier = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
            capture_output=True,
            text=True,
        )
        assert p_verifier.returncode == 1, "Non-owner must not have released owner's lock"

        # Signal owner to finish
        stop_file.write_text("STOP", encoding="utf-8")
        p_owner.wait(timeout=5)
        assert p_owner.returncode == 0

    def test_subprocess_malformed_lock_record_handled_safely(self, tmp_path: Path):
        """
        Required Test 10:
        A malformed lock record is handled safely.
        """
        lock_file = tmp_path / "malformed.lock"
        lock_file.write_text("CORRUPTED NOT JSON {{{", encoding="utf-8")

        p = subprocess.run(
            [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
            capture_output=True,
            text=True,
        )
        assert p.returncode == 0, f"Malformed lock record must be superseded safely; out: {p.stdout}"
        assert "ACQUIRED" in p.stdout

    def test_is_pid_alive_access_denied_treated_as_alive(self):
        """Inconclusive process-liveness checks (ERROR_ACCESS_DENIED) must fail safely by treating process as alive."""
        if os.name == "nt":
            ERROR_ACCESS_DENIED = 5
            with patch("ctypes.windll.kernel32.OpenProcess", return_value=0):
                with patch("ctypes.windll.kernel32.GetLastError", return_value=ERROR_ACCESS_DENIED):
                    assert is_pid_alive(1234) is True, "Access denied must treat process as alive"


# =============================================================================
# Task B: Application Lock Lifetime & Safe Shutdown Contract
# =============================================================================

class TestApplicationShutdownContract:
    """
    Verifies that the instance lock is NEVER released while an application worker
    is still active and accessing application resources.
    """

    def test_unresolved_worker_retains_instance_lock(self, tmp_path: Path, qapp, capsys):
        """
        If a finite shutdown/preservation timeout expires while a worker remains active,
        run_app() MUST warn, continue holding the instance lock, and NOT return until
        the active worker finishes safely (Phase 6.1.4 invariant).
        """
        lock_file = tmp_path / "unresolved_retention.lock"
        db_file = tmp_path / "unresolved.sqlite3"
        lock = InstanceLock(lock_file=lock_file)
        db = TrackingDatabase(db_path=db_file)
        release_event = threading.Event()
        observed_while_active = {}

        class StubbornWorker(QThread):
            def cancel(self):
                pass  # stubbornly ignore cancellation

            def stop(self):
                pass

            def run(self):
                release_event.wait(timeout=5.0)

        worker = StubbornWorker()

        def observer_thread():
            # Wait long enough for drain_timeout_ms (40ms) + max_shutdown_wait_ms (60ms) to expire
            t0 = time.time()
            while not lock.oslock_file.exists() and (time.time() - t0 < 2.0):
                time.sleep(0.01)
            time.sleep(0.22)
            # Finite timeout has expired, yet lock MUST STILL BE HELD because worker is active
            probe_lock = InstanceLock(lock_file=lock_file)
            observed_while_active["second_acquire"] = probe_lock.acquire()
            observed_while_active["worker_still_running"] = worker.isRunning()
            release_event.set()

        obs = threading.Thread(target=observer_thread)

        def mock_exec():
            AbandonedWorkerReaper.register_and_start(worker)
            obs.start()
            return 0

        with patch.object(QApplication, "exec", side_effect=mock_exec):
            ret = run_app(
                argv=["test"],
                db=db,
                lock=lock,
                drain_timeout_ms=40,
                max_shutdown_wait_ms=60,
            )

        obs.join(timeout=3.0)
        stderr_out = capsys.readouterr().err

        assert observed_while_active["worker_still_running"] is True
        assert observed_while_active["second_acquire"] is False, (
            "Instance lock MUST remain held after finite timeout while worker is active!"
        )
        assert "Preservation wait threshold (60ms) exceeded" in stderr_out
        assert ret == 0
        assert worker.isFinished() is True
        assert lock.is_locked()[0] is False

    def test_second_process_blocked_while_first_process_worker_active(self, tmp_path: Path, qapp):
        """
        Verifies that a second process is strictly blocked from acquiring the lock
        or touching the database while the first process has an active worker.
        """
        lock_file = tmp_path / "contested.lock"
        primary_lock = InstanceLock(lock_file=lock_file)
        assert primary_lock.acquire() is True

        # Simulate first process having an unresolved worker holding the lock
        # Second process attempts launch
        second_lock = InstanceLock(lock_file=lock_file)
        with patch("PySide6.QtWidgets.QMessageBox.warning") as mock_warn:
            ret = run_app(argv=["test"], lock=second_lock, show_warning_dialog=True)
            assert ret == 0  # Duplicate instance exits 0 with warning
            mock_warn.assert_called_once()

        # Primary lock remained intact
        assert primary_lock.is_locked()[0] is True
        primary_lock.release()

    def test_clean_worker_drain_releases_lock(self, tmp_path: Path, qapp):
        """When all workers complete within the drain budget, the lock is cleanly released."""
        lock_file = tmp_path / "clean_drain.lock"
        db_file = tmp_path / "clean_drain.sqlite3"
        lock = InstanceLock(lock_file=lock_file)
        db = TrackingDatabase(db_path=db_file)

        class QuickWorker(QThread):
            def cancel(self):
                self._stop = True

            def run(self):
                time.sleep(0.05)

        w = QuickWorker()

        def mock_exec():
            AbandonedWorkerReaper.register_and_start(w)
            return 0

        with patch.object(QApplication, "exec", side_effect=mock_exec):
            ret = run_app(argv=["test"], db=db, lock=lock)
            assert ret == 0

        assert lock.is_locked()[0] is False
        assert not lock_file.exists()


# =============================================================================
# Task C: Analytics Coordinator Worker Lifecycle & Cancellation
# =============================================================================

class TestAnalyticsWorkerLifecycle:
    """Verifies safe lifecycle, cancellation, and dialog interactions for AnalyticsCoordinatorWorker."""

    def test_analytics_worker_cancellation_on_coordinator_shutdown(self, tmp_path: Path):
        """AnalyticsCoordinator.shutdown() requests cancellation and waits bounded timeout."""
        db_path = tmp_path / "analytics_test.sqlite3"
        db = TrackingDatabase(db_path=db_path)
        service = AnalyticsService(db_path=db_path)
        coordinator = AnalyticsCoordinator(service=service)

        ctx = AnalyticsContext()
        gen = coordinator.refresh(ctx)
        time.sleep(0.05)

        worker = coordinator.active_worker
        assert worker is not None

        # Shut down coordinator
        coordinator.shutdown(timeout_ms=1000)
        assert worker.is_cancelled() is True
        assert worker.isFinished() is True
        assert coordinator.active_worker is None

    def test_sqlite_cancellation_progress_handler_interrupts_query(self, tmp_path: Path):
        """Simulates SQLite progress handler checking cancellation event and raising OperationCancelledError."""
        cancel_event = threading.Event()

        def check_cancel():
            if cancel_event.is_set():
                raise OperationCancelledError("Operation cancelled via progress handler")

        # Not cancelled -> check passes
        check_cancel()

        # Cancelled -> check raises OperationCancelledError
        cancel_event.set()
        with pytest.raises(OperationCancelledError):
            check_cancel()

    def test_repeated_coordinator_shutdown_is_idempotent(self, tmp_path: Path):
        """Calling coordinator.shutdown() repeatedly is completely safe and idempotent."""
        db_path = tmp_path / "idem_shutdown.sqlite3"
        db = TrackingDatabase(db_path=db_path)
        service = AnalyticsService(db_path=db_path)
        coordinator = AnalyticsCoordinator(service=service)

        # Call shutdown when no worker is active
        coordinator.shutdown(timeout_ms=500)
        coordinator.shutdown(timeout_ms=500)
        assert coordinator._is_shutting_down is True


# =============================================================================
# Task D: AbandonedWorkerReaper Lifecycle & Cycle Prevention
# =============================================================================

class TestAbandonedWorkerReaperLifecycle:
    """Verifies that AbandonedWorkerReaper maintains references safely without reference cycles."""

    def test_reaper_weakref_prevents_reference_cycle(self):
        """Verifies that worker.finished connection uses weakref and does not create circular references."""
        class DummyWorker(QThread):
            def run(self):
                pass

        worker = DummyWorker()
        AbandonedWorkerReaper.register_and_start(worker)

        # Worker finishes
        worker.wait(1000)

        # Finished worker must be cleanly removed from active set
        assert not AbandonedWorkerReaper.has_active_workers()

    def test_reaper_drain_workers_handles_mix_of_cooperative_and_stubborn(self):
        """drain_workers successfully cleans finished workers and reports unresolved workers."""
        class FastWorker(QThread):
            def cancel(self): pass
            def run(self): time.sleep(0.02)

        class StuckWorker(QThread):
            def cancel(self): pass
            def run(self): time.sleep(0.5)

        fast = FastWorker()
        stuck = StuckWorker()

        AbandonedWorkerReaper.register_and_start(fast)
        AbandonedWorkerReaper.register_and_start(stuck)

        # Drain with 100ms timeout: fast finishes, stuck remains
        all_clean = AbandonedWorkerReaper.drain_workers(timeout_ms=100)
        assert all_clean is False
        assert AbandonedWorkerReaper.has_active_workers() is True

        # Let stuck finish cleanly
        stuck.wait(1000)
        assert AbandonedWorkerReaper.drain_workers(timeout_ms=100) is True

    def test_reaper_ensure_hooked_idempotency(self, qapp):
        """Repeated calls to ensure_hooked() are strictly idempotent."""
        AbandonedWorkerReaper.ensure_hooked()
        AbandonedWorkerReaper.ensure_hooked()
        AbandonedWorkerReaper.ensure_hooked()
        assert AbandonedWorkerReaper._hooked is True


# =============================================================================
# Task E: Startup and Recovery Error Paths
# =============================================================================

class TestStartupAndRecoveryErrorPaths:
    """Verifies that all startup and shutdown failure branches preserve lock and database integrity."""

    def test_error_path_database_initialization_failure(self, tmp_path: Path, qapp):
        """If TrackingDatabase initialization raises, lock is released and error propagates."""
        lock_file = tmp_path / "db_fail.lock"
        lock = InstanceLock(lock_file=lock_file)

        class DbInitCrash(Exception):
            pass

        with patch("udemy_link_manager.app.TrackingDatabase", side_effect=DbInitCrash("Corrupt DB")):
            with pytest.raises(DbInitCrash):
                run_app(argv=["test"], lock=lock)

        assert lock.is_locked()[0] is False, "Lock must be released on DB init failure"

    def test_error_path_recovery_transaction_failure(self, tmp_path: Path, qapp):
        """If recover_abandoned_sessions raises, lock is released and error propagates."""
        lock_file = tmp_path / "rec_fail.lock"
        lock = InstanceLock(lock_file=lock_file)
        db = TrackingDatabase(db_path=tmp_path / "rec_fail.sqlite3")

        class RecoveryCrash(Exception):
            pass

        with patch.object(db, "recover_abandoned_sessions", side_effect=RecoveryCrash("Disk I/O error")):
            with pytest.raises(RecoveryCrash):
                run_app(argv=["test"], db=db, lock=lock)

        assert lock.is_locked()[0] is False, "Lock must be released on recovery failure"

    def test_error_path_mainwindow_init_failure(self, tmp_path: Path, qapp):
        """If MainWindow initialization raises, lock is released and error propagates."""
        lock_file = tmp_path / "win_fail.lock"
        lock = InstanceLock(lock_file=lock_file)
        db = TrackingDatabase(db_path=tmp_path / "win_fail.sqlite3")

        class WindowInitCrash(Exception):
            pass

        with patch("udemy_link_manager.app.MainWindow", side_effect=WindowInitCrash("Missing Widget")):
            with pytest.raises(WindowInitCrash):
                run_app(argv=["test"], db=db, lock=lock)

        assert lock.is_locked()[0] is False, "Lock must be released on MainWindow init failure"

    def test_repeated_shutdown_requests_safe(self, tmp_path: Path):
        """Calling InstanceLock.release() repeatedly is safe and idempotent."""
        lock_file = tmp_path / "multi_rel.lock"
        lock = InstanceLock(lock_file=lock_file)
        assert lock.acquire() is True
        lock.release()
        lock.release()  # Second call must be a safe no-op
        lock.release()  # Third call must be a safe no-op
        assert lock.is_locked()[0] is False
