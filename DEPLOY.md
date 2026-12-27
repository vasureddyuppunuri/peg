# Deploy PEG

The Render blueprint in `render.yaml` deploys the PEG website, speech recognition endpoint, and voice reply endpoint together. It does not deploy the separate webhook service in `callback/app.py`.

## Before connecting GitHub

Create a dedicated repository for this project rather than pushing from the `C:\Users\uppun` Git root. Only include the PEG project files. The project `.gitignore` excludes `api.txt`, `PEG-KEY.txt`, and local Python environments; still check the GitHub changes list before pushing and never commit API keys.

The deployment needs these files and folders:

- `callback/` including its Python source and requirements
- `site/`
- `sherpa-onnx-whisper-tiny.en/` including the encoder, decoder, and token files
- `render.yaml`

The ONNX model files must be in the repository because `/listen` performs speech recognition locally. Keep the single Render instance and one Uvicorn worker: the speech model and rate limits are held in process memory.

## Deploy on Render

1. Push the project to GitHub.
2. In Render, select **New + → Blueprint**, connect the repository, and deploy the `render.yaml` blueprint.
3. Enter your OpenRouter and ElevenLabs API keys when prompted for the unsynced environment variables. Do not add either key to source files.
4. Wait for the service to finish deploying, then open its `onrender.com` URL. Render supplies HTTPS automatically; use that URL for microphone access on mobile.
5. If you add a custom domain, set `PUBLIC_ORIGIN` in Render to its exact HTTPS origin (for example, `https://peg.example.com`). Do not include a path or trailing slash.

The blueprint loads the Whisper model before reporting healthy, so the first conversation does not pay the model-loading delay. The service limits each client to 10 voice requests and 30 transcription requests per minute. These limits are per process and reset when the service restarts; they are not a billing cap. Set usage limits or billing alerts with OpenRouter and ElevenLabs before sharing the public URL. For reliable, fast speech recognition, choose an always-on Render instance with at least 1 CPU and 2 GB RAM (`1c-2g`); this is a paid plan. The blueprint leaves the plan unset so it does not silently select a paid tier.

To install on a phone, visit the HTTPS URL in Safari or Chrome and use **Add to Home Screen**. This creates a home-screen shortcut; the site is not configured for offline use.

## Backup API keys

In Render > peg-voice > Environment, keep OPENROUTER_API_KEY and ELEVENLABS_API_KEY as primary secrets.
Add OPENROUTER_BACKUP_KEYS and ELEVENLABS_BACKUP_KEYS as needed. Each takes that provider's own authorized keys in priority order separated by commas or newlines. Save and deploy. Keep these values out of source control and browser code.

On authentication, quota, throttling, connection or server failures before the first output, PEG tries the next available key. It skips failed keys for five minutes for authentication or payment errors and 30 seconds for transient errors. Cooldowns reset on restart. Keys sharing one account may share quota.
