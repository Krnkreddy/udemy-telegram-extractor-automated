"""Discovery, the queue and results, including competing and crashing processes."""

from pathlib import Path

import pytest

from udemy_app.domain.status import JobStatus
from udemy_app.errors import ClaimLost, DatabaseError, InvalidTransition, InvalidUrl, InvalidValue, NotFound
from udemy_app.services.discovery import FoundLink, Method, Source, SourceMessage, record_message
from udemy_app.services.queue import Proof, VerifiedLink
from udemy_app.services.runs import RunKind, RunOutcome, finish_run, start_run
from udemy_app.services.settings import DEFAULTS, get_setting, set_setting
from udemy_app.storage.database import Database

WORKER = Path(__file__).with_name("app_worker.py")
COURSE = "https://www.udemy.com/course/learn/?couponCode="


def count(database, table):
    return database.query(f"SELECT count(*) FROM {table}")[0][0]


def job(database, job_id=1):
    return database.query("SELECT * FROM jobs WHERE id = ?", (job_id,))[0]


@pytest.fixture
def claim(queue, add_links):
    add_links()
    queue.queue_discovered()
    return queue.claim_next("worker")


def complete_redirect(queue, claim, url=COURSE + "A"):
    queue.mark_opened(claim, final_url=url)
    queue.complete(claim, [VerifiedLink(url, Proof.REDIRECT)])


# Discovery

def test_recording_the_same_message_again_changes_nothing(database, add_links):
    first, second = add_links(3), add_links(3)
    assert (first.new_links, first.new_discoveries) == (3, 3)
    assert (second.new_links, second.new_discoveries) == (0, 0)
    assert [count(database, t) for t in ("channels", "messages", "links", "discoveries", "jobs")] == [1, 1, 3, 3, 3]


def test_every_place_of_a_link_is_kept_with_one_job(database, clock):
    address = "https://Example.com/Deal?utm_source=tg"
    places = [
        (SourceMessage(-1, 10), FoundLink(address, Method.ENROLL_NOW, Source.TEXT, 0)),
        (SourceMessage(-1, 10), FoundLink(address, Method.ENROLL_NOW, Source.TEXT, 50)),
        (SourceMessage(-1, 10), FoundLink(address, Method.ENROLL_NOW, Source.BUTTON, 0)),
        (SourceMessage(-1, 11), FoundLink("https://example.com/Deal", Method.ENROLL_NOW, Source.HIDDEN_LINK, 0)),
        (SourceMessage(-2, 10), FoundLink("https://example.com/Deal#x", Method.ENROLL_NOW, Source.TEXT, 0)),
    ]
    for message, link in places:
        record_message(database, message, [link], clock=clock)
    assert (count(database, "links"), count(database, "jobs")) == (1, 1)
    rows = database.query(
        "SELECT telegram_id, telegram_message_id, source, position, original_url FROM discoveries"
        " JOIN messages ON messages.id = message_id JOIN channels ON channels.id = channel_id ORDER BY discoveries.id"
    )
    assert [tuple(row) for row in rows] == [
        (m.channel_id, m.message_id, link.source, link.position, link.url) for m, link in places
    ]


def test_different_coupons_and_methods_are_different_links(database, clock):
    found = [
        FoundLink(f"https://example.com/c?couponCode={code}", method, Source.TEXT, 0)
        for code in ("A", "B") for method in Method
    ]
    assert record_message(database, SourceMessage(-1, 1), found, clock=clock).new_links == 4


def test_unsafe_link_is_reported_and_others_are_saved(database, clock):
    found = [
        FoundLink("https://user:secretpw@example.com/", Method.ENROLL_NOW, Source.TEXT, 0),
        FoundLink("https://example.com/good", Method.ENROLL_NOW, Source.TEXT, 1),
    ]
    recorded = record_message(database, SourceMessage(-1, 1), found, clock=clock)
    assert recorded.new_links == 1
    assert [index for index, _reason in recorded.rejected] == [0]
    assert "secretpw" not in recorded.rejected[0][1]


