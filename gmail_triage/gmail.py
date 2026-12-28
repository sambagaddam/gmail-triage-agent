"""Read-only Gmail access. The agent never asks for permission to send or delete."""
import base64
import binascii
import logging
import re
import time
from dataclasses import dataclass
from html.parser import HTMLParser

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .config import Config
from .errors import SetupError

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
MAX_BODY_CHARS = 6000
RATE_LIMIT_SECONDS = 30
RATE_LIMIT_WAITS = 6
log = logging.getLogger("gmail_triage")
LOGIN_HINT = "Run: python -m gmail_triage login --account YOUR_GMAIL_ADDRESS"


@dataclass
class Email:
    id: str
    thread_id: str
    sender: str
    to: str
    subject: str
    received_ms: int
    body: str
    sender_check: str = "unknown"  # Gmail's own DMARC result: pass, fail or unknown


class _TextExtractor(HTMLParser):
    SKIP = {"style", "script", "head", "title"}
    BREAKS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skipping += 1
        elif tag in self.BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data):
        if not self._skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)


def _decode(part: dict) -> str:
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        return ""
    charset = "utf-8"
    for header in part.get("headers", []):
        if header["name"].lower() == "content-type":
            match = re.search(r'charset="?([\w.:-]+)', header["value"], re.I)
            if match:
                charset = match.group(1)
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def extract_body(payload: dict) -> str:
    """Prefer plain text, fall back to HTML, ignore attachments."""
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict):
        if part.get("filename"):
            return
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            plain.append(_decode(part))
        elif mime == "text/html":
            html.append(_decode(part))
        for child in part.get("parts", []):
            walk(child)

    walk(payload)
    text = "\n".join(plain).strip() or html_to_text("\n".join(html))
    text = re.sub(r"[ \t\u00a0\u200b\u200c\u034f]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    if len(text) > MAX_BODY_CHARS:
        text = text[:MAX_BODY_CHARS] + "\n[Rest of this long email was cut off]"
    return text


def sender_check(headers: list[dict]) -> str:
    """Read Gmail's verdict. Only the first header counts: a sender can forge later ones."""
    for header in headers:
        if header["name"].lower() == "authentication-results":
            value = header["value"].strip().lower()
            match = re.search(r"\bdmarc=(pass|fail)\b", value)
            return match.group(1) if match and value.startswith("mx.google.com") else "unknown"
    return "unknown"


def parse_message(message: dict) -> Email:
    payload = message.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    return Email(
        id=message["id"],
        thread_id=message["threadId"],
        sender=headers.get("from", "(unknown sender)"),
        to=headers.get("to", ""),
        subject=headers.get("subject") or "(no subject)",
        received_ms=int(message.get("internalDate", 0)),
        body=extract_body(payload) or message.get("snippet", ""),
        sender_check=sender_check(payload.get("headers", [])),
    )


def thread_outcome(messages: list[dict], message_id: str, received_ms: int) -> str | None:
    """What the user already did about a message in Gmail, or None if it is still open."""
    current = next((m for m in messages if m["id"] == message_id), None)
    if current is None:
        return "removed"
    for message in messages:
        labels = message.get("labelIds", [])
        if "SENT" in labels and int(message.get("internalDate", 0)) > received_ms:
            return "replied"
    labels = current.get("labelIds", [])
    if "TRASH" in labels or "SPAM" in labels or "INBOX" not in labels:
        return "removed"
    return None


def same_account(first: str, second: str) -> bool:
    """Gmail ignores capitals and dots, so you@ and Y.o.u@ are one account."""
    def normal(address: str) -> str:
        name, _, domain = address.strip().lower().partition("@")
        return f"{name.replace('.', '')}@{domain}" if domain == "gmail.com" else f"{name}@{domain}"
    return normal(first) == normal(second)


def _run(request):
    """Gmail limits requests per minute. When that is reached, wait for the next minute and go on."""
    for _ in range(RATE_LIMIT_WAITS):
        try:
            return request.execute(num_retries=2)
        except HttpError as error:
            limited = error.resp.status == 429 or (
                error.resp.status == 403 and b"rateLimitExceeded" in error.content
            )
            if not limited:
                raise
            log.info("Gmail's per-minute limit reached; waiting")
            time.sleep(RATE_LIMIT_SECONDS)
    return request.execute(num_retries=2)


def _users_api(creds: Credentials):
    return build("gmail", "v1", credentials=creds, cache_discovery=False).users()


def login(config: Config) -> str:
    """Interactive browser sign-in. Returns the address that was connected."""
    if not config.credentials_file.exists():
        raise SetupError(
            f"Google client file not found: {config.credentials_file}. Give its location with --credentials (see README, step 2)."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(config.credentials_file), SCOPES)
    creds = flow.run_local_server(port=0, login_hint=config.account)
    address = _users_api(creds).getProfile(userId="me").execute(num_retries=3)["emailAddress"]
    if not same_account(address, config.account):
        raise SetupError(f"You signed in as {address}, not {config.account}. Nothing was saved; try again.")
    config.token_file.write_text(creds.to_json(), encoding="utf-8")
    return address


class GmailClient:
    def __init__(self, config: Config):
        if not config.token_file.exists():
            raise SetupError(f"Gmail is not connected yet. {LOGIN_HINT}")
        try:
            creds = Credentials.from_authorized_user_file(str(config.token_file), SCOPES)
        except ValueError:
            raise SetupError(f"The saved Gmail sign-in is unreadable. {LOGIN_HINT}")
        if not creds.valid:
            try:
                creds.refresh(Request())
            except RefreshError:
                raise SetupError(f"The Gmail sign-in has expired. {LOGIN_HINT}")
            config.token_file.write_text(creds.to_json(), encoding="utf-8")
        self._users = _users_api(creds)

    def address(self) -> str:
        return _run(self._users.getProfile(userId="me"))["emailAddress"]

    def list_ids(self, query: str) -> list[str]:
        """Every matching message id, newest first."""
        ids: list[str] = []
        request = self._users.messages().list(userId="me", q=query, maxResults=500)
        while request is not None:
            response = _run(request)
            ids += [m["id"] for m in response.get("messages", [])]
            request = self._users.messages().list_next(request, response)
        return ids

    def get(self, message_id: str) -> Email | None:
        try:
            message = _run(
                self._users.messages().get(userId="me", id=message_id, format="full")
            )
        except HttpError as error:
            if error.resp.status == 404:  # deleted since it was listed
                return None
            raise
        return parse_message(message)

    def thread_messages(self, thread_id: str) -> list[dict]:
        try:
            thread = _run(
                self._users.threads().get(userId="me", id=thread_id, format="minimal")
            )
        except HttpError as error:
            if error.resp.status == 404:
                return []
            raise
        return thread.get("messages", [])
