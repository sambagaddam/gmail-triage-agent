"""Made-up emails, so the dashboard can be tried without Gmail or Claude."""
import time
from datetime import date, timedelta

from .gmail import Email
from .store import Store
from .triage import Verdict


def fill(store: Store) -> None:
    def day(offset: int) -> str:
        return (date.today() + timedelta(days=offset)).isoformat()

    samples = [
        (1, "Priya Nair <priya@example.com>", "Can you confirm the Thursday walkthrough?",
         "high", "reply", "Work", "Priya needs a yes or no on Thursday 2 PM before she books the room.", day(1), False),
        (3, "City Power <billing@example.com>", "Your bill is due soon",
         "high", "review", "Finance", "Electricity bill of $84.20 needs paying to avoid a late fee.", day(3), False),
        (5, "Account Team <security@example.net>", "URGENT: verify your password now",
         "high", "delete", "Security", "Likely phishing: the sender's domain doesn't match and it pressures you for a password.", None, True),
        (8, "Daniel Ortiz <daniel@example.com>", "Photos from the weekend",
         "medium", "reply", "Personal", "Daniel shared photos and asks which ones you want printed.", None, False),
        (20, "Example Air <bookings@example.com>", "Booking confirmed: XK4P2M",
         "medium", "keep", "Travel", "Flight confirmation you will need at check-in; nothing to do now.", None, False),
        (22, "Weekly Digest <news@example.com>", "This week in tech",
         "low", "delete", "Newsletter", "Routine newsletter with nothing addressed to you.", None, False),
        (26, "Shoe Store <deals@example.com>", "40% off ends tonight",
         "low", "delete", "Promotion", "Sale promotion that expires tonight.", None, False),
    ]
    for n, (hours, sender, subject, importance, action, category, note, due, suspicious) in enumerate(samples):
        received = int((time.time() - hours * 3600) * 1000)
        store.add(
            Email(f"demo{n}", f"demo{n}", sender, "you@example.com", subject, received, ""),
            Verdict(importance=importance, action=action, category=category, note=note,
                    due=due, suspicious=suspicious),
        )
    store.set_meta("account", "you@example.com")
    store.set_meta("last_scan", str(time.time()))