def test_error_during_discovery_saves_nothing(database, clock):
    found = [
        FoundLink("https://example.com/a", Method.ENROLL_NOW, Source.TEXT, 0),
        FoundLink("https://example.com/secretvalue", Method.ENROLL_NOW, Source.TEXT, -1),  # refused by the database
    ]
    with pytest.raises(DatabaseError) as caught:
        record_message(database, SourceMessage(-1, 1), found, clock=clock)
    assert "secretvalue" not in str(caught.value)
    assert [count(database, t) for t in ("channels", "messages", "links", "discoveries", "jobs")] == [0] * 5


def crash_at_every_statement(run_python, mode, path, prepare, check):
    """Repeat an operation in new processes that die before statement 1, 2, 3, ... until one finishes."""
    for number in range(1, 60):
        prepare()
        code, _output, errors = run_python(WORKER, mode, path, number)
        assert code in (0, 9), errors
        check(finished=code == 0)
        if code == 0:
            return number - 1
    raise AssertionError("the operation never finished")


def test_crash_at_any_moment_never_leaves_a_partial_discovery(tmp_path, run_python):
    path = tmp_path / "crash.sqlite3"
    names = ("channels", "messages", "links", "discoveries", "jobs")

    def prepare():
        Database.initialize(path).close()

    def check(finished):
        with Database.open(path) as database:
            assert [count(database, t) for t in names] == ([1, 1, 2, 2, 2] if finished else [0] * 5)
            assert database.problems() == []

    assert crash_at_every_statement(run_python, "record", path, prepare, check) >= 10


# Claims

def test_queue_order_and_empty_queue(queue, add_links):
    assert queue.claim_next("w") is None
    add_links(3)
    assert queue.claim_next("w") is None  # discovered links wait until they are queued
    assert queue.queue_discovered() == 3
    assert [queue.claim_next("w").job_id for _ in range(3)] == [1, 2, 3]
    assert queue.claim_next("w") is None


def test_claim_records_owner_expiry_and_attempt(database, queue, claim):
    row = job(database)
    assert (row["status"], row["claim_owner"], row["claim_token"]) == ("processing", "worker", claim.token)
    assert row["claim_expires_at"] == claim.expires_at == "2026-01-01T00:05:00.000000Z"
    attempt = database.query("SELECT * FROM attempts")[0]
    assert (attempt["number"], attempt["worker"], attempt["outcome"]) == (1, "worker", None)
    assert claim.token not in repr(claim)


def test_competing_processes_never_get_the_same_job(database, path, queue, add_links, run_together):
    jobs, workers = 200, 6
    add_links(jobs)
    queue.queue_discovered()
    claimed = [[int(line) for line in output.split()] for output in run_together(workers, WORKER, "claim-all", path)]
    assert sorted(number for part in claimed for number in part) == list(range(1, jobs + 1))
    assert sum(bool(part) for part in claimed) > 1, "the workers did not compete"
    assert count(database, "attempts") == jobs


def test_only_the_owner_can_change_a_job(database, queue, claim):
    from dataclasses import replace
    stranger = replace(claim, token="0" * 32)
    for action in (
        lambda c: queue.extend_claim(c), lambda c: queue.release(c), lambda c: queue.fail(c, "x"),
        lambda c: queue.needs_attention(c, "x"), lambda c: queue.mark_opened(c, final_url="https://example.com/"),
        lambda c: queue.complete(c, [VerifiedLink(COURSE + "A", Proof.REDIRECT)]),
    ):
        with pytest.raises(ClaimLost):
            action(stranger)
    assert job(database)["status"] == "processing"


def test_expired_claim_is_recovered_and_the_old_worker_is_locked_out(database, queue, claim, clock):
    clock.advance(299)
    assert queue.recover_expired() == 0
    clock.advance(1)
    with pytest.raises(ClaimLost):  # expired, although nobody took the job yet
        queue.complete(claim, [VerifiedLink(COURSE + "A", Proof.REDIRECT)])
    assert queue.recover_expired() == 1
    assert queue.recover_expired() == 0
    row = job(database)
    assert (row["status"], row["failure_count"], row["reason"]) == ("retry_pending", 1, "claim_expired")
    clock.advance(60)
    second = queue.claim_next("other")
    assert (second.job_id, second.attempt_number) == (claim.job_id, 2)
    with pytest.raises(ClaimLost):
        queue.complete(claim, [VerifiedLink(COURSE + "A", Proof.REDIRECT)])
    assert [r[0] for r in database.query("SELECT outcome FROM attempts ORDER BY number")] == ["expired", None]


