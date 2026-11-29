# Juliette TTS → RVC integration

## Flow

1. Quoquendo or the selected TTS provider generates a WAV from the user's text.
2. The bot passes those WAV bytes to `rvc_stage.process_tts_audio()`.
3. The stage checks that RVC is enabled and that the model is enabled in the local `rvc_models.json`.
4. The selected backend converts the WAV:
   - `engine` (default): existing Juliette-RVC-Engine, `POST /v1/rvc/convert`, multipart WAV and `X-API-Key`.
   - `rvc-project-api`: standalone API wrapping the upstream [RVC-Project Retrieval-based-Voice-Conversion](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion) CLI, `POST /convert`, JSON/base64 WAV and Bearer auth.
5. The bot plays the converted WAV in Discord.

The user's input remains text. WAV is only an internal intermediate result between TTS and RVC.

## Select the backend

Set `JULIETTE_RVC_BACKEND` in the bot runtime:

- `engine` (default): preserves the existing Engine adapter.
- `rvc-project-api`: calls the standalone RVC-Project API in `rvc-inference-api/`.

For either backend, set:

- `JULIETTE_RVC_URL`: HTTPS base URL of the selected service, without its route.
- `JULIETTE_RVC_API_KEY`: API key configured in that service.

Recommended setup: configure `JULIETTE_RVC_DRIVE_FOLDER_URL` on the standalone API with the shared Drive folder containing your voice library. The API automatically syncs it on `GET /models` at the configured interval (default 15 minutes), and supports `?refresh=true` for an immediate scan. Quoquendo fetches that live catalog whenever it lists available models, so new `.pth` files appear without editing `rvc_models.json`. Keep the API model cache on persistent storage. Individual ZIP imports remain available as a fallback.

Never commit API keys. Keep models disabled until the remote service has the matching checkpoint and a real conversion test succeeds.

## Conversion controls

The shared stage passes:
- `rvc_semitone_shift` → pitch shift (−24 to +24).
- `rvc_retrieval_blend` → retrieval index blend (0 to 1).
- `rvc_f0_method` → F0 extraction method.
- `rvc_rms_mix_rate` → RMS envelope mix.
- `rvc_unvoiced_protection` → consonant protection.

The standalone RVC-Project wrapper supports `pm` and `rmvpe` F0 methods and forwards the controls to the upstream CLI.

## Bot hook

The actual Discord Cog source is not stored in this repository. In the bot repository, import `rvc_stage` and call it once on every successful WAV return inside the common TTS synthesis method. This shared hook covers manual TTS and automatic channel reading when both use the same synthesis method.

```python
import rvc_stage

async def process_tts_audio(self, audio: bytes) -> bytes:
    return await rvc_stage.process_tts_audio(audio, self.config)
```

Then route each successful generated WAV through `await self.process_tts_audio(audio)` before returning it to Discord playback.

## Safety and fallback

- No RVC inference runs inside the Wispbyte bot process.
- The RVC stage is off by default.
- A missing/disabled local model is an explicit configuration error.
- With `rvc_fallback: true`, transient service failures return the original TTS WAV.
- With `rvc_fallback: false`, conversion errors are raised.
- Tests mock HTTP responses. They verify request/response handling, not real model inference or voice quality.
