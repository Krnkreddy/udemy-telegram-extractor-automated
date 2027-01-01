"""Started by the tests as a separate process. Not a test file."""

import os
import sys
import time
from pathlib import Path

from fake_telegram import NOW, example_telegram
from udemy_app.clock import utc_now
from udemy_app.domain.telegram import Message, Page
from udemy_app.locking import only_one
from udemy_app.services import collector
from udemy_app.services.collection import save_page
from udemy_app.services.discovery import FoundLink, Method, Source, SourceMessage, record_message
from udemy_app.services.queue import JobQueue, Proof, VerifiedLink
from udemy_app.storage.database import Database
from udemy_app.storage.migrations import MIGRATIONS

LINKS = [
    FoundLink("https://example.com/one", Method.ENROLL_NOW, Source.TEXT, 0),
    FoundLink("https://example.com/two", Method.COURSEFOLDER, Source.BUTTON, 0),
]
PAGE = Page(
    (Message(11, "https://coursefolder.net/one"), Message(12, "https://user@coursefolder.net/x"), Message(13, "Hi")),
    empty_ids=(14,), after=10,
)
RESULTS = [
    VerifiedLink("https://www.udemy.com/course/one/?couponCode=A", Proof.PAGE_LINK),
    VerifiedLink("https://www.udemy.com/course/two/?couponCode=B", Proof.PAGE_LINK),
]


def exit_at(database: Database, number: int) -> None:
    """End the process without any cleanup just before SQL statement ``number`` runs."""
    seen = 0

    def count(_statement: str) -> None:
        nonlocal seen
        seen += 1
        if seen == number:
            os._exit(9)

    database.connection.set_trace_callback(count)


def wait_for_start() -> None:
    """All workers report that they are ready, then the test starts them together."""
    print("ready", flush=True)
    sys.stdin.readline()


def main(mode: str, path: Path, argument: str) -> None:
    if mode == "init":
        wait_for_start()
        Database.initialize(path).close()
        return
    if mode == "hold-lock":
        with only_one(path):
            print("locked", os.getpid(), flush=True)
            sys.stdin.readline()
        return
    if mode == "migrate":
        with Database._connect(path, "rw", 30) as database:
            exit_at(database, int(argument))
            for migration in MIGRATIONS:
                database._apply(migration, utc_now, MIGRATIONS)
        return
    with Database.open(path, busy_seconds=30) as database:
        queue = JobQueue(database)
        if mode == "claim-all":  # print every job this worker got, until nothing is left
            wait_for_start()
            while claim := queue.claim_next(f"worker-{os.getpid()}"):
                print(claim.job_id)
                time.sleep(0.005)  # stands for the work, and lets the others in
        elif mode == "claim-and-die":
            queue.claim_next("crashing")
            os._exit(9)
        elif mode == "record":
            exit_at(database, int(argument))
            record_message(database, SourceMessage(-100, 1), LINKS)
        elif mode == "collect":
            collector.PAGE_SIZE = 3
            exit_at(database, int(argument))
            collector.collect(database, example_telegram(), clock=lambda: NOW, sleep=lambda _seconds: None)
        elif mode == "page":
            exit_at(database, int(argument))
            save_page(database, -100, PAGE, run_id=1)
        elif mode == "complete":
            claim = queue.claim_next("worker")
            queue.mark_opened(claim, final_url="https://example.com/list")
            exit_at(database, int(argument))
            queue.complete(claim, RESULTS)
        elif mode == "write":  # keep writing until the test stops this process
            number = 0
            while True:
                number += 1
                link = FoundLink(f"https://example.com/w{number}", Method.ENROLL_NOW, Source.TEXT, 0)
                record_message(database, SourceMessage(-200, number), [link])
                if number == 5:
                    print("writing", flush=True)


main(sys.argv[1], Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "")