def test_claim_next_recovers_by_itself_and_stops_at_the_limit(database, queue, claim, clock):
    for _ in range(2):
        clock.advance(300)
        assert queue.claim_next("w") is None  # recovered now, ready after the delay
        clock.advance(3600)
        assert queue.claim_next("w") is not None
    clock.advance(300)
    assert queue.claim_next("w") is None
    assert (job(database)["status"], job(database)["failure_count"]) == ("failed", 3)


def test_opened_job_is_recovered_too(database, queue, claim, clock):
    queue.mark_opened(claim, final_url="https://example.com/x")
    clock.advance(300)
    assert queue.recover_expired() == 1
    assert job(database)["status"] == "retry_pending"


def test_extending_keeps_the_claim(queue, claim, clock):
    clock.advance(200)
    assert queue.extend_claim(claim) == "2026-01-01T00:08:20.000000Z"
    clock.advance(200)
    assert queue.recover_expired() == 0
    queue.release(claim)


def test_job_of_a_killed_process_is_recovered(tmp_path, run_python):
    from datetime import timedelta

    from udemy_app.clock import utc_now
    from udemy_app.services.queue import JobQueue
    with Database.initialize(tmp_path / "killed.sqlite3") as database:
        link = FoundLink("https://example.com/", Method.ENROLL_NOW, Source.TEXT, 0)
        record_message(database, SourceMessage(-1, 1), [link])
        JobQueue(database).queue_discovered()
        assert run_python(WORKER, "claim-and-die", database.path)[0] == 9
        assert job(database)["status"] == "processing"
        assert JobQueue(database).recover_expired() == 0
        later = JobQueue(database, clock=lambda: utc_now() + timedelta(seconds=301))
        assert later.recover_expired() == 1
        assert job(database)["status"] == "retry_pending"


# Failures and user actions

def test_retry_delays_and_limit(database, queue, claim, clock):
    assert queue.fail(claim, "page_timeout") == JobStatus.RETRY_PENDING
    assert job(database)["next_attempt_at"] == "2026-01-01T00:01:00.000000Z"
    clock.advance(59)
    assert queue.claim_next("w") is None
    clock.advance(1)
    assert queue.fail(queue.claim_next("w"), "page_timeout") == JobStatus.RETRY_PENDING
    assert job(database)["next_attempt_at"] == "2026-01-01T00:11:00.000000Z"
    clock.advance(600)
    assert queue.fail(queue.claim_next("w"), "page_timeout") == JobStatus.FAILED
    clock.advance(10**6)
    assert queue.claim_next("w") is None
    queue.retry(1)
    assert (job(database)["status"], job(database)["failure_count"]) == ("queued", 0)
    assert queue.claim_next("w").attempt_number == 4


def test_permanent_failure(database, queue, claim):
    assert queue.fail(claim, "not_a_course", permanent=True) == JobStatus.FAILED
    assert job(database)["reason"] == "not_a_course"


def test_waiting_for_the_user_and_releasing_are_not_failures(database, queue, claim, clock):
    queue.needs_attention(claim, "sign_in")
    clock.advance(10**6)
    assert queue.claim_next("w") is None
    queue.retry(1)
    queue.release(queue.claim_next("w"))
    assert (job(database)["status"], job(database)["failure_count"]) == ("retry_pending", 0)
    assert queue.claim_next("w") is not None


def test_skipping(database, queue, add_links):
    add_links(2)
    queue.queue_discovered()
    queue.skip(1)
    claim = queue.claim_next("w")
    assert claim.job_id == 2
    with pytest.raises(InvalidTransition):
        queue.skip(2)
    queue.retry(1)
    assert job(database)["status"] == "queued"
    with pytest.raises(NotFound):
        queue.skip(99)


@pytest.mark.parametrize("reason", ["", "Error at https://example.com/?token=secret", "a" * 51, "with space", "x\n"])
def test_free_error_texts_cannot_be_stored(database, queue, claim, reason):
    for action in (queue.fail, queue.needs_attention):
        with pytest.raises(InvalidValue) as caught:
            action(claim, reason)
        assert "secret" not in str(caught.value)
    assert job(database)["status"] == "processing"


# Results

