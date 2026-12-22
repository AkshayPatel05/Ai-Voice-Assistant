"""Ways to reach the learner: Telegram (free) with a console fallback for testing."""
import httpx

from . import calls, config, db
from .messages import compose


class ConsoleNotifier:
    name = "console"

    async def send(self, text: str, rows=None):
        print(f"[reminder] {text!r}")
        return True, "printed to console (no Telegram token set)"


class TelegramNotifier:
    name = "telegram"

    async def send(self, text: str, rows=None):
        chat_id = db.get_setting("telegram_chat_id")
        if not chat_id:
            return False, "Telegram not linked yet. Send /start to your bot."
        payload = {"chat_id": chat_id, "text": text}
        if rows:
            payload["reply_markup"] = {"inline_keyboard": rows}
        return await telegram_call("sendMessage", payload)


async def telegram_call(method: str, payload: dict, timeout: float = 15.0):
    token = config.telegram_token()
    if not token:
        return False, "No TELEGRAM_BOT_TOKEN set"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(f"https://api.telegram.org/bot{token}/{method}", json=payload)
        data = r.json()
        if r.status_code == 200 and data.get("ok"):
            return True, "sent"
        return False, f"Telegram error {r.status_code}: {data.get('description', 'unknown')}"
    except Exception as e:  # network trouble must never crash the scheduler
        return False, f"Telegram request failed: {type(e).__name__}"


def get_notifier():
    return TelegramNotifier() if config.telegram_token() else ConsoleNotifier()


async def notify(plan: dict, key: str, day: str = "", ring: dict | None = None, prefix: str = ""):
    """Compose, send and record one reminder. Returns (ok, detail)."""
    if plan["kind"] == "lesson" and key == "start" and calls.readiness() == "ready":
        ok, detail = await calls.start_call(plan, day)
        db.add_notification(plan["id"], "twilio_call", ok, prefix + detail)
        return ok, detail
    text, rows = compose(plan, key, day, ring)
    notifier = get_notifier()
    ok, detail = await notifier.send(text, rows)
    db.add_notification(plan["id"], notifier.name, ok, prefix + detail)
    return ok, detail
