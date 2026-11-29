"""Optional HTTP client for a remote VoiceStudio speech server.

This module does not install or host VoiceStudio. It only calls an existing
VoiceStudio API and returns validated WAV bytes to the Quoquendo adapter.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class VoiceStudioError(RuntimeError):
    pass


def _config() -> tuple[str, str, float]:
    base = os.getenv("VOICESTUDIO_BASE_URL", "http://127.0.0.1:3900").strip().rstrip("/")
    if not base:
        raise VoiceStudioError("VOICESTUDIO_BASE_URL is empty")
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise VoiceStudioError("VOICESTUDIO_BASE_URL must be an absolute HTTP(S) URL")
    host = (parsed.hostname or "").lower()
    local = host in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not local and os.getenv("VOICESTUDIO_ALLOW_INSECURE_HTTP", "").lower() not in {"1", "true", "yes"}:
        raise VoiceStudioError("Remote VoiceStudio URLs must use HTTPS")
    key = os.getenv("VOICESTUDIO_API_KEY", "").strip() or os.getenv("OMNIVOICE_API_KEY", "").strip()
    timeout = max(5.0, float(os.getenv("VOICESTUDIO_TIMEOUT", "90")))
    return base, key, timeout


def _endpoint(base: str, path: str) -> str:
    if base.endswith("/v1"):
        return base + path
    return base + "/v1" + path


def _request(path: str, *, payload: dict | None = None, accept: str = "application/json") -> tuple[bytes, str]:
    base, key, timeout = _config()
    headers = {"Accept": accept}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(_endpoint(base, path), data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(4096).decode("utf-8", "replace")
        except Exception:
            detail = str(exc)
        raise VoiceStudioError(f"VoiceStudio HTTP {exc.code}: {detail[:1000]}") from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
        raise VoiceStudioError(f"VoiceStudio connection failed: {exc}") from exc


def voices() -> list[str]:
    raw, _ = _request("/audio/voices")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VoiceStudioError("VoiceStudio returned invalid voice-list JSON") from exc
    entries = result.get("data", result.get("voices", [])) if isinstance(result, dict) else result
    if not isinstance(entries, list):
        raise VoiceStudioError("VoiceStudio voice list has an unexpected format")
    names: dict[str, str] = {}
    for item in entries:
        if isinstance(item, str) and item.strip():
            names[item.strip().casefold()] = item.strip()
        elif isinstance(item, dict):
            for value in (item.get("voice_id"), item.get("id"), item.get("name")):
                if isinstance(value, str) and value.strip():
                    names[value.strip().casefold()] = value.strip()
    return sorted(names.values(), key=str.casefold)


def models() -> list[str]:
    raw, _ = _request("/models")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VoiceStudioError("VoiceStudio returned invalid model-list JSON") from exc
    entries = result.get("data", []) if isinstance(result, dict) else []
    return sorted({
        item["id"].strip()
        for item in entries
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
    }, key=str.casefold)


def synthesize(text: str, voice: str | None = None, model: str | None = None) -> bytes:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must not be empty")
    if len(text) > 4000:
        raise ValueError("text exceeds the 4000-character limit")
    selected_voice = (voice or os.getenv("VOICESTUDIO_VOICE", "default")).strip() or "default"
    selected_model = (model or os.getenv("VOICESTUDIO_MODEL", "tts-1")).strip() or "tts-1"
    raw, content_type = _request("/audio/speech", payload={
        "model": selected_model,
        "voice": selected_voice,
        "input": text,
        "response_format": "wav",
    }, accept="audio/wav")
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise VoiceStudioError(f"VoiceStudio did not return a valid WAV file (Content-Type: {content_type or 'unknown'})")
    return raw