def test_claiming_and_opening_do_not_complete(queue, claim):
    assert queue.counts()[JobStatus.PROCESSING] == 1
    queue.mark_opened(claim, final_url="https://example.com/landing", http_status=200)
    counts = queue.counts()
    assert counts[JobStatus.OPENED] == 1 and counts[JobStatus.COMPLETED] == 0
    assert set(counts) == set(JobStatus)


def test_completion_saves_all_results(database, queue, claim):
    queue.mark_opened(claim, final_url="https://example.com/list")
    urls = [COURSE + "A", COURSE + "B", "https://www.udemy.com/course/other/", COURSE + "A#again"]
    queue.complete(claim, [VerifiedLink(url, Proof.PAGE_LINK) for url in urls])
    assert (count(database, "courses"), count(database, "course_links"), count(database, "job_results")) == (2, 3, 3)
    row = job(database)
    assert (row["status"], row["claim_token"]) == ("completed", None)
    attempt = database.query("SELECT outcome, final_url FROM attempts")[0]
    assert tuple(attempt) == ("completed", "https://example.com/list")
    for action in (queue.retry, queue.skip):
        with pytest.raises(InvalidTransition):
            action(1)
    with pytest.raises(ClaimLost):
        queue.complete(claim, [VerifiedLink(COURSE + "C", Proof.REDIRECT)])


def test_two_jobs_can_lead_to_the_same_course_link(database, queue, add_links):
    add_links(2)
    queue.queue_discovered()
    for _ in range(2):
        complete_redirect(queue, queue.claim_next("w"))
    assert (count(database, "course_links"), count(database, "job_results")) == (1, 2)


@pytest.mark.parametrize("proof", Proof)
def test_job_that_was_not_opened_cannot_be_completed(database, queue, claim, proof):
    with pytest.raises(InvalidTransition):
        queue.complete(claim, [VerifiedLink(COURSE + "A", proof)])
    assert job(database)["status"] == "processing"
    assert (count(database, "course_links"), count(database, "job_results")) == (0, 0)


@pytest.mark.parametrize(("final_url", "result"), [
    (COURSE + "A", COURSE + "A"),
    (COURSE + "A&utm_source=x#top", "HTTPS://WWW.UDEMY.COM/course/learn/?couponCode=A"),  # the same after normalizing
])
def test_redirect_to_the_saved_final_address_completes(database, queue, claim, final_url, result):
    queue.mark_opened(claim, final_url=final_url)
    queue.complete(claim, [VerifiedLink(result, Proof.REDIRECT)])
    row = database.query(
        "SELECT status, final_url, url, proof FROM jobs JOIN job_results ON job_results.job_id = jobs.id"
        " JOIN attempts ON attempts.id = attempt_id JOIN course_links ON course_links.id = course_link_id"
    )[0]
    assert tuple(row) == ("completed", COURSE + "A", COURSE + "A", "redirect")


@pytest.mark.parametrize("final_url", [
    "https://example.com/not-udemy", "https://www.udemy.com/", COURSE + "B", COURSE + "a",
    "https://www.udemy.com/course/other/?couponCode=A", "https://www.udemy.com/course/learn/",
])
def test_redirect_that_contradicts_the_saved_final_address_is_refused(database, queue, claim, final_url):
    queue.mark_opened(claim, final_url=final_url)
    for results in (
        [VerifiedLink(COURSE + "A", Proof.REDIRECT)],
        [VerifiedLink(COURSE + "A", Proof.PAGE_LINK), VerifiedLink(COURSE + "A", Proof.REDIRECT)],
    ):
        with pytest.raises(InvalidValue) as caught:
            queue.complete(claim, results)
        assert "://" not in str(caught.value)
    assert job(database)["status"] == "opened"
    assert (count(database, "course_links"), count(database, "job_results")) == (0, 0)


def test_only_the_final_address_of_the_current_attempt_counts(database, queue, claim, clock):
    queue.mark_opened(claim, final_url=COURSE + "A")
    queue.fail(claim, "page_timeout")
    clock.advance(60)
    second = queue.claim_next("w")
    queue.mark_opened(second, final_url="https://example.com/")
    with pytest.raises(InvalidValue):
        queue.complete(second, [VerifiedLink(COURSE + "A", Proof.REDIRECT)])


