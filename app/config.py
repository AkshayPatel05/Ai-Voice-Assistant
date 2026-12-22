"""Settings read from environment variables (and a local .env file if present)."""
import os
from pathlib import Path


def _load_dotenv() -> None:
    path = Path(__file__).resolve().parent.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(get(name, str(default)))))
    except ValueError:
        return default


def telegram_token() -> str:
    return get("TELEGRAM_BOT_TOKEN")


def public_url() -> str:
    return get("PUBLIC_URL").rstrip("/")


def tz_name() -> str:
    return get("TZ_NAME", "Asia/Kolkata")


def dashboard_token() -> str:
    return get("DASHBOARD_TOKEN")


def grace_minutes() -> int:
    return _int("GRACE_MINUTES", 10, 1, 60)


def max_lesson_minutes() -> int:
    return _int("MAX_LESSON_MINUTES", 10, 1, 10)


def max_study_minutes() -> int:
    return _int("MAX_STUDY_MINUTES", 240, 5, 720)


def db_path() -> str:
    return get("DB_PATH", "bolo.db")


def twilio_account_sid() -> str:
    return get("TWILIO_ACCOUNT_SID")


def twilio_auth_token() -> str:
    return get("TWILIO_AUTH_TOKEN")


def twilio_phone_number() -> str:
    return get("TWILIO_PHONE_NUMBER")


def call_to_phone_number() -> str:
    return get("CALL_TO_PHONE_NUMBER")


def twilio_ready() -> bool:
    return bool(twilio_account_sid() and twilio_auth_token() and twilio_phone_number() and call_to_phone_number()
                and public_url().startswith("https://"))


# ---- AI and speech providers (all have free tiers) ----
def groq_key() -> str:
    return get("GROQ_API_KEY")


def groq_model() -> str:
    # Llama 3.3 70B was retired by Groq in August 2026.
    return get("GROQ_MODEL", "openai/gpt-oss-120b")


def groq_stt_model() -> str:
    return get("GROQ_STT_MODEL", "whisper-large-v3-turbo")


def gemini_key() -> str:
    return get("GEMINI_API_KEY")


def gemini_model() -> str:
    return get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def elevenlabs_key() -> str:
    return get("ELEVENLABS_API_KEY")


def elevenlabs_stt_model() -> str:
    return get("ELEVENLABS_STT_MODEL", "scribe_v3")


def elevenlabs_tts_model() -> str:
    return get("ELEVENLABS_TTS_MODEL", "eleven_flash_v2_5")


def elevenlabs_voice(language: str) -> str:
    """Voice IDs are account-specific; set one per language in .env."""
    return get("ELEVENLABS_VOICE_" + language.upper(), get("ELEVENLABS_VOICE_ID"))


def tts_provider() -> str:
    """'browser', 'elevenlabs', or optional 'edge' neural voices."""
    return get("TTS_PROVIDER", "browser").lower()


def edge_voice(language: str) -> str:
    defaults = {
        "en": "en-IN-NeerjaNeural",
        "hi": "hi-IN-SwaraNeural",
        "gu": "gu-IN-DhwaniNeural",
        "fr": "fr-FR-DeniseNeural",
        "hinglish": "en-IN-NeerjaNeural",
    }
    return get("EDGE_VOICE_" + language.upper(), defaults.get(language, "en-IN-NeerjaNeural"))
