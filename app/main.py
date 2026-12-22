"""Bolo Premium: API + app. Run with: python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"""
import asyncio
import hmac
import os
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from . import ai, calls, coach, config, db, notifiers, scheduler, speech, telegram_bot
from .messages import plan_title

STATIC = Path(__file__).resolve().parent.parent / "static"
Lang = Literal["en", "hi", "gu", "fr", "hinglish"]
Mode = Literal["language", "study", "interview"]
Level = Literal["beginner", "intermediate", "pro"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    tasks = []
    if os.environ.get("DISABLE_BACKGROUND") != "1":
        tasks = [asyncio.create_task(scheduler.run_forever()), asyncio.create_task(telegram_bot.poll_forever())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Bolo Premium", lifespan=lifespan)


def require_token(x_token: Annotated[str | None, Header()] = None) -> None:
    expected = config.dashboard_token()
    if expected and not hmac.compare_digest(x_token or "", expected):
        raise HTTPException(status_code=401, detail="Wrong or missing password")


Auth = Depends(require_token)


# ---------------- models ----------------
class PlanIn(BaseModel):
    kind: Literal["lesson", "study", "alarm"]
    title: str = Field(default="", max_length=60)
    language: Lang = "en"
    mode: Mode = "language"
    level: Level = "beginner"
    topic: str = Field(default="", max_length=120)
    days: list[int] = Field(min_length=1, max_length=7)
    time: str
    duration_min: int = 10
    pomodoro: bool = False
    snooze_min: int = Field(default=5, ge=1, le=30)
    max_rings: int = Field(default=3, ge=1, le=10)

    @field_validator("days")
    @classmethod
    def _days(cls, v):
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("days must be 0 (Monday) to 6 (Sunday)")
        return sorted(set(v))

    @field_validator("time")
    @classmethod
    def _time(cls, v):
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("time must look like 07:30 (24 hour)")
        return v

    @model_validator(mode="after")
    def _by_kind(self):
        self.title = self.title.strip()
        self.topic = self.topic.strip()
        if self.kind == "lesson":
            cap = config.max_lesson_minutes()
            if not 1 <= self.duration_min <= cap:
                raise ValueError(f"a lesson can last 1 to {cap} minutes")
            self.pomodoro = False
        elif self.kind == "study":
            cap = config.max_study_minutes()
            if not 5 <= self.duration_min <= cap:
                raise ValueError(f"a study block can last 5 to {cap} minutes")
            if not self.title:
                self.title = self.topic or "Study time"
        else:
            self.duration_min = 1
            self.pomodoro = False
            if not self.title:
                self.title = "Alarm"
        return self


class ActiveIn(BaseModel):
    active: bool


class PausedIn(BaseModel):
    paused: bool


class ChatMsg(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=1500)


class TutorIn(BaseModel):
    language: Lang
    mode: Mode = "language"
    level: Level = "beginner"
    topic: str = Field(default="", max_length=120)
    notes: Lang = "en"
    history: list[ChatMsg] = Field(default_factory=list, max_length=60)
    wrap_up: bool = False


class PremiumProfileIn(BaseModel):
    display_name: str = Field(default="", max_length=80)
    goals: str = Field(default="", max_length=500)
    preferences: str = Field(default="", max_length=500)


class CoachTurnIn(BaseModel):
    profile_id: str = Field(default="default", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    language: Lang
    mode: Mode = "language"
    level: Level = "beginner"
    topic: str = Field(default="", max_length=120)
    notes: Lang = "en"
    text: str = Field(min_length=1, max_length=1500)
    history: list[ChatMsg] = Field(default_factory=list, max_length=20)


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    language: Lang


class SessionIn(BaseModel):
    kind: Literal["lesson", "study"]
    language: Lang | Literal[""] = ""
    mode: Mode | Literal[""] = ""
    level: Level | Literal[""] = ""
    minutes: float = Field(ge=0, le=300)
    turns: int = Field(default=0, ge=0, le=500)


def _with_next(p: dict, now) -> dict:
    nxt = scheduler.next_run(p, now)
    return {**p, "display_title": plan_title(p), "next_run": nxt.isoformat(timespec="minutes") if nxt else None}


# ---------------- state ----------------
@app.get("/api/state", dependencies=[Auth])
def state():
    now = scheduler.now_local()
    return {
        "now": now.isoformat(timespec="seconds"),
        "tz": config.tz_name(),
        "channel": "telegram" if config.telegram_token() else "console",
        "telegram_linked": bool(db.get_setting("telegram_chat_id")),
        "bot_username": telegram_bot.bot_username,
        "paused": db.get_setting("paused") == "1",
        "auth_enabled": bool(config.dashboard_token()),
        "limits": {"lesson_max": config.max_lesson_minutes(), "study_max": config.max_study_minutes()},
        "capabilities": {"ai": ai.providers(), "stt": speech.stt_available(), "tts": speech.tts_available(),
                         "agent": "langgraph" if coach.uses_langgraph() else "direct", "calls": calls.readiness()},
        "plans": [_with_next(p, now) for p in db.list_plans()],
        "rings": db.ringing_now(),
        "notifications": db.recent_notifications(),
    }


@app.get("/api/agenda", dependencies=[Auth])
def get_agenda():
    return {"items": scheduler.agenda()}


# ---------------- plans ----------------
@app.post("/api/plans", status_code=201, dependencies=[Auth])
def create_plan(body: PlanIn):
    return _with_next(db.add_plan(body.model_dump()), scheduler.now_local())


@app.put("/api/plans/{pid}", dependencies=[Auth])
def replace_plan(pid: int, body: PlanIn):
    p = db.update_plan(pid, body.model_dump())
    if not p:
        raise HTTPException(404, "Plan not found")
    return _with_next(p, scheduler.now_local())


@app.patch("/api/plans/{pid}", dependencies=[Auth])
def toggle_plan(pid: int, body: ActiveIn):
    if not db.get_plan(pid):
        raise HTTPException(404, "Plan not found")
    return _with_next(db.set_active(pid, body.active), scheduler.now_local())


@app.delete("/api/plans/{pid}", status_code=204, dependencies=[Auth])
def remove_plan(pid: int):
    if not db.delete_plan(pid):
        raise HTTPException(404, "Plan not found")


@app.post("/api/plans/{pid}/test", dependencies=[Auth])
async def test_plan(pid: int):
    p = db.get_plan(pid)
    if not p:
        raise HTTPException(404, "Plan not found")
    day = scheduler.now_local().date().isoformat()
    ring = None
    if p["kind"] == "alarm":
        ring = db.create_ring(p, day, db.utc_iso(scheduler.now_local() + timedelta(minutes=p["snooze_min"])))
    ok, detail = await notifiers.notify(p, "ring" if ring else "start", day=day, ring=ring, prefix="test: ")
    return {"ok": ok, "detail": detail}


@app.post("/api/paused", dependencies=[Auth])
def set_paused(body: PausedIn):
    db.set_setting("paused", "1" if body.paused else "0")
    return {"paused": body.paused}


@app.post("/api/telegram/unlink", dependencies=[Auth])
def unlink_telegram():
    db.del_setting("telegram_chat_id")
    return {"ok": True}


# ---------------- alarms ----------------
@app.post("/api/rings/{rid}/dismiss", dependencies=[Auth])
def ring_dismiss(rid: int):
    return {"ok": scheduler.dismiss_ring(rid)}


@app.post("/api/rings/{rid}/snooze", dependencies=[Auth])
def ring_snooze(rid: int):
    return {"ok": scheduler.snooze_ring(rid)}


# ---------------- tutor and speech ----------------
_chat_times: deque = deque(maxlen=60)


@app.post("/api/tutor/chat", dependencies=[Auth])
async def tutor_chat(body: TutorIn):
    now = time.monotonic()
    while _chat_times and now - _chat_times[0] > 60:
        _chat_times.popleft()
    if len(_chat_times) >= 40:
        raise HTTPException(429, "Too many messages. Wait a few seconds.")
    _chat_times.append(now)
    try:
        return await ai.reply(body.language, body.mode, body.level, body.topic, body.notes,
                              [m.model_dump() for m in body.history], body.wrap_up)
    except ai.AIError as e:
        raise HTTPException(503, str(e))


# ---------------- premium coaching (Android-ready) ----------------
@app.get("/api/premium/status", dependencies=[Auth])
def premium_status():
    return {
        "agent": "langgraph" if coach.uses_langgraph() else "direct",
        "llm": ai.providers(),
        "stt": speech.stt_provider() or None,
        "tts": speech.tts_provider(),
        "phone_calls": calls.readiness(),
    }


@app.get("/api/premium/profile/{profile_id}", dependencies=[Auth])
def get_premium_profile(profile_id: str):
    return db.get_profile(profile_id)


@app.put("/api/premium/profile/{profile_id}", dependencies=[Auth])
def update_premium_profile(profile_id: str, body: PremiumProfileIn):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile_id):
        raise HTTPException(422, "profile_id may contain only letters, numbers, _ and -")
    return db.save_profile(profile_id, body.display_name, body.goals, body.preferences)


@app.get("/api/premium/feedback/{profile_id}", dependencies=[Auth])
def get_premium_feedback(profile_id: str, limit: int = 20):
    return {"items": db.recent_feedback(profile_id, max(1, min(limit, 100)))}


@app.post("/api/premium/coach/turn", dependencies=[Auth])
async def premium_coach_turn(body: CoachTurnIn):
    try:
        return await coach.coach_turn(
            body.profile_id, body.language, body.mode, body.level, body.topic, body.notes, body.text,
            [message.model_dump() for message in body.history],
        )
    except ai.AIError as e:
        raise HTTPException(503, str(e))


@app.post("/api/speech/transcribe", dependencies=[Auth])
async def transcribe(request: Request, language: Lang = "en"):
    audio = await request.body()
    try:
        text = await speech.transcribe(audio, request.headers.get("content-type", ""), language)
    except speech.SpeechError as e:
        raise HTTPException(503, str(e))
    return {"text": text}


@app.post("/api/speech/tts", dependencies=[Auth])
async def tts(body: TtsIn):
    try:
        audio = await speech.synthesize(body.text, body.language)
    except speech.SpeechError as e:
        raise HTTPException(503, str(e))
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


# ---------------- progress ----------------
@app.post("/api/sessions", status_code=201, dependencies=[Auth])
def add_session(body: SessionIn):
    day = scheduler.now_local().date().isoformat()
    sid = db.add_session(day, body.kind, body.language, body.mode, body.level, round(body.minutes, 1), body.turns)
    return {"id": sid}


@app.get("/api/progress", dependencies=[Auth])
def progress():
    today = scheduler.now_local().date()
    days = [(today - timedelta(days=i)) for i in range(6, -1, -1)]
    per_day = {d.isoformat(): 0.0 for d in days}
    for s in db.sessions_since(days[0].isoformat()):
        if s["day"] in per_day:
            per_day[s["day"]] += s["minutes"]
    have = db.all_session_days()
    cursor = today if today.isoformat() in have else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in have:
        streak += 1
        cursor -= timedelta(days=1)
    week = [{"day": d.isoformat(), "label": d.strftime("%a"), "minutes": round(per_day[d.isoformat()], 1)} for d in days]
    return {
        "streak": streak,
        "practised_today": today.isoformat() in have,
        "week": week,
        "week_minutes": round(sum(w["minutes"] for w in week), 1),
        "by_language": db.totals_by_language(),
        "study_minutes_total": db.study_minutes_total(),
        "recent": db.recent_sessions(),
    }


# ---------------- Twilio voice webhooks ----------------
async def _twilio_form(request: Request) -> dict[str, str]:
    form = await request.form()
    return {str(key): str(value) for key, value in form.items()}


def _twilio_plan(pid: int):
    plan = db.get_plan(pid)
    if not plan or plan["kind"] != "lesson":
        raise HTTPException(404, "Scheduled call not found")
    return plan


@app.post("/twilio/voice/{pid}/{day}")
async def twilio_voice(pid: int, day: str, request: Request):
    form = await _twilio_form(request)
    if not calls.valid_request(request.url.path, form, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(403, "Invalid Twilio signature")
    return Response(calls.start_twiml(_twilio_plan(pid), day, form.get("CallSid", "")), media_type="application/xml")


@app.post("/twilio/voice/{pid}/{day}/turn")
async def twilio_voice_turn(pid: int, day: str, request: Request):
    form = await _twilio_form(request)
    if not calls.valid_request(request.url.path, form, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(403, "Invalid Twilio signature")
    xml = await calls.turn_twiml(_twilio_plan(pid), day, form.get("CallSid", ""), form.get("SpeechResult", ""))
    return Response(xml, media_type="application/xml")


@app.get("/health")
@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/v1/models")
def models():
    """Return a minimal OpenAI-style model listing for connection probes."""
    return {
        "object": "list",
        "data": [{
            "id": "bolo-premium-tutor",
            "object": "model",
            "created": 0,
            "owned_by": "bolo-premium",
        }],
    }


# The app itself (index.html, app.js, manifest, service worker, icons). Mounted last so the API wins.
app.mount("/", StaticFiles(directory=STATIC, html=True), name="app")
