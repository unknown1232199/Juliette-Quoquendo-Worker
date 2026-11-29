"""Client for the standalone API that runs the upstream RVC-Project CLI.

This keeps PyTorch/RVC dependencies off the Discord bot host. The API must be
deployed separately with persistent model storage and HTTPS.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from rvc_adapter import RVCError


def convert_wav(
    wav: bytes,
    model: str,
    *,
    endpoint: str | None = None,
    timeout: float = 240.0,
    semitone_shift: int = 0,
    retrieval_blend: float = 0.0,
    f0_method: str | None = None,
    rms_mix_rate: float = 0.25,
    unvoiced_protection: float = 0.33,
    model_download_url: str | None = None,
    model_download_format: str | None = None,
) -> bytes:
    if not isinstance(wav, bytes) or len(wav) < 44:
        raise ValueError("wav must contain a complete WAV file")
    if not wav.startswith(b"RIFF") or wav[8:12] != b"WAVE":
        raise ValueError("input must be a WAV file")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must not be empty")
    if not -24 <= int(semitone_shift) <= 24:
        raise ValueError("semitone_shift must be between -24 and 24")
    if not 0.0 <= float(retrieval_blend) <= 1.0:
        raise ValueError("retrieval_blend must be between 0 and 1")
    if f0_method is not None and f0_method not in {"pm", "rmvpe"}:
        raise ValueError("RVC-Project API supports pm or rmvpe")
    if not 0.0 <= float(rms_mix_rate) <= 1.0:
        raise ValueError("rms_mix_rate must be between 0 and 1")
    if not 0.0 <= float(unvoiced_protection) <= 0.5:
        raise ValueError("unvoiced_protection must be between 0 and 0.5")

    base_url = (endpoint or os.environ.get("JULIETTE_RVC_URL", "")).strip().rstrip("/")
    api_key = os.environ.get("JULIETTE_RVC_API_KEY", "").strip()
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise RVCError("RVC API endpoint must use HTTPS")
    if not api_key:
        raise RVCError("JULIETTE_RVC_API_KEY is not configured")

    payload = {
        "model": model,
        "input_format": "wav",
        "audio_base64": base64.b64encode(wav).decode("ascii"),
        "pitch": int(semitone_shift),
        "f0_method": f0_method or "rmvpe",
        "index_rate": float(retrieval_blend),
        "rms_mix_rate": float(rms_mix_rate),
        "protect": float(unvoiced_protection),
    }
    library_url = (model_download_url or os.environ.get("JULIETTE_RVC_LIBRARY_URL", "")).strip()
    if library_url:
        payload["model_download_url"] = library_url
        payload["model_download_format"] = (
            model_download_format
            or os.environ.get("JULIETTE_RVC_LIBRARY_FORMAT", "drive-folder")
        )

    request = urllib.request.Request(
        base_url + "/convert",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise RVCError(f"RVC API returned HTTP {response.status}")
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", errors="replace").strip()
        raise RVCError(f"RVC API returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RVCError(f"could not reach RVC API: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RVCError("RVC API request timed out") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RVCError("RVC API returned invalid JSON") from exc

    try:
        converted = base64.b64decode(result["audio_base64"], validate=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise RVCError("RVC API response has no valid audio_base64") from exc
    if len(converted) < 44 or converted[:4] != b"RIFF" or converted[8:12] != b"WAVE":
        raise RVCError("RVC API did not return a valid WAV")
    return converted



def list_remote_models(*, refresh: bool = False, timeout: float = 30.0) -> list[dict]:
    """Return the RVC API's cached Drive library catalog."""
    base_url = os.environ.get("JULIETTE_RVC_URL", "").strip().rstrip("/")
    api_key = os.environ.get("JULIETTE_RVC_API_KEY", "").strip()
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme != "https" or not parsed.netloc or not api_key:
        return []
    query = "?refresh=true" if refresh else ""
    request = urllib.request.Request(
        base_url + "/models" + query,
        headers={"Accept": "application/json", "Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
        models = result.get("models", [])
        return [item for item in models if isinstance(item, dict) and item.get("id")]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
            UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return []
