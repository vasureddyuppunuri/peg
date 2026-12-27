# PEG callback service

Independent FastAPI service for webhook callers. This does not expose provider credentials to the website or replace the existing /voice preview.

## Launch

Use Python 3.12. From the callback directory run:

    python -m pip install -r requirements.txt
    python -m uvicorn app:app --host 127.0.0.1 --port 8130 --workers 1

Before launch inject these environment variables through the host or secret manager. No key files are loaded.

- OPENROUTER_API_KEY
- ELEVENLABS_API_KEY
- ELEVENLABS_VOICE_ID (the PEG voice in your ElevenLabs account)
- WEBHOOK_TOKEN (a separate random secret at least 32 bytes long, shared only with the webhook sender)

Optional settings include REDIS_URL, IDEMPOTENCY_TTL (86400 seconds), CALLBACK_TIMEOUT (60 seconds), OUTPUT_FORMAT (mp3_44100_128), OPENROUTER_MODEL (openai/gpt-4o-mini) and ELEVENLABS_MODEL (eleven_flash_v2_5).

For production use Redis with persistence and no eviction, a TTL longer than the sender retry window, a TLS ingress with response buffering disabled, body size and rate limits, and an upstream timeout above CALLBACK_TIMEOUT. Do not log authorization headers, transcripts or API keys. Without REDIS_URL the store is local to one worker and lost on restart. Configured Redis failures return 503. Do not add workers without shared Redis.

## Request

POST /callback with Authorization: Bearer <WEBHOOK_TOKEN> and Content-Type: application/json

    {"event_id":"call-83-turn-2","text":"Can you tell me a short story?","output_format":"audio/mpeg"}

Reuse the same event_id for retries. When omitted, call_sid is the key for the whole call. Use a different event_id per turn for multi-turn calls. The sender must support this bearer header and JSON contract. This is not a vendor-specific signature verifier.

The response streams MP3 (audio/mpeg or mp3_44100_128), raw signed little-endian mono PCM (pcm_16000) or raw mono mu-law (ulaw_8000). The last two formats are headerless. The voice provider receives each sentence in order. Up to three spoken segments are allowed. The service reads the next sentence after the current audio stream drains to bound memory and avoid out-of-order playback.

A duplicate returns 204 with X-Idempotent-Replay: true and no audio. A claim lasts for its TTL even on disconnect, provider failure or partial playback. This favors avoiding a second charge over replaying a lost response. Never generate a new ID automatically on transport failure. Only connection setup failures and explicit 429s are retried, with bounded exponential backoff. Failures use cached audio only if the requested voice and format match. Otherwise the first failure returns text with X-Voice-Error, and a later failure ends the stream. Audio already sent cannot be withdrawn. Interrupted compressed streams can leave a partial frame before the apology.

The sender's transcript goes to OpenRouter and the generated sentences go to ElevenLabs. Place matching ElevenLabs fallback files in fallback/<voice_id>/<output_format>. No system speech is used.

## Offline tests

    python -m pip install -r requirements-test.txt
    python -m pytest -q

Tests substitute upstream responses and use a simulated Redis server. They require no live keys.
