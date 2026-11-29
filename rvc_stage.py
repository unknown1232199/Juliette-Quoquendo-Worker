"""Async post-processing stage for generated TTS audio.

The Discord bot stays lightweight. Select either the existing Engine API or
the separate RVC-Project inference API through JULIETTE_RVC_BACKEND.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from rvc_adapter import RVCError, convert_wav
from rvc_project_adapter import convert_wav as convert_with_rvc_project, list_remote_models

MAX_AUDIO = 12 * 1024 * 1024
CATALOG_PATH = Path(__file__).with_name("rvc_models.json")


def load_catalog() -> dict:
    try:
        data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"models": []}
    return data if isinstance(data, dict) else {"models": []}


def available_models() -> list[dict]:
    if selected_backend() == "rvc-project-api":
        remote = list_remote_models()
        if remote:
            return [{**item, "enabled": True, "source": "google-drive"} for item in remote]
    models = load_catalog().get("models", [])
    if not isinstance(models, list):
        return []
    return [
        item for item in models
        if isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and item.get("id")
    ]


def get_model(model_id: str) -> dict | None:
    return next((item for item in available_models()
                 if item["id"] == model_id and item.get("enabled") is True), None)


def model_exists(model_id: str) -> bool:
    return get_model(model_id) is not None


def selected_backend() -> str:
    return os.getenv("JULIETTE_RVC_BACKEND", "engine").strip().lower()


def service_configured() -> bool:
    return bool(
        os.getenv("JULIETTE_RVC_URL", "").strip().startswith("https://")
        and os.getenv("JULIETTE_RVC_API_KEY", "").strip()
        and selected_backend() in {"engine", "rvc-project-api"}
    )


async def process_tts_audio(audio: bytes, config: dict) -> bytes:
    """Apply RVC only when enabled and an enabled model is selected."""
    if not isinstance(config, dict) or not config.get("rvc_enabled", False):
        return audio

    model_id = str(config.get("rvc_model", "")).strip()
    if not model_id:
        return audio
    if get_model(model_id) is None:
        raise RVCError(f"RVC model is missing or disabled: {model_id}")
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        if config.get("rvc_fallback", False):
            return audio
        raise RVCError("RVC only accepts WAV audio from the TTS provider")
    if len(audio) > MAX_AUDIO:
        if config.get("rvc_fallback", False):
            return audio
        raise RVCError("TTS WAV exceeds the 12 MB RVC limit")

    options = {
        "semitone_shift": int(config.get("rvc_semitone_shift", 0)),
        "retrieval_blend": float(config.get("rvc_retrieval_blend", 0.0)),
        "f0_method": (str(config["rvc_f0_method"]) if config.get("rvc_f0_method") else None),
        "rms_mix_rate": float(config.get("rvc_rms_mix_rate", 0.25)),
        "unvoiced_protection": float(config.get("rvc_unvoiced_protection", 0.33)),
    }

    try:
        backend = selected_backend()
        if backend == "engine":
            converter = convert_wav
        elif backend == "rvc-project-api":
            converter = convert_with_rvc_project
            model_info = get_model(model_id) or {}
            options["model_download_url"] = model_info.get("download_url")
            archive_format = model_info.get("archive_format")
            if archive_format == "zip":
                options["model_download_format"] = "drive-file-zip"
            elif model_info.get("download_url"):
                options["model_download_format"] = "drive-folder"
        else:
            raise RVCError(f"Unsupported JULIETTE_RVC_BACKEND: {backend}")

        converted = await asyncio.to_thread(converter, audio, model_id, **options)
        if len(converted) > MAX_AUDIO:
            raise RVCError("Converted WAV exceeds the 12 MB limit")
        return converted
    except Exception:
        if config.get("rvc_fallback", False):
            return audio
        raise
