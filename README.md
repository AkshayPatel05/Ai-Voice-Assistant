# Bolo Premium

Bolo is a voice-practice app for **English, Hindi, Gujarati, French, and Hinglish**. Choose either Language Practice or Interview Practice, speak naturally, and receive coaching feedback. You can practise in the browser or schedule a 5, 8, or 10 minute phone call.

```text
You speak → speech-to-text → Gemini coach → feedback → spoken reply
                                              ↓
                                  saved session and improvements
```

## What it does

- **Language Practice:** conversation practice with corrections and clearer phrasing.
- **Interview Practice:** role-specific mock interview questions, scores, strengths, a top improvement, and a stronger sample answer.
- **Scheduled calls:** Bolo calls your configured phone number at the selected time.
- **Short sessions:** calls can be 5, 8, or 10 minutes. Bolo reserves the final 30 seconds for feedback.
- **Premium voice:** ElevenLabs speech-to-text and text-to-speech are used when configured; browser speech and Groq are safe fallbacks.

## Architecture

```text
Browser practice                         Scheduled phone practice
       │                                           │
       ├── record or type ───────────────┐         ├── Twilio places the call
       │                                 │         │
       │                         Speech-to-text     └── Twilio speech input
       │                         ElevenLabs / Groq            │
       │                                 │                      │
       └─────────────────────────────────┴──────────┬───────────┘
                                                    ▼
                                      FastAPI coaching backend
                                                    │
                                      LangGraph coaching workflow
                                       ┌────────────┼────────────┐
                                       ▼            ▼            ▼
                                  Gemini AI    Learner memory  Feedback store
                                       │            │            │
                                       └────────────┴────────────┘
                                                    ▼
                                  Text-to-speech: ElevenLabs
                                   or the device's browser voice
                                                    │
                                                    ▼
                                Spoken reply and final improvement report
```

The current frontend is a browser app. The premium API is also ready for a future Android client; it uses the same speech, coaching, memory, and feedback endpoints.

## Quick start on Windows

### 1. Create and activate a virtual environment

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2. Configure the app

Copy the example only if you do not already have a `.env` file:

```powershell
Copy-Item .env.example .env
```

At minimum, add your Gemini key and a private dashboard password to `.env`:

```env
GEMINI_API_KEY=your_gemini_key
DASHBOARD_TOKEN=choose_a_long_private_password
TZ_NAME=Asia/Kolkata
```

Never commit `.env` or share any key, token, or password.

### 3. Start Bolo

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [http://localhost:8000/](http://localhost:8000/) and enter `DASHBOARD_TOKEN` when prompted.

## Create a practice schedule

1. Open **Plan** and select **New scheduled call**.
2. Select a language and either **Language Partner** or **Interview Coach**.
3. For interviews, enter the target role in **Topic**, such as `Python developer` or `HR executive`.
4. Choose the days, time, and a call length of 5, 8, or 10 minutes.
5. Save the schedule.

Without a phone-call setup, you can still open **Learn** and practise in the browser.

## Enable scheduled phone calls

Scheduled calls require Twilio and a public HTTPS URL. `localhost` cannot receive Twilio webhooks.

Add these values to `.env`:

```env
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=your_private_twilio_token
TWILIO_PHONE_NUMBER=+1...
CALL_TO_PHONE_NUMBER=+91...
PUBLIC_URL=https://your-public-https-url
```

For local testing, start Bolo in one terminal and a Cloudflare Quick Tunnel in another:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

Copy the printed `https://...trycloudflare.com` URL into `PUBLIC_URL`, then restart Bolo. Keep both terminal windows open. The temporary URL stops working when the tunnel stops. For a permanent setup, deploy Bolo or use a named tunnel.

Twilio trial accounts can call only verified recipient numbers. Never put Twilio credentials in the Android app or browser.

## Enable ElevenLabs voice

Add an ElevenLabs key and a voice ID to `.env`:

```env
ELEVENLABS_API_KEY=your_private_elevenlabs_key
ELEVENLABS_VOICE_ID=your_voice_id
```

You can also use language-specific voices:

```env
ELEVENLABS_VOICE_EN=
ELEVENLABS_VOICE_HI=
ELEVENLABS_VOICE_GU=
ELEVENLABS_VOICE_FR=
```

If these are blank, Bolo continues to work with the available browser and server fallbacks.

## Verify the installation

Run the test suite:

```powershell
python -m pytest -q
```

Check local health:

```powershell
Invoke-WebRequest http://127.0.0.1:8000/health
```

The response should be `200 OK`.

## API overview

All `/api/*` endpoints require the `X-Token` header when `DASHBOARD_TOKEN` is set.

- `POST /api/plans` creates a schedule.
- `POST /api/tutor/chat` runs a browser tutoring turn.
- `POST /api/speech/transcribe` transcribes recorded audio.
- `POST /api/speech/tts` creates spoken reply audio.
- `POST /api/premium/coach/turn` runs the Gemini-first coaching workflow.
- `GET /api/premium/feedback/{profile_id}` returns saved feedback.
- `GET /api/premium/status` reports configured providers without exposing secrets.
- `GET /health` confirms the server is running.

See [PREMIUM-ARCHITECTURE.md](PREMIUM-ARCHITECTURE.md) for the Android-ready API and provider design.

## Security checklist

- Keep `.env` private.
- Use a strong `DASHBOARD_TOKEN` whenever `PUBLIC_URL` is set.
- Rotate a provider token immediately if it is exposed.
- Use only your own phone number or a number with the recipient's consent.
- Use only voices you own or have permission to use.
