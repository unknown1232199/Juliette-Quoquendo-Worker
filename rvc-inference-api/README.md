# Juliette RVC Inference API

Separate inference service for the Discord bot. It is not deployed to Wispbyte.

## Engine

The Docker image installs the upstream [RVC-Project Retrieval-based-Voice-Conversion](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion) package and invokes its `rvc infer` CLI. The upstream project provides the conversion engine; this small FastAPI service provides authentication, model lookup, temporary WAV handling, and a stable JSON interface.

The bot host does not install PyTorch or run inference. Quoquendo sends the WAV produced by its existing TTS provider to this service, receives converted WAV bytes, and then plays those bytes in Discord.

## API contract

- `POST /convert`
- Authorization: `Bearer JULIETTE_RVC_API_KEY`
- JSON fields: `model`, `input_format: "wav"`, `audio_base64`, optional `model_download_url`, `model_download_format: "drive-folder"`
- Optional conversion fields: `pitch` (-24 to 24), `f0_method` (`pm` or `rmvpe`), `index_rate` (0 to 1), `rms_mix_rate` (0 to 1), and `protect` (0 to 0.5).
- JSON response: `audio_base64`, `model`, and `model_sha256`.

The request parameters map to the upstream CLI's pitch, F0, retrieval-index, RMS, and consonant-protection options. The API validates the WAV, serializes inference, enforces a timeout, and validates the returned WAV.

## Connect Quoquendo

Set these environment variables in the Discord bot runtime:

- `JULIETTE_RVC_BACKEND=rvc-project-api`
- `JULIETTE_RVC_URL=https://your-rvc-service.example` (base URL, without `/convert`)
- `JULIETTE_RVC_API_KEY=...`

Optionally set `JULIETTE_RVC_LIBRARY_URL` to a shared Google Drive **folder** containing the model checkpoint and optional index. Do not use a single-file link here; the current downloader accepts folder links only.

The existing `rvc_stage.process_tts_audio()` selects the backend. The default remains `engine`, so current Engine users are not changed. No RVC conversion is enabled automatically; the bot's local model catalog and `rvc_enabled` setting remain required.

## Deploy

Use a persistent-volume Linux host. RVC inference needs substantially more disk, memory and CPU/GPU resources than the Wispbyte bot. Build this directory with Docker and mount persistent storage for the model cache and work directory.

Set `JULIETTE_RVC_API_KEY` to a long random secret. Keep the service behind HTTPS. Do not expose it without authentication. CPU inference may be slow.

The Docker image installs the upstream RVC package from its Git repository. That project is actively developed; verify its runtime dependencies and CLI flags on the target host before production use.

## Model library

The shared folder should contain the Teto model's .pth and optional .index, preferably inside a named subfolder. The service rejects ambiguous multiple-checkpoint folders instead of guessing. The local JSON metadata is not loaded as executable code.

## Safety

- Model files are untrusted inputs. Only use checkpoints from sources you trust and have permission to use.
- Downloads are capped by `RVC_MAX_DOWNLOAD_BYTES`.
- Model files remain in the persistent external cache.
- The service does not auto-enable a model in the Discord bot.
- Never commit API keys or other secrets to GitHub.
