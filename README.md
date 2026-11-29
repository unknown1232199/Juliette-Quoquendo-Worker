# Juliette Quoquendo Worker

A small, headless JSON-lines worker that uses the pure-Rust `quoquendo`
library to generate WAV audio for Juliette. It does not use the desktop GUI,
ALSA, or Wine.

## Important voice-data note

This repository does not contain Loquendo voice recordings or installer
payloads. Quoquendo needs a complete LTTS7 data tree supplied separately.
Only use voice data you are legally entitled to use. Do not add proprietary
voice installers, recordings, or extracted voice data to this repository.

## Build

The GitHub Actions workflow builds a Linux x86_64 release binary and uploads
it as an artifact. You can also build locally:

```sh
cargo build --manifest-path worker/Cargo.toml --release
```

The worker source is in `worker/src/main.rs`.

## Protocol

The worker reads one JSON request per line from stdin and writes one JSON
response per line to stdout:

```json
{"data_dir":"/path/to/LTTS7/data","voice":"Jorge","text":"Hola, ¿cómo estás?"}
```

A successful response contains `ok: true` and a Base64-encoded WAV in
`wav_base64`. An error response contains `ok: false` and an `error`
message. The worker stays alive and accepts multiple requests.

## Python adapter

Copy `adapter.py` alongside the bot code. Set:

- `QUOQUENDO_WORKER`: absolute path to the compiled worker binary.
- `QUOQUENDO_DATA`: absolute path to the LTTS7 `data` directory.

Example:

```python
from adapter import synthesize

wav_bytes = synthesize("Hola desde Juliette", voice="Jorge")
```

The adapter uses only Python's standard library. It returns WAV bytes; the
Discord Cog can wrap them in `discord.FFmpegPCMAudio` or attach the WAV.

## Tests

```sh
python -m unittest discover -s tests -v
```

The adapter test suite uses a mocked worker response. It checks the protocol
and WAV container validation, not the actual TTS engine or voice files.

## Wispbyte deployment status

Nothing in this repository deploys itself to Wispbyte. Before deployment,
confirm the host architecture and glibc compatibility with the GitHub Actions
binary, upload the artifact, and test the worker with legally obtained voice
data. The current Wispbyte bot and its startup configuration are not changed
by this project.

## External Hugging Face RVC backend

