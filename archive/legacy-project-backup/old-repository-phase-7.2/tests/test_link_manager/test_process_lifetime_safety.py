"""
tests/test_link_manager/test_process_lifetime_safety.py
=======================================================

Comprehensive Phase 6.1.2 verification suite proving process-lifetime safety,
kernel lock ownership preservation, and application shutdown contract invariants:

1. Deterministic subprocess reproduction of premature exit defect (Phase 6.1.1 policy).
2. Deterministic subprocess verification of process-preservation guarantee (Phase 6.1.2).
3. Kernel lock handle lifetime verification.
4. Prevention of new worker startup after shutdown initiation (race elimination).
5. Safe teardown and regression compatibility.
"""

import os
import sys
import time
import subprocess
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import InstanceLock, TrackingDatabase
from udemy_link_manager.ui.analytics_models import (
    AbandonedWorkerReaper,
    AnalyticsCoordinator,
    AnalyticsCoordinatorWorker,
    AnalyticsContext,
    AnalyticsService,
)
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.models import LinkItem, LinkStatus, EventType
from udemy_link_manager.app import run_app

HELPER_SCRIPT = Path(__file__).parent / "subprocess_lock_helper.py"


class TestPrematureExitDefectReproduction:
    """
    Subprocess reproduction of the Phase 6.1.1 defect:
    Proves that merely not calling lock.release() does NOT preserve kernel lock
    ownership if the application process exits via sys.exit(1) while a worker is active.
    """

    def test_reproduce_premature_exit_drops_kernel_lock(self, tmp_path: Path):
        lock_file = tmp_path / "defect_repro.lock"
        db_file = tmp_path / "defect_repro.sqlite3"
        ready_file = tmp_path / "proc_a_ready.txt"
        running_file = tmp_path / "worker_running.txt"
        finished_file = tmp_path / "worker_finished.txt"

        # Worker planned to run for 1.0 seconds
        work_seconds = 1.0

        # Process A runs with old premature exit policy (drains 300ms then exits 1)
        p_a = subprocess.Popen([
            sys.executable,
            str(HELPER_SCRIPT),
            "run_worker_with_premature_exit",
            str(lock_file),
            str(work_seconds),
            str(ready_file),
            str(running_file),
            str(finished_file),
            str(db_file),
        ])

        try:
            # Wait for Process A to start and worker to be active
            t0 = time.time()
            while not ready_file.exists() or not running_file.exists():
                if p_a.poll() is not None:
                    raise RuntimeError(f"Process A died prematurely with code {p_a.returncode}")
                time.sleep(0.02)
                if time.time() - t0 > 5.0:
                    raise TimeoutError("Process A startup timed out")

            pid_a = ready_file.read_text(encoding="utf-8").strip()
            assert pid_a.isdigit()

            # Wait for Process A to exit (it exits because of premature exit sys.exit(1))
            p_a.wait(timeout=12.0)

            # Invariant 1: Did Process A terminate while worker was active?
            # Worker was planned for work_seconds, but Process A terminated in < 1.0s drain window
            worker_finished = finished_file.exists()
            assert not worker_finished, "Worker was abruptly killed before completing work!"

            # Invariant 2 & 3: Does Windows release Process A's kernel lock, allowing Process B to acquire it?
            lock_b = InstanceLock(lock_file=lock_file)
            b_acquired = lock_b.acquire()
            assert b_acquired is True, "Windows OS released kernel lock upon Process A termination!"
            lock_b.release()

            # Proves:
            # 1. Process A terminated while worker was active.
            # 2. Windows released kernel lock.
            # 3. Process B acquired lock before worker finished.
            # 4. Single-instance guarantee was violated by the old policy.
        finally:
            if p_a.poll() is None:
                p_a.kill()


