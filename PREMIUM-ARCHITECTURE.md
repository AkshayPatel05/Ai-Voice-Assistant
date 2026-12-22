# Bolo Premium architecture

The current server is an Android-ready coaching backend. The mobile client records audio, calls the speech endpoint,
sends text to the coaching endpoint, then plays the returned speech audio.

```text
Android client -> ElevenLabs STT (or Groq fallback) -> LangGraph coaching workflow
               -> Gemini-first model + SQLite learner profile/memory
               -> saved feedback -> ElevenLabs TTS (or browser/Edge fallback)
```

## Premium API

All endpoints use the existing `X-Token` dashboard authentication when `DASHBOARD_TOKEN` is set.

- `PUT /api/premium/profile/{profile_id}` saves display name, goals, and preferences.
- `POST /api/premium/coach/turn` receives text plus session context and returns the coach reply, note, provider, turn ID,
  and one actionable improvement. It also saves the turn and latest feedback.
- `GET /api/premium/feedback/{profile_id}` returns saved coaching feedback.
- `GET /api/premium/status` reveals the configured providers without exposing secrets.

## Android turn sequence

1. Record a short audio turn.
2. Send it to `POST /api/speech/transcribe?language=en`.
3. Send the transcript to `POST /api/premium/coach/turn`.
4. Play `say` with `POST /api/speech/tts`; render `note` and `improvement` in the app.

## Scheduled calls

Language and interview schedules are call-first. Once Twilio is ready, Bolo calls the configured destination at the selected
time, runs a voice coaching loop, and reserves the final 30 seconds for spoken feedback. A call never exceeds the selected
5, 8, or 10 minute duration.

Set `PUBLIC_URL` to a publicly reachable **HTTPS** address before enabling calls. Twilio cannot send call webhooks to
`localhost`. A trial account can only call verified numbers.
