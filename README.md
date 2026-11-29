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