def test_completion_without_a_valid_course_address_is_refused(database, queue, claim):
    queue.mark_opened(claim, final_url="https://example.com/list")
    with pytest.raises(InvalidValue):
        queue.complete(claim, [])
    with pytest.raises(InvalidUrl):
        queue.complete(claim, [
            VerifiedLink(COURSE + "A", Proof.PAGE_LINK), VerifiedLink("https://udemy.example/course/x/", Proof.PAGE_LINK),
        ])
    assert job(database)["status"] == "opened"
    assert count(database, "course_links") == 0


def test_database_itself_protects_the_result(database, queue, add_links):
    add_links(2)
    queue.queue_discovered()
    first, second = queue.claim_next("w"), queue.claim_next("w")
    complete_redirect(queue, first)
    before = [tuple(row) for row in database.query("SELECT * FROM job_results")]
    other = (second.job_id, second.attempt_id)
    for statement, values in (
        ("DELETE FROM job_results", ()),
        ("UPDATE job_results SET job_id = ?, attempt_id = ?", other),
        ("UPDATE OR IGNORE job_results SET job_id = ?, attempt_id = ?", other),
        ("UPDATE OR REPLACE job_results SET job_id = ?, attempt_id = ?", other),
    ):
        with pytest.raises(DatabaseError, match="CONSTRAINT"):
            with database.transaction() as connection:
                connection.execute(statement, values)
        assert [tuple(row) for row in database.query("SELECT * FROM job_results")] == before
    assert database.problems() == []


def test_result_of_an_unfinished_job_is_not_locked(database, queue, claim):
    """The rule is about completed jobs only. It does not block other changes."""
    complete_redirect(queue, claim)
    with database.transaction() as connection:
        connection.execute("UPDATE job_results SET job_id = job_id, verified_at = verified_at")
        connection.execute("UPDATE jobs SET status = 'queued'")
        connection.execute("DELETE FROM job_results")
    assert count(database, "job_results") == 0


def test_crash_at_any_moment_never_completes_without_the_result(tmp_path, run_python):
    path = tmp_path / "crash.sqlite3"

    def prepare():
        path.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        with Database.initialize(path) as database:
            link = FoundLink("https://example.com/", Method.ENROLL_NOW, Source.TEXT, 0)
            record_message(database, SourceMessage(-1, 1), [link])
            with database.transaction() as connection:
                connection.execute("UPDATE jobs SET status = 'queued'")

    def check(finished):
        with Database.open(path) as database:
            state = (job(database)["status"], count(database, "courses"), count(database, "job_results"))
            assert state == (("completed", 2, 2) if finished else ("opened", 0, 0))
            assert database.problems() == []

    assert crash_at_every_statement(run_python, "complete", path, prepare, check) >= 10


# Settings and runs

def test_settings(database, queue, add_links, clock):
    assert get_setting(database, "max_attempts") == 3
    set_setting(database, "max_attempts", 1)
    set_setting(database, "claim_seconds", 10)
    set_setting(database, "retry_delays_seconds", [5])
    add_links()
    queue.queue_discovered()
    claim = queue.claim_next("w")
    assert claim.expires_at == "2026-01-01T00:00:10.000000Z"
    assert queue.fail(claim, "x") == JobStatus.FAILED


@pytest.mark.parametrize(("key", "value"), [
    ("bot_token", "secret"), ("api_hash", 5), ("max_attempts", 0), ("max_attempts", "secret"), ("max_attempts", True),
    ("claim_seconds", 10**9), ("retry_delays_seconds", []), ("retry_delays_seconds", 5),
])
def test_other_settings_are_refused(database, key, value):
    with pytest.raises(InvalidValue) as caught:
        set_setting(database, key, value)
    assert "secret" not in str(caught.value) and "bot_token" not in str(caught.value)
    assert count(database, "settings") == 0
    assert not any(word in name for name in DEFAULTS for word in ("token", "hash", "session", "password"))


def test_runs(database, clock):
    run = start_run(database, RunKind.COLLECT, clock=clock)
    link = FoundLink("https://example.com/", Method.ENROLL_NOW, Source.TEXT, 0)
    record_message(database, SourceMessage(-1, 1), [link], run_id=run, clock=clock)
    finish_run(database, run, RunOutcome.COMPLETED, clock=clock)
    with pytest.raises(NotFound):
        finish_run(database, run, RunOutcome.FAILED, clock=clock)
    assert database.query("SELECT run_id FROM discoveries")[0][0] == run
