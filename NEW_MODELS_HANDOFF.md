# Switching a project to Tigel's new speech models (handoff)

Give this file to the agent working on the other project. Everything below was verified on 2026-12-09
against the shirpala pipeline. Run the checks in section 1 first, then apply only what the project uses.

## 1. Facts to verify first

- Gateway: `https://api-nexusllm.dariasystem.com/v1` (same base URL and same key as before; nothing else changes).
- New models, now allowed on the gateway:
  - STT `tigel-whisper-fa-v1` -> `POST /audio/transcriptions` (multipart: `file`, `model`, `language=fa`, optional `vad_filter=true`)
  - TTS `tigel-tts-fa-v1` -> `POST /audio/speech` (JSON: `model`, `input`, `voice`, optional `response_format`). Voices: `arman`, `mehdi`, `sahar`, `razieh`.
- Before: STT was `whisper-large-v3`; Nexus TTS was `fish-speech` / `piper`.
- Quick check (should return text and a WAV, not 403 `model_not_allowed`):
  ```
  curl -s -H "Authorization: Bearer $KEY" -F file=@a.wav -F model=tigel-whisper-fa-v1 -F language=fa \
       https://api-nexusllm.dariasystem.com/v1/audio/transcriptions
  curl -s -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
       -d '{"model":"tigel-tts-fa-v1","input":"سلام","voice":"sahar","response_format":"wav"}' \
       https://api-nexusllm.dariasystem.com/v1/audio/speech -o t.wav
  ```
- The LAN server `192.168.0.108:8095` is the same backend; use the gateway domain, not the IP.

## 2. STT: switch to `tigel-whisper-fa-v1` (safe, recommended)

1. Default model name -> `tigel-whisper-fa-v1` (config default, `.env.example`, docker-compose default).
   A real `.env` that still says `WHISPER_MODEL=whisper-large-v3` overrides the default: change or delete it.
2. Add a fallback: if the gateway answers 400/403/404 for the model, retry once with `WHISPER_FALLBACK_MODEL`
   (default `whisper-large-v3`). Without it a refused model silently disables whatever depends on STT.
3. Send `vad_filter=true` with the request.
4. Result on 4 sample clips: equal or better than `whisper-large-v3` (correct «آزمایش است», punctuation, formal «است»).
   Small sample; it still cannot judge short vowels.

Reference implementation: `pipeline/tts_quality.py` (`_transcribe_with`, `transcribe_audio_bytes`) and
`pipeline/config.py` (`WHISPER_MODEL`, `WHISPER_FALLBACK_MODEL`). Commit `6c36979`.

## 3. TTS: `tigel-tts-fa-v1` as the main Nexus speech model

Done in commit `c311e98` (`config.py`, `audio_generator.py`, `.env.example`, `docker-compose.yml`):
- `TTS_MODEL` default `tigel-tts-fa-v1`, fallback chain `tigel-tts-fa-v1 -> piper` (fish-speech dropped).
- Voice: `TTS_VOICE` if it is one of arman/mehdi/sahar/razieh, otherwise `sahar`.
- Request `response_format: "wav"` for tigel models.

## 4. Do NOT make Nexus the main TTS provider yet

Tested `TTS_PROVIDER=nexus` end to end (Tigel text cleaner, voice rotation, quality loop; requests confirmed to hit
`tigel-tts-fa-v1` and `tigel-whisper-fa-v1`). The audio is unreliable on the Nexus route:

| voice | Nexus `/audio/speech` | `api.tigen.ir/api/speak` |
|-------|-----------------------|--------------------------|
| sahar | good | good |
| arman | mostly good | good |
| mehdi | garbled/hallucinated, ~3x too long | good |
| razieh | garbled/hallucinated, ~2x too long | good |

Same sentence, same text. Whisper heard nonsense (CER 0.6-0.75) for mehdi/razieh on Nexus, so every chunk failed the
quality loop. Keep `TTS_PROVIDER=tigel` (Tigel `/api/speak`) as the main path. Use Nexus TTS only as the fallback.
If you must use Nexus TTS, restrict it to `sahar` (and `arman`) until the server owner fixes mehdi/razieh.
Report this to the model server owner: same model, bad output only via `/v1/audio/speech` for those two voices.

## 5. Gotchas

- Tests that run with a real `.env` can flip behaviour (a `.env` value beats code defaults). Patch env in tests.
- Pytest-style test files may not run under `unittest`; check how each file is actually run.
- Never commit keys. The Nexus key hardcoded in `pipeline/config.py` / `.env.example` should be rotated.