The worker can use the public [RVC ZERO Space](https://huggingface.co/spaces/r3gm/rvc_zero)
without creating or modifying a Space under Juliette's Hugging Face account.

The default backend is `hf-rvc-zero`; set `JULIETTE_RVC_BACKEND=engine` or\n`rvc-project-api` only when you intentionally want to use one of the other\nservices. The adapter uploads the TTS WAV and
the selected model bundle to the Space's public Gradio `/run` queue endpoint.
It supports the existing catalog's Google Drive ZIP source and Hugging Face
checkpoint/index sources. The model archive is cached locally in
`JULIETTE_RVC_MODEL_CACHE` (default: `~/.cache/juliette-rvc`).

Optional settings:

- `JULIETTE_HF_TOKEN`: a Hugging Face access token. Without it, the public
  Space can still be called anonymously, subject to the stricter shared quota.
- `JULIETTE_RVC_HF_SPACE`: override the Space ID; default is `r3gm/rvc_zero`.
- `JULIETTE_RVC_MAX_MODEL_BYTES`: model download cap; default 900 MiB.

The Space uses shared ZeroGPU. It is not an always-on dedicated API: free
accounts have a small daily GPU allowance and requests may queue or fail when
the quota is exhausted. The external Space can change, pause, or disappear;
this backend does not guarantee continuous availability. The existing local
model catalog still controls which voices are enabled. Do not enable a model
until its source is verified and a real conversion test succeeds.

The adapter maps pitch, F0 method, index influence, envelope ratio, and
consonant protection to the controls exposed by RVC ZERO. It intentionally
does not enable denoising or reverb, so the returned voice remains suitable
for Discord TTS.


## Automatic Google Drive model discovery

The Drive catalog scanner recursively lists a public folder through the
official Google Drive v3 API, follows every `nextPageToken`, and discovers
ZIP model bundles in nested folders. It does not use `gdown.download_folder`
for enumeration because that method has a known 50-item limitation.

Set `JULIETTE_GOOGLE_DRIVE_API_KEY` to a Google API key with the Google Drive
API enabled, then run:

```sh
python rvc_drive_catalog_sync.py
```

The default folder is the Juliette TTS library. The scanner adds newly found
ZIPs to `rvc_models.json` with `enabled: false` and a `discovery_status`
of `discovered`. Discovery is not validation: files must still be downloaded,
checked for a usable RVC checkpoint/index, and tested through a real conversion
before they can be enabled. Existing manually curated entries are preserved.

Google Drive's public-folder listing API requires an API key. The scanner
intentionally fails clearly when the key is missing; it does not silently
fall back to incomplete or unofficial HTML scraping. This scanner is a
standalone command at this stage; it is not yet wired to a periodic scheduler
or deployed to Wispbyte.


## Optional native Loquendo 6.9 (Dave)

This is an additional provider, separate from the LTTS7/Quoquendo worker.
It uses the upstream `loqdave` Linux x86_64 executable, which contains one
built-in English voice (Dave). It does not use `.vcf` files and does not
replace the Quoquendo worker or RVC stage.

Install the pinned upstream binary:

```sh
sh scripts/install_loqdave.sh
```

The installer downloads release `2026.11.01` from
[`wagwan-piffting-blud/ENDEC_Dave`](https://github.com/wagwan-piffting-blud/ENDEC_Dave/releases/tag/2026.11.01)
to `bin/loqdave`. It requires an x86_64 Linux host and `curl` or `wget`.
The binary is not committed to this repository; it is downloaded at deployment
time. Set `LOQ_DAVE_BIN` if it is installed elsewhere.

Python usage:

```python
from loqdave_adapter import synthesize

wav_bytes = synthesize("Hello from Juliette")
```

The adapter writes UTF-8 text to a temporary file (to avoid shell/argv
encoding issues), invokes Dave at 16 kHz, validates the resulting WAV, and
returns its bytes. Dave is an English voice; it is not a Spanish voice pack.
Select it through the existing adapter interface by setting
`QUOQUENDO_ENGINE=loqdave`. The adapter then exposes only `Dave` from its
`voices()` function and routes `synthesize()` to the LoqDave executable. Leave
this variable unset (or set it to `quoquendo`) to retain the LTTS7 worker.
This changes the engine behind the existing Loquendo provider; it does not
change the separate RVC post-processing stage. The adapter's unit tests mock
the binary; they do not prove that the upstream executable runs on a
particular Wispbyte node.


## Hosted LoqDave HTTP API

The repository includes an OpenAI-compatible HTTP wrapper for using Dave
from a separate Discord bot process. Build and run the included Docker image
on an x86_64 Linux container host:

```sh
docker build -f Dockerfile.loqdave -t juliette-loqdave .
docker run --rm -p 8000:8000 \
  -e JULIETTE_TTS_API_KEY='replace-with-a-long-random-secret' \
  juliette-loqdave
```

Set the bot's Loquendo provider base URL to the deployed service URL and its
Bearer/API key to the same `JULIETTE_TTS_API_KEY`. The API exposes
`GET /v1/models` (returns the single `Dave` model) and
`POST /v1/audio/speech` (accepts `model`, `voice`, and `input`, returns
WAV bytes). Both endpoints require Bearer authentication. `GET /health`
is an unauthenticated liveness check and does not generate audio.

This creates a deployable service; it does not publish a live endpoint by
itself. A container host and its deployment credentials are still required.

## Runtime performance

The Python adapter keeps one Quoquendo worker process alive and serializes access
through a lock, avoiding a fresh OS process for every Discord TTS request. The
Rust worker caches the last loaded voice/data pair for its lifetime, so repeated
requests using the same voice do not reload the LTTS7 voice files. Switching the
voice or data directory refreshes that cache. The worker is stopped cleanly when
the Python process exits and is restarted if its pipe closes unexpectedly.

Set `QUOQUENDO_TIMEOUT` to adjust the per-request worker response timeout in
seconds (default: 90). Set `QUOQUENDO_TIMEOUT=120` for especially long texts or
slower hosts. Requests are serialized intentionally to keep memory use bounded
on small shared hosting plans; this does not make synthesis itself faster than
the underlying engine, but removes repeated process and voice initialization.


## Optional remote VoiceStudio provider

VoiceStudio can be used as an additional HTTP TTS provider without installing
its large model stack inside this worker. The worker only calls a separately
running VoiceStudio server; it does not start, download, or host VoiceStudio.

Select it through the existing adapter interface:

```sh
QUOQUENDO_ENGINE=voicestudio
VOICESTUDIO_BASE_URL=https://your-voicestudio-host
VOICESTUDIO_API_KEY=your-bearer-token
VOICESTUDIO_MODEL=tts-1
VOICESTUDIO_VOICE=default
```

The provider uses VoiceStudio's OpenAI-compatible `POST /v1/audio/speech`
route with `response_format=wav`. Voice discovery uses
`GET /v1/audio/voices`; `voices()` returns the profile IDs (or names)
reported by that endpoint. Set `VOICESTUDIO_MODEL` to an installed engine ID
such as `omnivoice` when you want to pin a specific engine; `tts-1` uses
the active VoiceStudio engine. Set `VOICESTUDIO_VOICE` to a saved voice ID,
profile name, or supported preset.

Optional settings:

- `VOICESTUDIO_TIMEOUT`: request timeout in seconds (default 90).
- `OMNIVOICE_API_KEY`: fallback bearer key if `VOICESTUDIO_API_KEY` is unset.
- `VOICESTUDIO_ALLOW_INSECURE_HTTP=1`: explicit opt-in for a remote HTTP
  endpoint. HTTPS is required by default for non-loopback hosts.

The adapter validates the returned WAV and does not change the existing
Quoquendo, LoqDave, or RVC implementations. It does not install or host
VoiceStudio. The server must be deployed separately and have the selected
engine and voice available. The tests mock HTTP responses; they verify the
client contract and WAV handling, not a live VoiceStudio installation or
real synthesis quality.
