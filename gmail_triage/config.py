"""Settings, read from environment variables. Every one has a default."""
import os
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path


def _default_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "gmail-triage-agent"


def _int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a whole number, not {raw!r}.")
    if value < minimum:
        raise SystemExit(f"{name} must be at least {minimum}.")
    return value


def _time_of_day(name: str, default: str) -> time:
    raw = os.environ.get(name, "").strip() or default
    try:
        return time.fromisoformat(raw).replace(second=0, microsecond=0, tzinfo=None)
    except ValueError:
        raise SystemExit(f"{name} must be a 24-hour time such as 08:00, not {raw!r}.")


@dataclass
class Config:
    # Given on the command line, never stored in the code or the repo.
    account: str = ""
    credentials: Path | None = None
    # Credentials, token, database and log. Outside the repo on purpose.
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("TRIAGE_DATA_DIR") or _default_data_dir())
    )
    daily_at: time = field(default_factory=lambda: _time_of_day("TRIAGE_DAILY_AT", "08:00"))
    port: int = field(default_factory=lambda: _int("TRIAGE_PORT", 8765))
    model: str = field(default_factory=lambda: os.environ.get("TRIAGE_MODEL") or "claude-opus-5-6")
    gmail_query: str = field(
        default_factory=lambda: os.environ.get("TRIAGE_GMAIL_QUERY") or "in:inbox newer_than:3d"
    )
    # Caps the API spend of one scan. Anything over it waits for the next scan.
    max_per_scan: int = field(default_factory=lambda: _int("TRIAGE_MAX_PER_SCAN", 250))
    keep_days: int = field(default_factory=lambda: _int("TRIAGE_KEEP_DAYS", 14))

    @property
    def credentials_file(self) -> Path:
        return self.credentials or self.data_dir / "credentials.json"

    @property
    def token_file(self) -> Path:
        return self.data_dir / "token.json"

    @property
    def db_file(self) -> Path:
        return self.data_dir / "triage.db"

    @property
    def log_file(self) -> Path:
        return self.data_dir / "agent.log"
