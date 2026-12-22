"""Twilio call delivery and a small, time-bounded voice coaching loop."""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

import httpx

from . import ai, config, db

TWILIO_LANG = {"en": "en-IN", "hi": "hi-IN", "gu": "gu-IN", "fr": "fr-FR", "hinglish": "en-IN"}


def readiness() -> str:
    if config.twilio_ready():
        return "ready"
    if not config.public_url().startswith("https://"):
        return "needs_public_https_url"
    return "needs_twilio_credentials"


def _url(path: str) -> str:
    return config.public_url() + path


async def start_call(plan: dict, day: str) -> tuple[bool, str]:
    if not config.twilio_ready():
        return False, "Phone calls need Twilio credentials and a public HTTPS PUBLIC_URL."
    callback = _url(f"/twilio/voice/{plan['id']}/{day}")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{config.twilio_account_sid()}/Calls.json",
                auth=(config.twilio_account_sid(), config.twilio_auth_token()),
                data={
                    "To": config.call_to_phone_number(),
                    "From": config.twilio_phone_number(),
                    "Url": callback,
                    "Method": "POST",
                    "TimeLimit": str(plan["duration_min"] * 60),
                },
            )
    except httpx.HTTPError as error:
        return False, f"Twilio request failed: {type(error).__name__}"
    if response.status_code not in (200, 201):
        return False, f"Twilio call failed ({response.status_code})"
    return True, "call started"


def valid_request(path: str, form: dict, signature: str | None) -> bool:
    """Validate Twilio's signed webhook without a Twilio SDK dependency."""
    if not signature or not config.public_url():
        return False
    payload = _url(path) + "".join(key + str(form[key]) for key in sorted(form))
    digest = hmac.new(config.twilio_auth_token().encode(), payload.encode(), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature)


def _response(inner: str) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + inner + "</Response>"


def _say(text: str, language: str) -> str:
    return f'<Say voice="alice" language="{TWILIO_LANG.get(language, "en-IN")}">{escape(text)}</Say>'


def _gather(plan: dict, day: str, prompt: str) -> str:
    action = _url(f"/twilio/voice/{plan['id']}/{day}/turn")
    language = TWILIO_LANG.get(plan["language"], "en-IN")
    return (f'<Gather input="speech" action="{escape(action)}" method="POST" speechTimeout="auto" timeout="8" '
            f'language="{language}">{_say(prompt, plan["language"])}</Gather>'
            f'<Redirect method="POST">{escape(action)}</Redirect>')


def start_twiml(plan: dict, day: str, call_sid: str) -> str:
    # Reserve the final 30 seconds for a spoken improvement report while the Twilio
    # time limit remains exactly the duration the learner chose.
    expires_at = db.utc_iso(datetime.now(timezone.utc) + timedelta(seconds=plan["duration_min"] * 60 - 30))
    db.create_call_session(call_sid, plan["id"], day, expires_at)
    topic = f" for {plan['topic']}" if plan.get("topic") else ""
    mode = "an interview" if plan["mode"] == "interview" else f"{plan['language']} practice"
    greeting = f"Hello. This is Bolo. Your {mode}{topic} starts now. Please introduce yourself when you are ready."
    return _response(_gather(plan, day, greeting))


def _expired(session: dict) -> bool:
    return datetime.fromisoformat(session["expires_at"]) <= datetime.now(timezone.utc)


async def turn_twiml(plan: dict, day: str, call_sid: str, speech_result: str) -> str:
    session = db.get_call_session(call_sid)
    if not session:
        return start_twiml(plan, day, call_sid)
    try:
        history = json.loads(session["history"])
    except json.JSONDecodeError:
        history = []
    if _expired(session):
        try:
            final = await ai.reply(plan["language"], plan["mode"], plan["level"], plan["topic"], "en", history, wrap_up=True)
            message = final["say"] + (". " + final["note"] if final.get("note") else "")
            db.add_coaching_turn(f"call-{call_sid}", plan["language"], plan["mode"], plan["level"], plan["topic"],
                                 "", final["say"], final.get("note", ""), final.get("note", ""), final.get("provider", ""))
        except ai.AIError:
            message = "Time is up. Great effort today. Your feedback will be available in Bolo."
        db.update_call_session(call_sid, history=json.dumps(history), state="completed")
        db.add_session(day, "lesson", plan["language"], plan["mode"], plan["level"], float(plan["duration_min"]),
                       sum(1 for item in history if item.get("role") == "user"), ref=f"call:{call_sid}")
        return _response(_say(message, plan["language"]) + "<Hangup/>")
    learner_text = speech_result.strip()
    if not learner_text:
        return _response(_gather(plan, day, "I did not hear you. Please say that again."))
    history.append({"role": "user", "content": learner_text[:1500]})
    try:
        reply = await ai.reply(plan["language"], plan["mode"], plan["level"], plan["topic"], "en", history)
        say = reply["say"]
        if reply.get("note"):
            say += ". Feedback: " + reply["note"]
    except ai.AIError:
        say = "I am having trouble thinking right now. Please try your answer again."
    history.append({"role": "assistant", "content": say})
    db.update_call_session(call_sid, history=json.dumps(history))
    return _response(_gather(plan, day, say))
