import base64
import http.client
import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, time as clock
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from googleapiclient.errors import HttpError

from gmail_triage import gmail as gmail_module
from gmail_triage.agent import Agent
from gmail_triage.config import Config
from gmail_triage.errors import SetupError
from gmail_triage.gmail import MAX_BODY_CHARS, Email, extract_body, parse_message, same_account, sender_check, thread_outcome
from gmail_triage.server import DashboardServer
from gmail_triage.store import Store
from gmail_triage.triage import TriageFailed, Triager, Verdict

NOW = int(time.time() * 1000)


def verdict(**changes):
    values = dict(importance="medium", action="keep", category="Other", note="n", due=None, suspicious=False)
    return Verdict(**(values | changes))


def email(message_id, received=NOW):
    return Email(message_id, "t-" + message_id, "a@example.com", "me@example.com", "s", received, "b")


def b64(text, charset="utf-8"):
    return base64.urlsafe_b64encode(text.encode(charset)).decode().rstrip("=")


class FakeGmail:
    def __init__(self, emails, account="me@example.com"):
        self.emails = {e.id: e for e in emails}
        self.account = account
        self.threads = {}

    def address(self):
        return self.account

    def list_ids(self, query):
        return list(self.emails)

    def get(self, message_id):
        return self.emails[message_id]

    def thread_messages(self, thread_id):
        default = [{"id": thread_id[2:], "labelIds": ["INBOX"], "internalDate": str(NOW)}]
        return self.threads.get(thread_id, default)


class FakeTriager:
    def __init__(self, errors=None):
        self.errors = errors or {}
        self.calls = []

    def judge(self, mail, account):
        self.calls.append(mail.id)
        if mail.id in self.errors:
            raise self.errors[mail.id]
        return verdict()


class TempCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.config = Config(account="me@example.com", data_dir=Path(folder.name), max_per_scan=3)
        self.store = Store(self.config.db_file)

    def agent(self, gmail, triager=None):
        return Agent(self.config, self.store, lambda: gmail, lambda: triager or FakeTriager())


class ParsingTests(unittest.TestCase):
    def test_plain_text_wins_and_attachments_are_ignored(self):
        payload = {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "multipart/alternative", "parts": [
                {"mimeType": "text/plain", "body": {"data": b64("Hello plain")}},
                {"mimeType": "text/html", "body": {"data": b64("<b>Hello html</b>")}}]},
            {"mimeType": "text/plain", "filename": "x.txt", "body": {"data": b64("attached")}}]}
        self.assertEqual(extract_body(payload), "Hello plain")

    def test_html_drops_styles_and_keeps_text(self):
        html = "<head><style>p{}</style></head><p>One &amp; two</p><script>x()</script><p>Three</p>"
        self.assertEqual(extract_body({"mimeType": "text/html", "body": {"data": b64(html)}}), "One & two\nThree")

    def test_declared_charset(self):
        part = {"mimeType": "text/plain", "body": {"data": b64("café", "latin-1")},
                "headers": [{"name": "Content-Type", "value": 'text/plain; charset="iso-8859-1"'}]}
        self.assertEqual(extract_body(part), "café")

    def test_long_body_is_cut_and_says_so(self):
        body = extract_body({"mimeType": "text/plain", "body": {"data": b64("x" * (MAX_BODY_CHARS + 5))}})
        self.assertIn("cut off", body)

    def test_sender_check_trusts_only_gmails_own_header(self):
        def header(value):
            return {"name": "Authentication-Results", "value": value}
        real = header("mx.google.com; dkim=pass; dmarc=fail (p=NONE) header.from=x.com")
        forged = header("mx.google.com; dmarc=pass")
        self.assertEqual(sender_check([real, forged]), "fail")
        self.assertEqual(sender_check([header("evil.example; dmarc=pass")]), "unknown")
        self.assertEqual(sender_check([]), "unknown")

    def test_missing_headers(self):
        parsed = parse_message({"id": "1", "threadId": "2", "snippet": "hi", "payload": {}})
        self.assertEqual((parsed.subject, parsed.body), ("(no subject)", "hi"))

    def test_thread_outcome(self):
        def message(i, labels, at):
            return {"id": i, "labelIds": labels, "internalDate": str(at)}
        inbox = message("a", ["INBOX"], 10)
        self.assertIsNone(thread_outcome([inbox], "a", 10))
        self.assertIsNone(thread_outcome([message("s", ["SENT"], 5), inbox], "a", 10))
        self.assertEqual(thread_outcome([inbox, message("s", ["SENT"], 20)], "a", 10), "replied")
        self.assertEqual(thread_outcome([message("a", [], 10)], "a", 10), "removed")
        self.assertEqual(thread_outcome([message("a", ["TRASH", "INBOX"], 10)], "a", 10), "removed")
        self.assertEqual(thread_outcome([], "a", 10), "removed")


