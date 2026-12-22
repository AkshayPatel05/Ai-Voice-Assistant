import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DISABLE_BACKGROUND"] = "1"


@pytest.fixture(autouse=True)
def fresh_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    for k in ("TELEGRAM_BOT_TOKEN", "DASHBOARD_TOKEN", "GROQ_API_KEY", "GEMINI_API_KEY", "PUBLIC_URL", "TTS_PROVIDER",
              "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"):
        monkeypatch.setenv(k, "")
    for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "CALL_TO_PHONE_NUMBER"):
        monkeypatch.setenv(k, "")
    monkeypatch.setenv("TZ_NAME", "Asia/Kolkata")
    monkeypatch.setenv("GRACE_MINUTES", "10")
    monkeypatch.setenv("MAX_LESSON_MINUTES", "10")
    from app import db
    db.init()
    yield
