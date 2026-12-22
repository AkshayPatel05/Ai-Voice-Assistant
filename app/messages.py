"""Reminder wording and buttons. Pure functions, no network."""
from . import config

LANG_NAMES = {"en": "English", "hi": "Hindi", "gu": "Gujarati", "fr": "French", "hinglish": "Hinglish"}
LEVEL_NAMES = {"beginner": "Beginner", "intermediate": "Intermediate", "pro": "Pro"}
MODE_NAMES = {"language": "Language partner", "study": "Study buddy", "interview": "Interview coach"}
FOCUS_MIN, BREAK_MIN = 25, 5


def plan_title(p: dict) -> str:
    if p.get("title"):
        return p["title"]
    if p["kind"] == "lesson":
        return LANG_NAMES.get(p["language"], p["language"]) + " practice"
    if p["kind"] == "study":
        return "Study time"
    return "Alarm"


def app_link(plan_id: int | None = None) -> str:
    base = config.public_url()
    if not base:
        return ""
    return f"{base}/?plan={plan_id}" if plan_id else base


def compose(p: dict, key: str, day: str = "", ring: dict | None = None):
    """Return (text, button_rows) for one scheduled event."""
    title = plan_title(p)
    rows: list[list[dict]] = []
    link = app_link(p["id"])

    if p["kind"] == "alarm":
        count, total = (ring["count"], ring["max_rings"]) if ring else (1, p["max_rings"])
        text = f"Alarm: {title}\nRing {count} of {total}"
        if ring:
            rows.append([
                {"text": "Dismiss", "callback_data": f"dismiss:{ring['id']}"},
                {"text": f"Snooze {ring['snooze_min']} min", "callback_data": f"snooze:{ring['id']}"},
            ])
    elif p["kind"] == "lesson":
        text = (f"Time for your {LANG_NAMES.get(p['language'], p['language'])} practice.\n"
                f"{MODE_NAMES.get(p['mode'], p['mode'])}, {LEVEL_NAMES.get(p['level'], p['level']).lower()} level, "
                f"up to {p['duration_min']} minutes.")
        if p.get("topic"):
            text += f"\nTopic: {p['topic']}"
        _add_open(rows, "Start lesson", link)
    else:  # study
        if key == "start":
            text = f"Study time: {title}.\n{p['duration_min']} minutes"
            text += f", in {FOCUS_MIN} minute focus blocks with {BREAK_MIN} minute breaks." if p["pomodoro"] else "."
            _add_open(rows, "Open Bolo", link)
        elif key.startswith("break"):
            text = f"Break time. Stand up, stretch and drink some water. Back to work in {BREAK_MIN} minutes."
        elif key.startswith("focus"):
            text = f"Break over. Focus on {title} for the next block."
        else:  # end
            text = f"Study block finished: {title}.\nDid you get it done?"
            rows.append([{"text": "Yes, I studied", "callback_data": f"done:{p['id']}:{day}"}])

    if link and not link.startswith("https://") and p["kind"] != "alarm" and key == "start":
        text += f"\n\nOpen Bolo: {link}"   # Telegram url buttons need https, so send plain text instead
    return text, rows


def _add_open(rows: list, label: str, link: str) -> None:
    if link.startswith("https://"):
        rows.append([{"text": label, "url": link}])