class TestProcessLifetimeSafetyVerification:
    """
    Verifies the Phase 6.1.2 invariant:
    The process owning the instance lock MUST NOT terminate while any application-owned
    worker can still access the protected database or shared resources.
    """

    def test_process_preservation_blocks_second_process_until_worker_finishes(self, tmp_path: Path):
        lock_file = tmp_path / "lifetime_preservation.lock"
        db_file = tmp_path / "lifetime_preservation.sqlite3"
        ready_file = tmp_path / "proc_a_ready.txt"
        running_file = tmp_path / "worker_running.txt"
        finished_file = tmp_path / "worker_finished.txt"

        # Worker planned to run for 1.8 seconds
        work_seconds = 1.8

        # Process A executes Phase 6.1.2 shutdown with process preservation
        p_a = subprocess.Popen([
            sys.executable,
            str(HELPER_SCRIPT),
            "run_worker_with_preservation",
            str(lock_file),
            str(work_seconds),
            str(ready_file),
            str(running_file),
            str(finished_file),
            str(db_file),
        ])

        try:
            # 1. Wait for Process A to start and worker to be active
            t0 = time.time()
            while not ready_file.exists() or not running_file.exists():
                if p_a.poll() is not None:
                    raise RuntimeError(f"Process A died prematurely with code {p_a.returncode}")
                time.sleep(0.02)
                if time.time() - t0 > 5.0:
                    raise TimeoutError("Process A startup timed out")

            # Process A is running and worker is active
            assert p_a.poll() is None, "Process A must remain alive while worker is active"

            # 2. Repeatedly test from independent Process B that lock CANNOT be acquired
            # while worker is active in Process A
            lock_b = InstanceLock(lock_file=lock_file)
            for _ in range(5):
                if finished_file.exists():
                    break
                assert lock_b.acquire() is False, "Process B must be blocked while Process A worker is active!"
                time.sleep(0.1)

            # 3. Wait for Process A to complete its preservation wait and exit
            p_a.wait(timeout=10.0)
            assert p_a.returncode == 0, f"Process A exited with {p_a.returncode}, expected 0"

            # 4. Verify worker finished cleanly before Process A exited
            assert finished_file.exists() is True, "Worker must finish cleanly before Process A terminates"

            # 5. Now that Process A has cleanly terminated and worker has finished,
            # Process B can acquire the lock
            assert lock_b.acquire() is True, "Process B must be able to acquire lock after Process A cleanly exits"
            lock_b.release()

        finally:
            if p_a.poll() is None:
                p_a.kill()


class TestWorkerRegistrationRaceElimination:
    """
    Verifies that no new worker can be registered or started after application shutdown begins.
    """

    def test_reaper_rejects_worker_registration_during_shutdown(self, qapp):
        AbandonedWorkerReaper.clear_for_testing()
        try:
            AbandonedWorkerReaper.begin_shutdown()
            assert AbandonedWorkerReaper.is_shutting_down() is True

            class DummyWorker(QThread):
                pass

            dummy = DummyWorker()
            with pytest.raises(RuntimeError, match="application shutdown in progress"):
                AbandonedWorkerReaper.register_and_start(dummy)
        finally:
            AbandonedWorkerReaper.clear_for_testing()

    def test_batch_manager_rejects_start_batch_during_shutdown(self, tmp_path: Path, qapp):
        AbandonedWorkerReaper.clear_for_testing()
        try:
            db = TrackingDatabase(db_path=tmp_path / "bm_test.sqlite3")
            bm = BatchManager(db=db)
            AbandonedWorkerReaper.begin_shutdown()

            item = LinkItem(
                index=1,
                original_url="https://www.udemy.com/course/test-course/?couponCode=FREE",
                canonical_url="https://www.udemy.com/course/test-course/",
                course_slug="test-course",
                coupon_code="FREE",
                status=LinkStatus.REMAINING,
                source="test",
            )
            with pytest.raises(RuntimeError, match="shutdown in progress"):
                bm.start_batch([item])
        finally:
            AbandonedWorkerReaper.clear_for_testing()

    def test_analytics_coordinator_rejects_refresh_during_shutdown(self, tmp_path: Path, qapp):
        AbandonedWorkerReaper.clear_for_testing()
        try:
            db_path = tmp_path / "coord_test.sqlite3"
            service = AnalyticsService(db_path=db_path)
            coord = AnalyticsCoordinator(service=service)

            AbandonedWorkerReaper.begin_shutdown()
            gen = coord.refresh(AnalyticsContext())
            assert gen == -1, "AnalyticsCoordinator.refresh() must return -1 when shutdown is in progress"
        finally:
            AbandonedWorkerReaper.clear_for_testing()


class TestKernelLockHandleLifetime:
    """
    Verifies that the file descriptor and kernel byte lock remain open throughout
    the entire protected lifetime of the owning process.
    """

    def test_lock_handle_remains_open_until_explicit_release(self, tmp_path: Path):
        lock_file = tmp_path / "handle_test.lock"
        lock = InstanceLock(lock_file=lock_file)

        assert lock._fd is None
        assert lock.acquire() is True
        assert lock._fd is not None
        assert isinstance(lock._fd, int)

        # File descriptor is valid and open
        assert os.fstat(lock._fd) is not None

        # A second lock instance in the same process cannot acquire it
        second_lock = InstanceLock(lock_file=lock_file)
        assert second_lock.acquire() is False

        # Release closes the fd
        lock.release()
        assert lock._fd is None
        assert lock.is_locked()[0] is False

        # Second lock can now acquire
        assert second_lock.acquire() is True
        second_lock.release()
