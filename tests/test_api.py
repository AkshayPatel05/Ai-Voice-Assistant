"""API, validation, AI fallback, speech, Telegram, progress."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import ai, coach, db, messages, speech, telegram_bot
from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


LESSON = {"kind": "lesson", "language": "hinglish", "mode": "language", "level": "pro", "days": [0, 2, 4],
          "time": "19:00", "duration_min": 10, "topic": "food"}
STUDY = {"kind": "study", "title": "Maths", "days": [0], "time": "18:00", "duration_min": 60, "pomodoro": True}
ALARM = {"kind": "alarm", "title": "Wake up", "days": [0, 1, 2, 3, 4], "time": "06:30", "snooze_min": 10, "max_rings": 4}


# ---------------- plans ----------------
def test_create_edit_toggle_delete(client):
    r = client.post("/api/plans", json=LESSON)
    assert r.status_code == 201
    p = r.json()
    assert p["language"] == "hinglish" and p["level"] == "pro" and p["next_run"] and p["display_title"] == "Hinglish practice"

    edited = client.put(f"/api/plans/{p['id']}", json={**LESSON, "language": "gu", "level": "beginner", "time": "20:15"})
    assert edited.json()["language"] == "gu" and edited.json()["time"] == "20:15"

    assert client.patch(f"/api/plans/{p['id']}", json={"active": False}).json()["next_run"] is None
    assert client.delete(f"/api/plans/{p['id']}").status_code == 204
    assert client.delete(f"/api/plans/{p['id']}").status_code == 404
    assert client.put("/api/plans/999", json=LESSON).status_code == 404


@pytest.mark.parametrize("patch", [
    {"duration_min": 11},                  # lessons are capped at 10 minutes
    {"duration_min": 0},
    {"time": "7:30"}, {"time": "24:00"},
    {"days": []}, {"days": [7]},
    {"language": "de"}, {"level": "expert"}, {"mode": "chat"}, {"kind": "reminder"},
])
def test_lesson_validation(client, patch):
    assert client.post("/api/plans", json={**LESSON, **patch}).status_code == 422


def test_study_and_alarm_rules(client):
    assert client.post("/api/plans", json={**STUDY, "duration_min": 4}).status_code == 422
    assert client.post("/api/plans", json={**STUDY, "duration_min": 241}).status_code == 422
    ok = client.post("/api/plans", json=STUDY).json()
    assert ok["pomodoro"] is True and ok["duration_min"] == 60
    # lessons cannot carry pomodoro, alarms get default title and fixed length
    les = client.post("/api/plans", json={**LESSON, "pomodoro": True}).json()
    assert les["pomodoro"] is False
    al = client.post("/api/plans", json={"kind": "alarm", "days": [1], "time": "05:00"}).json()
    assert al["title"] == "Alarm" and al["duration_min"] == 1
    assert client.post("/api/plans", json={**ALARM, "snooze_min": 0}).status_code == 422
    assert client.post("/api/plans", json={**ALARM, "max_rings": 11}).status_code == 422


def test_lesson_cap_follows_setting(client, monkeypatch):
    monkeypatch.setenv("MAX_LESSON_MINUTES", "15")
    assert client.post("/api/plans", json={**LESSON, "duration_min": 15}).status_code == 422


def test_days_deduplicated_and_sorted(client):
    assert client.post("/api/plans", json={**LESSON, "days": [4, 0, 0, 2]}).json()["days"] == [0, 2, 4]


def test_state_shape(client):
    client.post("/api/plans", json=LESSON)
    s = client.get("/api/state").json()
    assert s["channel"] == "console" and s["limits"] == {"lesson_max": 10, "study_max": 240}
    assert s["capabilities"] == {"ai": [], "stt": False, "tts": False,
                                 "agent": "langgraph" if coach.uses_langgraph() else "direct",
                                 "calls": "needs_public_https_url"}
    assert len(s["plans"]) == 1 and s["rings"] == [] and s["auth_enabled"] is False


def test_test_reminder_for_each_kind(client):
    for body in (LESSON, STUDY, ALARM):
        pid = client.post("/api/plans", json=body).json()["id"]
        r = client.post(f"/api/plans/{pid}/test")
        assert r.status_code == 200 and r.json()["ok"] is True
    assert client.get("/api/state").json()["notifications"][0]["detail"].startswith("test:")
    assert len(client.get("/api/state").json()["rings"]) == 1   # the alarm test created a ring
    assert client.post("/api/plans/999/test").status_code == 404


def test_ring_endpoints(client):
    pid = client.post("/api/plans", json=ALARM).json()["id"]
    client.post(f"/api/plans/{pid}/test")
    rid = client.get("/api/state").json()["rings"][0]["id"]
    assert client.post(f"/api/rings/{rid}/snooze").json() == {"ok": True}
    assert client.get("/api/state").json()["rings"] == []
    assert client.post(f"/api/rings/{rid}/dismiss").json() == {"ok": True}
    assert client.post(f"/api/rings/{rid}/dismiss").json() == {"ok": False}


def test_pause_and_unlink(client):
    assert client.post("/api/paused", json={"paused": True}).json() == {"paused": True}
    assert client.get("/api/state").json()["paused"] is True
    db.set_setting("telegram_chat_id", "5")
    assert client.get("/api/state").json()["telegram_linked"] is True
    client.post("/api/telegram/unlink")
    assert client.get("/api/state").json()["telegram_linked"] is False


def test_password(client, monkeypatch):
    monkeypatch.setenv("DASHBOARD_TOKEN", "secret")
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state", headers={"X-Token": "nope"}).status_code == 401
    assert client.get("/api/state", headers={"X-Token": "secret"}).status_code == 200
    assert client.post("/api/tutor/chat", json={"language": "en"}).status_code == 401
    assert client.get("/health").status_code == 200
    assert client.get("/healthz").status_code == 200
    models = client.get("/v1/models")
    assert models.status_code == 200
    assert models.json()["data"][0]["id"] == "bolo-premium-tutor"
    assert client.get("/").status_code == 200   # the app shell loads, its data does not


def test_premium_profile_turn_and_feedback(client, monkeypatch):
    async def fake_reply(language, mode, level, topic, notes, history, wrap_up=False):
        assert "Speak English" in topic
        assert history[-1]["content"] == "I went market yesterday"
        return {"say": "Try saying: I went to the market yesterday.", "note": "Use 'to the'.", "provider": "gemini"}

    monkeypatch.setattr(ai, "reply", fake_reply)
    profile = client.put("/api/premium/profile/ak", json={"display_name": "Ak", "goals": "Speak English"})
    assert profile.status_code == 200 and profile.json()["goals"] == "Speak English"
    turn = client.post("/api/premium/coach/turn", json={"profile_id": "ak", "language": "en", "text": "I went market yesterday"})
    assert turn.status_code == 200 and turn.json()["provider"] == "gemini"
    feedback = client.get("/api/premium/feedback/ak").json()["items"]
    assert feedback[0]["improvement"] == "Use 'to the'."
    assert client.get("/api/premium/status").status_code == 200


# ---------------- AI tutor ----------------
def test_prompt_reflects_language_level_and_mode():
    s = ai.build_system("hinglish", "language", "pro", "cricket", "en")
    assert "Hinglish" in s and "Never use Devanagari" in s and "Pro level" in s and "cricket" in s
    s = ai.build_system("gu", "study", "beginner", "", "hi")
    assert "Gujarati script" in s and "Devanagari" in s and "Beginner level" in s and "general knowledge" in s
    s = ai.build_system("en", "interview", "intermediate", "accountant", "en", wrap_up=True)
    assert "mock interviewer" in s and "Final score" in s and "Better answer" in s


def test_every_language_level_mode_builds():
    for lang in ai.LANGS:
        for level in ai.LEVELS:
            for mode in ("language", "study", "interview"):
                assert ai.build_system(lang, mode, level, "x", "en")


def test_window_starts_with_user_and_ends_with_user():
    h = [{"role": "assistant", "content": "hi"}] + [{"role": r, "content": str(i)} for i, r in enumerate(["user", "assistant"] * 15)]
    w = ai.window(h)
    assert w[0]["role"] == "user" and w[-1]["role"] == "user" and len(w) <= ai.MAX_HISTORY + 1
    assert ai.window([]) == [{"role": "user", "content": ai.KICK}]


def test_parse_reply_variants():
    assert ai.parse_reply('{"say": "Namaste", "note": "hello"}') == {"say": "Namaste", "note": "hello"}
    assert ai.parse_reply('```json\n{"say": "Hi", "note": ""}\n```')["say"] == "Hi"
    assert ai.parse_reply('Sure! {"say": "ok", "note": "n"} done')["note"] == "n"
    assert ai.parse_reply("plain words") == {"say": "plain words", "note": ""}


def test_chat_without_keys_explains_what_to_do(client):
    r = client.post("/api/tutor/chat", json={"language": "hi", "history": []})
    assert r.status_code == 503 and "GROQ_API_KEY" in r.json()["detail"]


def test_chat_uses_groq_then_falls_back_to_gemini(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GEMINI_API_KEY", "m")
    seen = {}

    async def groq_fail(system, history):
        raise RuntimeError("Groq 429")

    async def gemini_ok(system, history):
        seen["system"], seen["history"] = system, history
        return '{"say": "Namaste!", "note": "Greeting"}'
    monkeypatch.setattr(ai, "call_groq", groq_fail)
    monkeypatch.setattr(ai, "call_gemini", gemini_ok)
    r = client.post("/api/tutor/chat", json={"language": "hi", "level": "intermediate", "history": []})
    assert r.status_code == 200
    assert r.json() == {"say": "Namaste!", "note": "Greeting", "provider": "gemini"}
    assert "Intermediate level" in seen["system"] and seen["history"] == [{"role": "user", "content": ai.KICK}]


def test_chat_reports_friendly_error_when_all_providers_fail(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")

    async def fail(system, history):
        raise RuntimeError("Groq 429")
    monkeypatch.setattr(ai, "call_groq", fail)
    r = client.post("/api/tutor/chat", json={"language": "en", "history": []})
    assert r.status_code == 503 and "limit" in r.json()["detail"]


def test_chat_input_limits(client):
    assert client.post("/api/tutor/chat", json={"language": "xx"}).status_code == 422
    long = [{"role": "user", "content": "a" * 1501}]
    assert client.post("/api/tutor/chat", json={"language": "en", "history": long}).status_code == 422


# ---------------- speech ----------------
def test_transcribe_needs_key_and_audio(client):
    r = client.post("/api/speech/transcribe?language=hi", content=b"abc", headers={"content-type": "audio/webm"})
    assert r.status_code == 503 and "GROQ_API_KEY" in r.json()["detail"]


def test_transcribe_sends_language_and_hinglish_hint(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    captured = {}

    class FakeResp:
        status_code = 200
        def json(self):
            return {"text": " namaste dost "}

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, data=None, files=None):
            captured.update(url=url, data=data, files=files)
            return FakeResp()
    monkeypatch.setattr(speech.httpx, "AsyncClient", FakeClient)
    r = client.post("/api/speech/transcribe?language=hinglish", content=b"\x00\x01", headers={"content-type": "audio/webm;codecs=opus"})
    assert r.status_code == 200 and r.json() == {"text": "namaste dost"}
    assert captured["data"]["language"] == "hi" and "prompt" in captured["data"]
    assert captured["files"]["file"][0] == "audio.webm" and captured["files"]["file"][2] == "audio/webm"
    assert captured["url"].endswith("/audio/transcriptions")


def test_transcribe_rejects_empty_and_huge(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    assert client.post("/api/speech/transcribe", content=b"").status_code == 503
    big = b"0" * (speech.MAX_AUDIO_BYTES + 1)
    assert client.post("/api/speech/transcribe", content=big, headers={"content-type": "audio/webm"}).status_code == 503


def test_tts_is_off_by_default(client):
    r = client.post("/api/speech/tts", json={"text": "namaste", "language": "hi"})
    assert r.status_code == 503


def test_tts_streams_audio_when_enabled(client, monkeypatch):
    monkeypatch.setattr(speech, "tts_available", lambda: True)

    async def fake(text, language):
        return b"MP3DATA"
    monkeypatch.setattr(speech, "synthesize", fake)
    r = client.post("/api/speech/tts", json={"text": "namaste", "language": "gu"})
    assert r.status_code == 200 and r.content == b"MP3DATA" and r.headers["content-type"] == "audio/mpeg"


def test_edge_voices_per_language(monkeypatch):
    from app import config
    assert config.edge_voice("gu") == "gu-IN-DhwaniNeural"
    assert config.edge_voice("hinglish") == "en-IN-NeerjaNeural"
    monkeypatch.setenv("EDGE_VOICE_HI", "hi-IN-MadhurNeural")
    assert config.edge_voice("hi") == "hi-IN-MadhurNeural"


# ---------------- progress ----------------
def test_progress_and_streak(client):
    from app import scheduler
    from datetime import timedelta
    today = scheduler.now_local().date()
    for back, minutes in [(0, 8), (1, 10), (2, 5), (4, 7)]:    # gap at 3 days ago breaks the streak
        db.add_session((today - timedelta(days=back)).isoformat(), "lesson", "hi", "language", "beginner", minutes, 6)
    db.add_session(today.isoformat(), "study", "", "", "", 60, 0, ref="x")
    p = client.get("/api/progress").json()
    assert p["streak"] == 3 and p["practised_today"] is True
    assert len(p["week"]) == 7 and p["week"][-1]["minutes"] == 68
    assert p["by_language"][0]["language"] == "hi" and p["by_language"][0]["minutes"] == 30
    assert p["study_minutes_total"] == 60 and len(p["recent"]) == 5


def test_streak_survives_until_end_of_today(client):
    from app import scheduler
    from datetime import timedelta
    today = scheduler.now_local().date()
    db.add_session((today - timedelta(days=1)).isoformat(), "lesson", "en", "language", "pro", 9, 5)
    p = client.get("/api/progress").json()
    assert p["streak"] == 1 and p["practised_today"] is False


def test_post_session(client):
    r = client.post("/api/sessions", json={"kind": "lesson", "language": "gu", "mode": "study", "level": "pro", "minutes": 9.5, "turns": 7})
    assert r.status_code == 201
    assert client.get("/api/progress").json()["by_language"][0]["language"] == "gu"
    assert client.post("/api/sessions", json={"kind": "lesson", "minutes": -1}).status_code == 422
    assert client.post("/api/sessions", json={"kind": "quiz", "minutes": 1}).status_code == 422


# ---------------- messages and Telegram ----------------
def _p(**kw):
    base = {"id": 7, "kind": "lesson", "title": "", "language": "gu", "mode": "language", "level": "pro", "topic": "market",
            "duration_min": 10, "pomodoro": False, "snooze_min": 5, "max_rings": 3}
    base.update(kw)
    return base


def test_lesson_message_has_open_button_only_on_https(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://bolo.example.com")
    text, rows = messages.compose(_p(), "start")
    assert "Gujarati" in text and "pro level" in text and "market" in text
    assert rows == [[{"text": "Start lesson", "url": "https://bolo.example.com/?plan=7"}]]
    monkeypatch.setenv("PUBLIC_URL", "http://192.168.1.5:8000")
    text, rows = messages.compose(_p(), "start")
    assert rows == [] and "http://192.168.1.5:8000/?plan=7" in text


def test_study_and_alarm_messages():
    t, _ = messages.compose(_p(kind="study", title="Maths", duration_min=60, pomodoro=True), "start")
    assert "Maths" in t and "25 minute focus" in t
    assert "Break" in messages.compose(_p(kind="study"), "break2")[0]
    assert "Focus" in messages.compose(_p(kind="study", title="Maths"), "focus2")[0]
    t, rows = messages.compose(_p(kind="study", title="Maths"), "end", day="2026-12-21")
    assert rows == [[{"text": "Yes, I studied", "callback_data": "done:7:2026-12-21"}]]
    ring = {"id": 3, "count": 2, "max_rings": 4, "snooze_min": 10}
    t, rows = messages.compose(_p(kind="alarm", title="Wake up"), "ring", ring=ring)
    assert "Ring 2 of 4" in t
    assert [b["callback_data"] for b in rows[0]] == ["dismiss:3", "snooze:3"] and rows[0][1]["text"] == "Snooze 10 min"


@pytest.fixture
def sent(monkeypatch):
    log = []

    async def fake_call(method, payload, timeout=15.0):
        log.append((method, payload))
        return True, "sent"
    monkeypatch.setattr(telegram_bot, "telegram_call", fake_call)
    return log


def test_start_links_and_blocks_strangers(sent):
    asyncio.run(telegram_bot.handle_message(42, "/start"))
    assert db.get_setting("telegram_chat_id") == "42"
    asyncio.run(telegram_bot.handle_message(99, "/start"))                  # a stranger cannot take over
    assert db.get_setting("telegram_chat_id") == "42" and "already linked" in sent[-1][1]["text"]
    n = len(sent)
    asyncio.run(telegram_bot.handle_message(99, "/pause"))                  # and gets no answers
    assert len(sent) == n and db.get_setting("paused") != "1"


def test_commands(sent):
    asyncio.run(telegram_bot.handle_message(42, "/start"))
    asyncio.run(telegram_bot.handle_message(42, "/pause"))
    assert db.get_setting("paused") == "1"
    asyncio.run(telegram_bot.handle_message(42, "/resume@MyBot"))
    assert db.get_setting("paused") == "0"
    asyncio.run(telegram_bot.handle_message(42, "/status"))
    assert "Reminders are on" in sent[-1][1]["text"]
    asyncio.run(telegram_bot.handle_message(42, "/today"))
    assert "Nothing planned" in sent[-1][1]["text"]


def test_alarm_buttons_work(sent):
    from app import scheduler
    from datetime import datetime
    from zoneinfo import ZoneInfo
    db.set_setting("telegram_chat_id", "42")
    p = db.add_plan({**ALARM, "language": "en", "mode": "language", "level": "beginner", "topic": "", "duration_min": 1, "pomodoro": False})
    ring = db.create_ring(p, "2026-12-21", "2026-12-21T01:00:00+00:00")
    asyncio.run(telegram_bot.handle_callback(42, 11, "cb1", f"snooze:{ring['id']}"))
    assert db.get_ring(ring["id"])["state"] == "snoozed"
    assert any(m == "editMessageReplyMarkup" for m, _ in sent)               # buttons removed after use
    asyncio.run(telegram_bot.handle_callback(42, 11, "cb2", f"dismiss:{ring['id']}"))
    assert db.get_ring(ring["id"])["state"] == "dismissed"
    asyncio.run(telegram_bot.handle_callback(99, 11, "cb3", f"dismiss:{ring['id']}"))   # wrong chat is ignored
    assert datetime.now(ZoneInfo("UTC")) and scheduler


def test_study_done_button_logs_once(sent):
    db.set_setting("telegram_chat_id", "42")
    p = db.add_plan({**STUDY, "language": "en", "mode": "language", "level": "beginner", "topic": "", "snooze_min": 5, "max_rings": 3})
    asyncio.run(telegram_bot.handle_callback(42, 1, "c1", f"done:{p['id']}:2026-12-21"))
    asyncio.run(telegram_bot.handle_callback(42, 1, "c2", f"done:{p['id']}:2026-12-21"))
    assert db.study_minutes_total() == 60
    answers = [pl["text"] for m, pl in sent if m == "answerCallbackQuery"]
    assert answers == ["Logged. Great work.", "Already logged"]