class ScanTests(TempCase):
    def test_each_email_is_judged_once(self):
        triager = FakeTriager()
        agent = self.agent(FakeGmail([email("1"), email("2")]), triager)
        self.assertTrue(agent.scan())
        self.assertTrue(agent.scan())
        self.assertEqual(sorted(triager.calls), ["1", "2"])

    def test_old_email_still_in_query_is_not_judged_again(self):
        triager = FakeTriager()
        agent = self.agent(FakeGmail([email("1", received=NOW - 90 * 86400_000)]), triager)
        agent.scan()
        agent.scan()
        self.assertEqual(triager.calls, ["1"])

    def test_cap_leaves_the_rest_for_next_scan(self):
        agent = self.agent(FakeGmail([email(str(n)) for n in range(5)]))
        agent.scan()
        self.assertEqual((len(self.store.items()), agent.waiting), (3, 2))
        agent.scan()
        self.assertEqual((len(self.store.items()), agent.waiting), (5, 0))

    def test_one_failure_keeps_the_others_and_is_retried(self):
        gmail = FakeGmail([email("1"), email("2")])
        agent = self.agent(gmail, FakeTriager({"1": TriageFailed("x")}))
        self.assertFalse(agent.scan())
        self.assertEqual([i["id"] for i in self.store.items()], ["2"])
        agent = self.agent(gmail)
        self.assertTrue(agent.scan())
        self.assertEqual(len(self.store.items()), 2)

    def test_setup_problem_is_shown_to_the_user(self):
        agent = self.agent(FakeGmail([email("1")]), FakeTriager({"1": SetupError("connect Claude")}))
        self.assertFalse(agent.scan())
        self.assertEqual(agent.error, "connect Claude")

    def test_problem_part_way_keeps_earlier_ratings(self):
        self.config.max_per_scan = 100
        gmail = FakeGmail([email(str(n)) for n in range(40)])
        fetch = gmail.get
        gmail.get = lambda i: fetch(i) if int(i) < 30 else 1 / 0
        self.assertFalse(self.agent(gmail).scan())
        self.assertEqual(len(self.store.items()), 25)

    def test_answered_email_leaves_the_dashboard(self):
        gmail = FakeGmail([email("1")])
        agent = self.agent(gmail)
        agent.scan()
        gmail.threads["t-1"] = [{"id": "1", "labelIds": ["INBOX"], "internalDate": str(NOW)},
                                {"id": "r", "labelIds": ["SENT"], "internalDate": str(NOW + 1)}]
        agent.scan()
        self.assertEqual(self.store.items(), [])

    def test_accounts_are_not_mixed(self):
        self.agent(FakeGmail([])).scan()
        agent = self.agent(FakeGmail([email("1")], account="other@example.com"))
        self.assertFalse(agent.scan())
        self.assertEqual(self.store.items(), [])

    def test_sign_in_must_match_the_command_line(self):
        self.config.account = "someone@example.com"
        triager = FakeTriager()
        agent = self.agent(FakeGmail([email("1")]), triager)
        self.assertFalse(agent.scan())
        self.assertIn("someone@example.com", agent.error)
        self.assertEqual(triager.calls, [])

    def test_gmail_dots_and_capitals_do_not_matter(self):
        self.assertTrue(same_account("Y.ou@gmail.com", "you@gmail.com"))
        self.assertFalse(same_account("y.ou@example.com", "you@example.com"))

    def test_body_is_never_stored(self):
        mail = email("1")
        mail.body = "SECRET-BODY-TEXT"
        self.agent(FakeGmail([mail])).scan()
        self.assertNotIn(b"SECRET-BODY-TEXT", self.config.db_file.read_bytes())


