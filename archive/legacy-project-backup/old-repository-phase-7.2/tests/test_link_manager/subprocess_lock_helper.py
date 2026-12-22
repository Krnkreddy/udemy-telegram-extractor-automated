"""
tests/test_link_manager/subprocess_lock_helper.py
=================================================

Subprocess helper script for Phase 6.1.1 & Phase 6.1.2 cross-process
concurrency, atomic locking, and process-lifetime shutdown tests.
"""

import os
import sys
import time
from pathlib import Path

# Add project root and src/ to sys.path
_project_root = Path(__file__).resolve().parent.parent.parent
_src_dir = _project_root / "src"
if str(_src_dir) not in sys.path:
    sys.path.insert(0, str(_src_dir))
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from udemy_link_manager.database.tracking_db import InstanceLock, TrackingDatabase
from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper


def main():
    if len(sys.argv) < 3:
        print("Usage: subprocess_lock_helper.py <command> <lock_file> [args...]", file=sys.stderr)
        sys.exit(2)

    command = sys.argv[1]
    lock_file = Path(sys.argv[2])
    lock = InstanceLock(lock_file=lock_file)

    if command == "acquire_and_hold":
        hold_seconds = float(sys.argv[3]) if len(sys.argv) > 3 else 10.0
        ready_file = Path(sys.argv[4]) if len(sys.argv) > 4 else None
        stop_trigger_file = Path(sys.argv[5]) if len(sys.argv) > 5 else None

        if lock.acquire():
            pid = os.getpid()
            print(f"ACQUIRED {pid}", flush=True)
            if ready_file:
                ready_file.write_text(str(pid), encoding="utf-8")
            start_t = time.time()
            while time.time() - start_t < hold_seconds:
                if stop_trigger_file and stop_trigger_file.exists():
                    break
                time.sleep(0.05)
            lock.release()
            print("RELEASED", flush=True)
            sys.exit(0)
        else:
            print("FAILED", flush=True)
            sys.exit(1)

    elif command == "acquire_and_crash":
        ready_file = Path(sys.argv[3]) if len(sys.argv) > 3 else None
        if lock.acquire():
            pid = os.getpid()
            print(f"CRASHING_WITH_LOCK {pid}", flush=True)
            if ready_file:
                ready_file.write_text(str(pid), encoding="utf-8")
            # Abrupt exit without calling release()
            os._exit(0)
        else:
            print("FAILED", flush=True)
            sys.exit(1)

    elif command == "try_acquire":
        if lock.acquire():
            print(f"ACQUIRED {os.getpid()}", flush=True)
            lock.release()
            sys.exit(0)
        else:
            print("FAILED", flush=True)
            sys.exit(1)

    elif command == "release_without_ownership":
        lock.release()
        print("RELEASE_ATTEMPTED", flush=True)
        sys.exit(0)

    elif command == "sync_race":
        sync_file = Path(sys.argv[3])
        # Spin-wait until synchronization trigger file is created
        start_wait = time.time()
        while not sync_file.exists() and (time.time() - start_wait < 5.0):
            time.sleep(0.005)

        if lock.acquire():
            print(f"ACQUIRED {os.getpid()}", flush=True)
            time.sleep(0.2)
            lock.release()
            sys.exit(0)
        else:
            print("FAILED", flush=True)
            sys.exit(1)

    elif command == "sync_race_barrier":
        # Args: lock_file ready_file go_file attempt_done_file release_file
        ready_file = Path(sys.argv[3])
        go_file = Path(sys.argv[4])
        attempt_done_file = Path(sys.argv[5])
        release_file = Path(sys.argv[6])

        # Signal that imports are complete and child is parked at barrier
        ready_file.write_text(str(os.getpid()), encoding="utf-8")

        start_wait = time.time()
        while not go_file.exists() and (time.time() - start_wait < 10.0):
            time.sleep(0.005)

        if lock.acquire():
            attempt_done_file.write_text(f"WIN {os.getpid()}", encoding="utf-8")
            # Winner holds lock continuously until parent confirms all contenders tried
            hold_wait = time.time()
            while not release_file.exists() and (time.time() - hold_wait < 10.0):
                time.sleep(0.01)
            print(f"ACQUIRED {os.getpid()}", flush=True)
            lock.release()
            sys.exit(0)
        else:
            attempt_done_file.write_text(f"LOSE {os.getpid()}", encoding="utf-8")
            print("FAILED", flush=True)
            sys.exit(1)

    elif command == "run_real_app_preservation":
        # Runs real udemy_link_manager.app.run_app() (or open_link_manager.main launcher)
        # with an active OpeningWorker blocked on release_worker_file, verifying finite-timeout
        # warning diagnostics, kernel lock retention, and exit only after worker cleanup.
        # Args: lock_file db_file drain_ms max_wait_ms ready_file active_file release_file finished_file [use_launcher]
        db_file = Path(sys.argv[3])
        drain_ms = int(sys.argv[4])
        max_wait_ms = int(sys.argv[5])
        ready_file = Path(sys.argv[6])
        active_file = Path(sys.argv[7])
        release_file = Path(sys.argv[8])
        finished_file = Path(sys.argv[9])
        use_launcher = (len(sys.argv) > 10 and sys.argv[10] == "launcher")

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from unittest.mock import patch
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import QApplication
        from udemy_link_manager.app import run_app
        from udemy_link_manager.models import LinkItem, LinkStatus, EventType
        from udemy_link_manager.services.browser_service import BrowserLauncherInterface
        from udemy_link_manager.workers.opening_worker import OpeningWorker

        app = QApplication.instance() or QApplication(["--platform", "offscreen"])
        tdb = TrackingDatabase(db_path=db_file)

        class GatedLauncher(BrowserLauncherInterface):
            def launch(self, url: str) -> tuple[bool, str]:
                active_file.write_text(str(os.getpid()), encoding="utf-8")
                t0 = time.time()
                while not release_file.exists() and (time.time() - t0 < 20.0):
                    time.sleep(0.02)
                return True, "Launched after gate"

        class UnstoppableOpeningWorker(OpeningWorker):
            def stop(self) -> None:
                # Simulate an active in-flight launch operation that finishes only after release_file
                self.batch_stopped.emit()

            def run(self) -> None:
                try:
                    super().run()
                finally:
                    finished_file.write_text("WORKER_FINISHED_CLEANLY", encoding="utf-8")

        item = LinkItem(
            index=1,
            original_url="https://www.udemy.com/course/preservation-test/?couponCode=FREE",
            canonical_url="https://www.udemy.com/course/preservation-test/",
            course_slug="preservation-test",
            coupon_code="FREE",
            status=LinkStatus.REMAINING,
            source="test",
        )
        worker = UnstoppableOpeningWorker(
            items=[item],
            delay_seconds=0.1,
            event_type=EventType.INITIAL_BATCH,
            db=tdb,
            launcher=GatedLauncher(),
        )

        def mock_exec():
            ready_file.write_text(str(os.getpid()), encoding="utf-8")
            AbandonedWorkerReaper.register_and_start(worker)
            t0 = time.time()
            while not active_file.exists() and (time.time() - t0 < 5.0):
                time.sleep(0.01)
            return 0

        if use_launcher:
            import open_link_manager
            orig_run_app = open_link_manager.run_app

            def _wrapped_run_app(argv=None):
                return orig_run_app(
                    argv=argv,
                    db=tdb,
                    lock=lock,
                    drain_timeout_ms=drain_ms,
                    max_shutdown_wait_ms=max_wait_ms,
                )

            with patch.object(QApplication, "exec", side_effect=mock_exec), patch.object(
                open_link_manager, "run_app", side_effect=_wrapped_run_app
            ), patch.object(sys, "argv", ["open_link_manager.py"]):
                open_link_manager.main()
        else:
            with patch.object(QApplication, "exec", side_effect=mock_exec):
                code = run_app(
                    argv=["open_link_manager.py"],
                    db=tdb,
                    lock=lock,
                    drain_timeout_ms=drain_ms,
                    max_shutdown_wait_ms=max_wait_ms,
                )
            sys.exit(code)

    elif command == "run_worker_with_preservation":
        # Process A: Runs worker for work_seconds, executes Phase 6.1.2 shutdown with preservation
        work_seconds = float(sys.argv[3])
        ready_file = Path(sys.argv[4])
        running_file = Path(sys.argv[5])
        finished_file = Path(sys.argv[6])
        db_file = Path(sys.argv[7]) if len(sys.argv) > 7 else lock_file.with_suffix(".sqlite3")

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication(["test"])

        if not lock.acquire():
            print("LOCK_ACQUIRE_FAILED", flush=True)
            sys.exit(2)

        ready_file.write_text(str(os.getpid()), encoding="utf-8")

        class StubbornWorker(QThread):
            def __init__(self, db_path: Path):
                super().__init__()
                self.db_path = db_path
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

            def stop(self):
                self.cancelled = True

            def run(self):
                # Worker accesses SQLite tracking database and performs periodic operations
                tdb = TrackingDatabase(db_path=self.db_path)
                iterations = int(work_seconds * 10)
                for _ in range(iterations):
                    running_file.write_text(str(time.time()), encoding="utf-8")
                    time.sleep(0.1)
                finished_file.write_text("WORKER_FINISHED_CLEANLY", encoding="utf-8")

        worker = StubbornWorker(db_file)
        AbandonedWorkerReaper.register_and_start(worker)

        # Spin until worker is actively running
        while not running_file.exists():
            time.sleep(0.01)

        # Now execute Phase 6.1.2/6.1.4 shutdown path:
        # 1. Fast cooperative drain (short timeout, e.g. 300ms)
        drain_timeout_ms = 300
        all_clean = AbandonedWorkerReaper.drain_workers(timeout_ms=drain_timeout_ms)

        if not all_clean:
            # 2. Process preservation wait (preserves process until worker completes)
            all_clean = AbandonedWorkerReaper.wait_for_all_workers(poll_interval_ms=50)

        if all_clean:
            lock.release()
            print("SHUTDOWN_CLEAN", flush=True)
            sys.exit(0)
        else:
            print("SHUTDOWN_INCOMPLETE_RETAINED", flush=True)
            sys.exit(1)

    elif command == "run_worker_with_premature_exit":
        # Simulates the old Phase 6.1.1 defect: exits immediately when drain expires
        work_seconds = float(sys.argv[3])
        ready_file = Path(sys.argv[4])
        running_file = Path(sys.argv[5])
        finished_file = Path(sys.argv[6])
        db_file = Path(sys.argv[7]) if len(sys.argv) > 7 else lock_file.with_suffix(".sqlite3")

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication(["test"])

        if not lock.acquire():
            print("LOCK_ACQUIRE_FAILED", flush=True)
            sys.exit(2)

        ready_file.write_text(str(os.getpid()), encoding="utf-8")

        class StubbornWorker(QThread):
            def __init__(self, db_path: Path):
                super().__init__()
                self.db_path = db_path
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

            def stop(self):
                self.cancelled = True

            def run(self):
                tdb = TrackingDatabase(db_path=self.db_path)
                iterations = int(work_seconds * 10)
                for _ in range(iterations):
                    running_file.write_text(str(time.time()), encoding="utf-8")
                    time.sleep(0.1)
                finished_file.write_text("WORKER_FINISHED_CLEANLY", encoding="utf-8")

        worker = StubbornWorker(db_file)
        AbandonedWorkerReaper.register_and_start(worker)

        while not running_file.exists():
            time.sleep(0.01)

        # Old Phase 6.1.1 behavior: drain for 300ms, then exit immediately
        drain_timeout_ms = 300
        all_clean = AbandonedWorkerReaper.drain_workers(timeout_ms=drain_timeout_ms)

        if not all_clean:
            # Did NOT wait; returned 1 and exited immediately
            # lock.release() was not called, but sys.exit(1) terminated process
            sys.exit(1)

        lock.release()
        sys.exit(0)

    else:
        print(f"Unknown command: {command}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
