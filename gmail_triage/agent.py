"""The scan itself, and the loop that repeats it."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .config import Config
from .errors import SetupError
from .gmail import LOGIN_HINT, GmailClient, same_account, thread_outcome
from .store import Store
from .triage import TriageFailed, Triager

log = logging.getLogger("gmail_triage")


class Agent:
    def __init__(self, config: Config, store: Store, gmail_factory=None, triager_factory=None):
        self.config = config
        self.store = store
        self._gmail_factory = gmail_factory or (lambda: GmailClient(config))
        self._triager_factory = triager_factory or (lambda: Triager(config.model))
        self._scan_lock = threading.Lock()
        self._wake = threading.Event()
        self.next_scan: float | None = None
        self.error: str | None = None
        self.waiting = 0  # new emails the last scan could not finish

    @property
    def scanning(self) -> bool:
        return self._scan_lock.locked()

    def request_scan(self) -> None:
        self._wake.set()

    def run_forever(self) -> None:
        # Checks the clock in short steps so a scan missed during sleep runs soon after waking.
        while True:
            self.scan()
            self.next_scan = time.time() + self.config.interval_minutes * 60
            while time.time() < self.next_scan and not self._wake.wait(timeout=10):
                pass
            self._wake.clear()

    def scan(self) -> bool:
        """Run one scan. Problems are recorded for the dashboard, not raised."""
        with self._scan_lock:
            try:
                self._scan()
            except SetupError as error:
                self.error = str(error)
                log.error("%s", error)
                return False
            except Exception as error:
                self.error = f"The last scan failed ({type(error).__name__}). Details are in agent.log."
                log.exception("Scan failed")
                return False
            return self.error is None

    def _scan(self) -> None:
        gmail = self._gmail_factory()
        account = gmail.address()
        if not same_account(account, self.config.account):
            raise SetupError(
                f"The saved sign-in is for {account}, but the agent was started for "
                f"{self.config.account}. {LOGIN_HINT}"
            )
        previous = self.store.get_meta("account")
        if previous and previous != account:
            raise SetupError(
                f"This dashboard holds mail for {previous}, but {account} is now connected. "
                "Sign in with the first account, or set TRIAGE_DATA_DIR to a new folder."
            )
        self.store.set_meta("account", account)

        listed = gmail.list_ids(self.config.gmail_query)
        self.store.forget_older_than(self.config.keep_days, except_ids=set(listed))
        self._close_handled(gmail)

        known = self.store.known_ids()
        new_ids = [i for i in listed if i not in known]
        batch = new_ids[: self.config.max_per_scan]
        emails = [e for e in map(gmail.get, batch) if e is not None]
        failures = self._judge_all(emails, account) if emails else 0

        self.waiting = len(new_ids) - len(batch) + failures
        self.error = (
            f"{failures} new email(s) could not be judged and will be retried on the next scan."
            if failures else None
        )
        self.store.set_meta("last_scan", str(time.time()))
        log.info("Scan done: %d new, %d failed, %d waiting", len(emails), failures, self.waiting)

    def _close_handled(self, gmail) -> None:
        """Drop items the user already answered, archived or deleted in Gmail."""
        threads: dict[str, list[dict]] = {}
        for item in self.store.items("open"):
            thread_id = item["thread_id"]
            if thread_id not in threads:
                threads[thread_id] = gmail.thread_messages(thread_id)
            if thread_outcome(threads[thread_id], item["id"], item["received_ms"]):
                self.store.set_status(item["id"], "done")

    def _judge_all(self, emails, account: str) -> int:
        triager = self._triager_factory()
        failures = 0

        def judge(email):
            # Saved as soon as it is judged, so a crash never pays for the same email twice.
            self.store.add(email, triager.judge(email, account))

        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [(email, pool.submit(judge, email)) for email in emails]
            try:
                for email, job in jobs:
                    try:
                        job.result()
                    except TriageFailed as error:
                        failures += 1
                        log.warning("Could not judge message %s: %s", email.id, error)
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
        return failures
