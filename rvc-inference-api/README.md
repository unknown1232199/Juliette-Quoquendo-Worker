# Juliette RVC Inference API

Separate inference service for the Discord bot. It is not deployed to Wispbyte.

## Engine

The Docker image installs the upstream [RVC-Project Retrieval-based-Voice-Conversion](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion) package and invokes its `rvc infer` CLI. The upstream project provides the conversion engine; this small FastAPI service provides authentication, model lookup, temporary WAV handling, and a stable JSON interface.

The bot host does not install PyTorch or run inference. Quoquendo sends the WAV produced by its existing TTS provider to this service, receives converted WAV bytes, and then plays those bytes in Discord.

## API contract

- `POST /convert`
- Authorization: `Bearer JULIETTE_RVC_API_KEY`
- JSON fields: `model`, `input_format: "wav"`, `audio_base64`, optional `model_download_url`, `model_download_format: "drive-folder"` or `"drive-file-zip"`
- Optional conversion fields: `pitch` (-24 to 24), `f0_method` (`pm` or `rmvpe`), `index_rate` (0 to 1), `rms_mix_rate` (0 to 1), and `protect` (0 to 0.5).
- JSON response: `audio_base64`, `model`, and `model_sha256`.

The request parameters map to the upstream CLI's pitch, F0, retrieval-index, RMS, and consonant-protection options. The API validates the WAV, serializes inference, enforces a timeout, and validates the returned WAV.

## Connect Quoquendo

Set these environment variables in the Discord bot runtime:

- `JULIETTE_RVC_BACKEND=rvc-project-api`
- `JULIETTE_RVC_URL=https://your-rvc-service.example` (base URL, without `/convert`)
- `JULIETTE_RVC_API_KEY=...`

For models listed in `rvc_models.json`, Quoquendo passes that model entry’s `download_url` and `archive_format` to the service automatically. The service supports shared Google Drive folders (`drive-folder`) and shared Google Drive ZIP files (`drive-file-zip`). A ZIP import extracts only `.pth` and `.index` files, rejects unsafe archive paths/symlinks, and enforces file-count and expanded-size limits. As a fallback, `JULIETTE_RVC_LIBRARY_URL` can point to a shared Drive folder; set `JULIETTE_RVC_LIBRARY_FORMAT=drive-folder` (default) or `drive-file-zip` to select its format.

The existing `rvc_stage.process_tts_audio()` selects the backend. The default remains `engine`, so current Engine users are not changed. No RVC conversion is enabled automatically; the bot's local model catalog and `rvc_enabled` setting remain required.

## Deploy

Use a persistent-volume Linux host. RVC inference needs substantially more disk, memory and CPU/GPU resources than the Wispbyte bot. Build this directory with Docker and mount persistent storage for the model cache and work directory.

Set `JULIETTE_RVC_API_KEY` to a long random secret. Keep the service behind HTTPS. Do not expose it without authentication. CPU inference may be slow.

The Docker image installs the upstream RVC package from its Git repository. That project is actively developed; verify its runtime dependencies and CLI flags on the target host before production use.

## Automatic Google Drive library

Set `JULIETTE_RVC_DRIVE_FOLDER_URL` on the inference service to the shared Google Drive folder containing your voice models. `GET /models` automatically refreshes that folder at most once per `RVC_LIBRARY_SYNC_SECONDS` (default 900 seconds); use `GET /models?refresh=true` to force a scan. The endpoint returns every discovered `.pth` checkpoint and its safely paired optional `.index`. Quoquendo reads this remote catalog when `JULIETTE_RVC_BACKEND=rvc-project-api`, so adding a new model to the shared folder no longer requires editing `rvc_models.json`. Model files are cached in persistent `RVC_MODEL_CACHE`; mount persistent storage there or the library will need to download again after a restart. Keep the Drive folder shared for link access. ZIP catalog imports remain supported for individually configured models, but the shared-folder scan is the recommended workflow.

## Safety

- Model files are untrusted inputs. Only use checkpoints from sources you trust and have permission to use.
- Downloads are capped by `RVC_MAX_DOWNLOAD_BYTES`.
- Model files remain in the persistent external cache.
- The service does not auto-enable a model in the Discord bot.
- Never commit API keys or other secrets to GitHub.
