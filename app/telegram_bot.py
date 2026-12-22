"""Long-polling Telegram bot: links your chat, answers commands and the alarm and study buttons."""
import asyncio

import httpx

from . import config, db, scheduler
from .messages import LANG_NAMES, plan_title
from .notifiers import telegram_call

bot_username = ""
HELP = ("/today shows today's plan\n/status shows what is coming\n"
        "/pause and /resume turn all reminders off and on.")


def linked_chat() -> str:
    return db.get_setting("telegram_chat_id")


def _status_text() -> str:
    now = scheduler.now_local()
    lines = ["Reminders are paused." if db.get_setting("paused") == "1" else "Reminders are on."]
    plans = db.list_plans()
    if not plans:
        lines.append("No plans yet. Add one in the app.")
    for p in plans:
        nxt = scheduler.next_run(p, now)
        lang = f" ({LANG_NAMES[p['language']]})" if p["kind"] == "lesson" else ""
        lines.append(f"- {plan_title(p)}{lang}: " + (nxt.strftime("%a %H:%M") if nxt else "off"))
    return "\n".join(lines)


def _today_text() -> str:
    items = scheduler.agenda()
    if not items:
        return "Nothing planned for today."
    marks = {"done": "done", "now": "now", "upcoming": "later", "missed": "missed", "passed": "rang"}
    return "Today\n" + "\n".join(f"{i['time']}  {i['title']}  ({marks.get(i['status'], i['status'])})" for i in items)


async def handle_message(chat_id: int, text: str) -> None:
    parts = (text or "").strip().split()
    cmd = parts[0].lower().split("@")[0] if parts else ""
    linked = linked_chat()
    if cmd == "/start":
        if linked and linked != str(chat_id):
            reply = "This bot is already linked to another chat. Unlink it in the app settings first."
        else:
            db.set_setting("telegram_chat_id", str(chat_id))
            reply = "Linked. I will send your lessons, study blocks and alarms here.\n\n" + HELP
    elif linked != str(chat_id):
        return   # strangers get no answers
    elif cmd == "/status":
        reply = _status_text()
    elif cmd == "/today":
        reply = _today_text()
    elif cmd == "/pause":
        db.set_setting("paused", "1")
        reply = "Reminders paused. Send /resume to turn them back on."
    elif cmd == "/resume":
        db.set_setting("paused", "0")
        reply = "Reminders are on again."
    else:
        reply = HELP
    await telegram_call("sendMessage", {"chat_id": chat_id, "text": reply})


async def handle_callback(chat_id: int, message_id: int | None, callback_id: str, data: str) -> None:
    if linked_chat() != str(chat_id):
        return
    action, _, rest = (data or "").partition(":")
    answer = "Done"
    if action == "dismiss":
        answer = "Alarm dismissed" if scheduler.dismiss_ring(int(rest or 0)) else "Already handled"
    elif action == "snooze":
        rid = int(rest or 0)
        ring = db.get_ring(rid)
        answer = f"Snoozed for {ring['snooze_min']} minutes" if ring and scheduler.snooze_ring(rid) else "Already handled"
    elif action == "done":
        pid, _, day = rest.partition(":")
        answer = "Logged. Great work." if scheduler.log_study_done(int(pid or 0), day) else "Already logged"
    elif action == "noop":
        answer = ""
    await telegram_call("answerCallbackQuery", {"callback_query_id": callback_id, "text": answer})
    if message_id and action in ("dismiss", "snooze", "done"):
        await telegram_call("editMessageReplyMarkup",
                            {"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}})


async def fetch_identity() -> None:
    global bot_username
    token = config.telegram_token()
    if not token:
        return
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"https://api.telegram.org/bot{token}/getMe")
        bot_username = r.json().get("result", {}).get("username", "")
    except Exception:
        bot_username = ""


async def poll_forever() -> None:
    if not config.telegram_token():
        return
    await fetch_identity()
    offset = 0
    while True:
        token = config.telegram_token()
        try:
            async with httpx.AsyncClient(timeout=40) as client:
                r = await client.get(
                    f"https://api.telegram.org/bot{token}/getUpdates",
                    params={"timeout": 25, "offset": offset, "allowed_updates": '["message","callback_query"]'},
                )
            data = r.json()
            if not data.get("ok"):
                print(f"[telegram] {data.get('description', 'getUpdates failed')}")
                await asyncio.sleep(15)
                continue
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message")
                cb = upd.get("callback_query")
                if msg and msg.get("chat", {}).get("type") == "private":
                    await handle_message(msg["chat"]["id"], msg.get("text", ""))
                elif cb and cb.get("message", {}).get("chat", {}).get("type") == "private":
                    await handle_callback(cb["message"]["chat"]["id"], cb["message"].get("message_id"), cb["id"], cb.get("data", ""))
        except Exception as e:
            print(f"[telegram] poll error: {type(e).__name__}")
            await asyncio.sleep(10)
