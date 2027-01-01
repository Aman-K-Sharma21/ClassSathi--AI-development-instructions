# Backend test submodule

The backend tests run under `pytest` from the `backend/` directory. The Flask/FastAPI selftest lives here.

## Groq runtime configuration

Configure real Groq providers through process environment variables or the
ordinary Pydantic settings file. The backend API and lecture worker both call
the same `app.config.get_settings()` source, so use the same environment for
both processes.

Required for real text generation:

- `GROQ_API_KEY`
- `GROQ_ENABLED=true`
- `AI_PROVIDER=groq`
- `TRANSCRIPTION_EXTERNAL_PROCESSING_ENABLED=true`
- `AI_USAGE_ACCOUNTING_ENABLED=true`

Required for real transcription:

- `GROQ_API_KEY`
- `GROQ_ENABLED=true`
- `TRANSCRIPTION_PROVIDER=groq`
- `TRANSCRIPTION_EXTERNAL_PROCESSING_ENABLED=true`
- `GROQ_FREE_TIER_CONFIRMED=true`
- `GROQ_DAILY_AUDIO_SECONDS_BUDGET=<positive local audio-seconds budget>`

Example PowerShell setup, with the secret supplied outside source control:

```powershell
$env:GROQ_API_KEY="<provided securely by the operator>"
$env:GROQ_ENABLED="true"
$env:AI_PROVIDER="groq"
$env:TRANSCRIPTION_PROVIDER="groq"
$env:TRANSCRIPTION_EXTERNAL_PROCESSING_ENABLED="true"
$env:GROQ_FREE_TIER_CONFIRMED="true"
$env:GROQ_DAILY_AUDIO_SECONDS_BUDGET="180"
$env:AI_USAGE_ACCOUNTING_ENABLED="true"

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Start in a second shell with the same environment:
python -m app.workers.lecture_processor
```

For mock/test mode, set `AI_PROVIDER=mock` and `TRANSCRIPTION_PROVIDER=mock`
only in development or test environments. Mock providers are never substituted
silently when a real provider is selected. Missing real-provider credentials
fail with a sanitized configuration error that names the missing setting,
without exposing the credential.
