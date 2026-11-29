"""Client for the public RVC ZERO Hugging Face Space.

The Space belongs to its maintainer, not to Juliette's account. It accepts
uploaded WAV/model files through its public Gradio queue API and runs RVC on
shared ZeroGPU hardware.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from rvc_adapter import RVCError

SPACE_ID = os.getenv("JULIETTE_RVC_HF_SPACE", "r3gm/rvc_zero")
MAX_MODEL_BYTES = int(os.getenv("JULIETTE_RVC_MAX_MODEL_BYTES", str(900 * 1024 * 1024)))


def _download_http(url: str, destination: Path) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"huggingface.co", "hf.co"}:
        raise RVCError("Model file URLs must use HTTPS on huggingface.co or hf.co")
    request = urllib.request.Request(url, headers={"User-Agent": "Juliette-RVC/1.0"})
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=90) as response, destination.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MODEL_BYTES:
                    raise RVCError("RVC model exceeds the configured download limit")
                out.write(chunk)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        destination.unlink(missing_ok=True)
        raise RVCError(f"Could not download the Hugging Face model: {exc}") from exc


def _download_drive(url: str, destination: Path) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"drive.google.com", "www.drive.google.com"}:
        raise RVCError("Google Drive model URLs must use drive.google.com over HTTPS")
    try:
        import gdown
        result = gdown.download(url=url, output=str(destination), quiet=True, fuzzy=True)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise RVCError(f"Google Drive model download failed: {exc}") from exc
    if not result or not destination.is_file():
        raise RVCError("Google Drive did not provide the model archive; check its sharing permissions")
    if destination.stat().st_size > MAX_MODEL_BYTES:
        destination.unlink(missing_ok=True)
        raise RVCError("RVC model exceeds the configured download limit")


def _hf_file_url(source_page: str, filename: str) -> str:
    parsed = urllib.parse.urlparse(source_page)
    if parsed.scheme != "https" or parsed.hostname not in {"huggingface.co", "www.huggingface.co"}:
        raise RVCError("The model source page is not a Hugging Face repository")
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) < 2:
        raise RVCError("The Hugging Face model source page is invalid")
    safe_parts = [urllib.parse.quote(part, safe="-_.") for part in filename.split("/")]
    return f"https://huggingface.co/{parts[0]}/{parts[1]}/resolve/main/" + "/".join(safe_parts)


def _model_cache_dir() -> Path:
    root = Path(os.getenv("JULIETTE_RVC_MODEL_CACHE", str(Path.home() / ".cache" / "juliette-rvc")))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _valid_archive(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            names = [name.lower() for name in archive.namelist() if not name.endswith("/")]
            return any(name.endswith(".pth") for name in names) and archive.testzip() is None
    except (OSError, zipfile.BadZipFile):
        return False


def _download_model_bundle(model_info: dict[str, Any]) -> Path:
    if not isinstance(model_info, dict):
        raise RVCError("The selected RVC model has no catalog metadata")
    model_id = str(model_info.get("id", "model"))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", model_id):
        raise RVCError("Invalid RVC model id")

    download_url = str(model_info.get("download_url", "")).strip()
    source_page = str(model_info.get("source_page", "")).strip()
    checkpoint_name = str(model_info.get("checkpoint_file", "")).strip()
    index_name = str(model_info.get("index_file", "")).strip()
    source_fingerprint = "|".join((download_url, source_page, checkpoint_name, index_name))
    if not source_fingerprint.strip("|"):
        raise RVCError("The selected model has no downloadable checkpoint source")
    digest = hashlib.sha256(source_fingerprint.encode("utf-8")).hexdigest()[:16]
    cache = _model_cache_dir()
    bundle = cache / f"{model_id}-{digest}.zip"
    if bundle.is_file() and _valid_archive(bundle):
        return bundle

    staging = cache / f".{model_id}-{digest}.staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        if download_url:
            parsed = urllib.parse.urlparse(download_url)
            downloaded = staging / ("model.zip" if model_info.get("archive_format") == "zip" else "model.bin")
            if parsed.hostname in {"drive.google.com", "www.drive.google.com"}:
                _download_drive(download_url, downloaded)
            else:
                _download_http(download_url, downloaded)
            if downloaded.suffix.lower() == ".zip" or model_info.get("archive_format") == "zip":
                if not _valid_archive(downloaded):
                    raise RVCError("The downloaded archive does not contain a valid .pth checkpoint")
                downloaded.replace(bundle)
                return bundle
            checkpoint = downloaded
        else:
            if not checkpoint_name:
                raise RVCError("The model catalog has no checkpoint filename")
            checkpoint = staging / Path(checkpoint_name).name
            _download_http(_hf_file_url(source_page, checkpoint_name), checkpoint)

        if checkpoint.stat().st_size < 1024 * 1024:
            raise RVCError("The downloaded .pth checkpoint is unexpectedly small")
        with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.write(checkpoint, arcname=checkpoint.name)
            if index_name:
                index = staging / Path(index_name).name
                _download_http(_hf_file_url(source_page, index_name), index)
                if index.stat().st_size == 0:
                    raise RVCError("The downloaded RVC index is empty")
                archive.write(index, arcname=index.name)
        if not _valid_archive(bundle):
            raise RVCError("Could not package the selected RVC model")
        return bundle
    except Exception:
        bundle.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _call_space(audio_path: Path, model_path: Path, *, pitch: int,
                f0_method: str, index_rate: float, rms_mix_rate: float,
                protect: float, timeout: float) -> Any:
    try:
        from gradio_client import Client, handle_file
    except ImportError as exc:
        raise RVCError("Install gradio_client to use the external Hugging Face RVC Space") from exc

    token = os.getenv("JULIETTE_HF_TOKEN", "").strip() or None
    try:
        client = Client(
            SPACE_ID, token=token, max_workers=1, verbose=False,
            httpx_kwargs={"timeout": timeout},
        )
        return client.predict(
            audio_files=[handle_file(str(audio_path))],
            file_m=handle_file(str(model_path)),
            pitch_alg=f0_method,
            pitch_lvl=int(pitch),
            file_index=None,
            index_inf=float(index_rate),
            r_m_f=3,
            e_r=float(rms_mix_rate),
            c_b_p=float(protect),
            active_noise_reduce=False,
            audio_effects=False,
            type_output="wav",
            steps=1,
            api_name="/run",
        )
    except Exception as exc:
        raise RVCError(f"External RVC ZERO Space failed: {exc}") from exc


def _first_output_path(result: Any) -> Path:
    if isinstance(result, (list, tuple)):
        if not result:
            raise RVCError("RVC ZERO returned no converted audio")
        return _first_output_path(result[0])
    if isinstance(result, dict):
        for key in ("path", "name"):
            if result.get(key):
                return Path(str(result[key]))
    if hasattr(result, "path") and getattr(result, "path"):
        return Path(str(result.path))
    if isinstance(result, (str, os.PathLike)):
        return Path(result)
    raise RVCError("RVC ZERO returned an unsupported audio result")


def convert_wav(
    wav: bytes,
    model: str,
    *,
    model_info: dict[str, Any] | None = None,
    timeout: float = 300.0,
    semitone_shift: int = 0,
    retrieval_blend: float = 0.75,
    f0_method: str | None = None,
    rms_mix_rate: float = 0.25,
    unvoiced_protection: float = 0.33,
) -> bytes:
    if not isinstance(wav, bytes) or len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise ValueError("input must be a complete WAV file")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must not be empty")
    if not -24 <= int(semitone_shift) <= 24:
        raise ValueError("semitone_shift must be between -24 and 24")
    if not 0.0 <= float(retrieval_blend) <= 1.0:
        raise ValueError("retrieval_blend must be between 0 and 1")
    if not 0.0 <= float(rms_mix_rate) <= 1.0 or not 0.0 <= float(unvoiced_protection) <= 0.5:
        raise ValueError("RVC controls are outside their supported ranges")
    if model_info is None or str(model_info.get("id", "")) != model:
        raise RVCError("The selected model metadata is missing or does not match")

    pitch_alg = (f0_method or "rmvpe").lower()
    if pitch_alg == "rmvpe":
        pitch_alg = "rmvpe+"
    if pitch_alg not in {"pm", "harvest", "crepe", "rmvpe", "rmvpe+"}:
        raise ValueError("Unsupported F0 method for RVC ZERO")

    model_path = _download_model_bundle(model_info)
    with tempfile.TemporaryDirectory(prefix="juliette-rvc-zero-") as tmp:
        work = Path(tmp)
        audio_path = work / "tts-input.wav"
        audio_path.write_bytes(wav)
        result = _call_space(
            audio_path, model_path,
            pitch=int(semitone_shift),
            f0_method=pitch_alg,
            index_rate=float(retrieval_blend),
            rms_mix_rate=float(rms_mix_rate),
            protect=float(unvoiced_protection),
        )
        output_path = _first_output_path(result)
        if not output_path.is_file():
            raise RVCError("RVC ZERO completed without returning a downloadable WAV")
        converted = output_path.read_bytes()

    if len(converted) < 44 or converted[:4] != b"RIFF" or converted[8:12] != b"WAVE":
        raise RVCError("RVC ZERO returned an invalid WAV file")
    return converted