class RateLimitTests(unittest.TestCase):
    def request(self, status, reason, failures):
        error = HttpError(SimpleNamespace(status=status, reason="x"), reason)
        return SimpleNamespace(execute=mock.Mock(side_effect=[error] * failures + ["ok"]))

    def test_waits_and_continues(self):
        with mock.patch.object(gmail_module.time, "sleep") as sleep:
            result = gmail_module._run(self.request(403, b'{"reason": "rateLimitExceeded"}', 2))
        self.assertEqual((result, sleep.call_count), ("ok", 2))

    def test_other_errors_are_not_retried(self):
        with mock.patch.object(gmail_module.time, "sleep") as sleep, self.assertRaises(HttpError):
            gmail_module._run(self.request(403, b'{"reason": "insufficientPermissions"}', 1))
        sleep.assert_not_called()


class ScheduleTests(TempCase):
    def setUp(self):
        super().setUp()
        self.config.daily_at = clock(8, 0)
        self.schedule = self.agent(FakeGmail([]))

    def checked(self, *when):
        self.store.set_meta("last_scan", str(datetime(*when).timestamp()))

    def test_runs_once_after_eight(self):
        self.checked(2026, 12, 28, 17, 0)
        self.assertFalse(self.schedule.is_due(datetime(2026, 12, 28, 23, 0)))
        self.assertFalse(self.schedule.is_due(datetime(2026, 12, 29, 7, 59)))
        self.assertTrue(self.schedule.is_due(datetime(2026, 12, 29, 8, 0)))
        self.checked(2026, 12, 29, 8, 1)
        self.assertFalse(self.schedule.is_due(datetime(2026, 12, 29, 8, 2)))

    def test_missed_morning_is_caught_up(self):
        self.checked(2026, 12, 28, 8, 1)
        self.assertTrue(self.schedule.is_due(datetime(2026, 12, 29, 13, 0)))
        self.assertTrue(self.schedule.is_due(datetime(2026, 12, 31, 6, 0)))

    def test_first_run_is_due_at_once(self):
        self.assertTrue(self.schedule.is_due(datetime(2026, 12, 28, 6, 0)))

    def test_failed_check_stays_due(self):
        self.config.account = "someone@example.com"
        self.assertFalse(self.schedule.scan())
        self.assertTrue(self.schedule.is_due(datetime.now()))


class TriagerTests(unittest.TestCase):
    def client(self, stop_reason="end_turn", parsed=None):
        sent = {}

        def parse(**kwargs):
            sent.update(kwargs)
            return SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed)
        return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse))), sent

    def test_bad_date_is_dropped(self):
        client, sent = self.client(parsed=verdict(due="next Friday"))
        self.assertIsNone(Triager("claude-opus-5-6", client).judge(email("1"), "me").due)
        self.assertEqual(sent["fallbacks"], "default")

    def test_haiku_sends_no_fallback(self):
        client, sent = self.client(parsed=verdict())
        Triager("claude-haiku-5-5", client).judge(email("1"), "me")
        self.assertNotIn("fallbacks", sent)

    def test_refusal_is_a_failure(self):
        client, _ = self.client(stop_reason="refusal")
        with self.assertRaises(TriageFailed):
            Triager("claude-opus-5-6", client).judge(email("1"), "me")


class ServerTests(TempCase):
    def setUp(self):
        super().setUp()
        self.store.add(email("1"), verdict())
        self.server = DashboardServer(self.agent(FakeGmail([])), 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, **headers):
        port = self.server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request(method, path, headers={k.replace("_", "-"): v for k, v in headers.items()})
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body

    def test_state_and_done(self):
        status, body = self.call("GET", "/api/state")
        self.assertEqual((status, len(json.loads(body)["items"])), (200, 1))
        self.assertEqual(self.call("POST", "/api/items/1/done", X_Triage="1")[0], 200)
        self.assertEqual(self.store.items(), [])

    def test_other_sites_are_refused(self):
        self.assertEqual(self.call("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/items/1/done")[0], 403)
        self.assertEqual(self.call("GET", "/../config.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
