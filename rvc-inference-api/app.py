from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import wave
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

import gdown
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

APP_DIR = Path(__file__).resolve().parent
CACHE_DIR = Path(os.getenv("RVC_MODEL_CACHE", str(APP_DIR / "models"))).resolve()
WORK_DIR = Path(os.getenv("RVC_WORK_DIR", str(APP_DIR / "work"))).resolve()
API_KEY = os.getenv("JULIETTE_RVC_API_KEY", "").strip()
RVC_BIN = os.getenv("RVC_BIN", "rvc")
MAX_AUDIO = 12 * 1024 * 1024
MAX_MODEL_DOWNLOAD = int(os.getenv("RVC_MAX_DOWNLOAD_BYTES", str(3 * 1024**3)))
MAX_ARCHIVE_FILES = int(os.getenv("RVC_MAX_ARCHIVE_FILES", "500"))
DRIVE_FOLDER_URL = os.getenv("JULIETTE_RVC_DRIVE_FOLDER_URL", "").strip()
LIBRARY_DIR = CACHE_DIR / "library"
LIBRARY_SYNC_SECONDS = max(60, int(os.getenv("RVC_LIBRARY_SYNC_SECONDS", "900")))
_last_library_sync = 0.0
DOWNLOAD_LOCK = threading.Lock()
INFER_LOCK = threading.Lock()

app = FastAPI(title="Juliette RVC Inference API", version="0.3.0")


class ConvertRequest(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    input_format: str = "wav"
    audio_base64: str
    model_download_url: str | None = None
    model_download_format: str = "drive-folder"
    pitch: int = Field(default=0, ge=-24, le=24)
    f0_method: str = Field(default="rmvpe", pattern="^(pm|rmvpe)$")
    index_rate: float = Field(default=0.75, ge=0.0, le=1.0)
    rms_mix_rate: float = Field(default=0.25, ge=0.0, le=1.0)
    protect: float = Field(default=0.33, ge=0.0, le=0.5)


def authorize(value: str | None) -> None:
    if not API_KEY or value != f"Bearer {API_KEY}":
        raise HTTPException(status_code=401, detail="Missing or invalid API key")


def model_cache_dir(model_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", model_id):
        raise HTTPException(status_code=400, detail="Invalid model id")
    return CACHE_DIR / model_id


def validate_drive_url(url: str, kind: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"drive.google.com", "www.drive.google.com"}:
        raise HTTPException(status_code=400, detail="Only shared Google Drive HTTPS links are accepted")
    if kind == "drive-folder" and "/folders/" not in parsed.path:
        raise HTTPException(status_code=400, detail="Expected a shared Google Drive folder URL")
    if kind == "drive-file-zip" and "/file/d/" not in parsed.path and "id" not in parsed.query:
        raise HTTPException(status_code=400, detail="Expected a shared Google Drive file URL")
    return url


def list_models() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if not CACHE_DIR.exists():
        return found
    roots = [LIBRARY_DIR] if LIBRARY_DIR.exists() else []
    roots.extend(p for p in CACHE_DIR.iterdir() if p.is_dir() and p != LIBRARY_DIR and not p.name.endswith(".staging"))
    checkpoints = sorted(checkpoint for root in roots for checkpoint in root.rglob("*.pth"))
    for checkpoint in checkpoints:
        if not checkpoint.is_file() or checkpoint.stat().st_size <= 1024 * 1024:
            continue
        indexes = sorted(checkpoint.parent.glob("*.index"))
        paired = [
            p for p in indexes
            if p.stem.casefold() in {
                checkpoint.stem.casefold(), checkpoint.stem.casefold() + "_added"
            }
        ]
        index = paired[0] if len(paired) == 1 else indexes[0] if len(indexes) == 1 else None
        relative = checkpoint.relative_to(LIBRARY_DIR) if LIBRARY_DIR in checkpoint.parents else checkpoint.relative_to(CACHE_DIR)
        model_id = re.sub(r"[^a-zA-Z0-9_-]", "-", checkpoint.stem).strip("-")[:128] or "rvc-model"
        found.append({
            "id": model_id,
            "name": checkpoint.stem,
            "checkpoint": checkpoint.name,
            "index": index.name if index else None,
            "size_bytes": checkpoint.stat().st_size,
        })
    return found


def locate_model(model_id: str) -> tuple[Path, Path | None]:
    root = model_cache_dir(model_id)
    library_matches = [p for p in LIBRARY_DIR.rglob("*.pth") if p.is_file() and re.sub(r"[^a-z0-9]", "-", p.stem.lower()).strip("-")[:128] == model_id] if LIBRARY_DIR.exists() else []
    checkpoints = library_matches or ([p for p in root.rglob("*.pth") if p.is_file()] if root.exists() else [])
    if not checkpoints:
        raise HTTPException(status_code=404, detail="No .pth checkpoint found for this model in its downloaded cache")
    normalized = re.sub(r"[^a-z0-9]", "", model_id.lower())
    matches = [
        p for p in checkpoints
        if normalized in re.sub(r"[^a-z0-9]", "", p.stem.lower())
    ]
    if len(matches) == 1:
        checkpoint = matches[0]
    elif len(checkpoints) == 1:
        checkpoint = checkpoints[0]
    else:
        raise HTTPException(status_code=409, detail=f"Model selection is ambiguous: {len(checkpoints)} checkpoints found")
    indexes = list(checkpoint.parent.glob("*.index"))
    index = indexes[0] if len(indexes) == 1 else None
    if len(indexes) > 1:
        named = [
            p for p in indexes
            if p.stem.casefold() in {
                checkpoint.stem.casefold(), checkpoint.stem.casefold() + "_added"
            }
        ]
        if len(named) == 1:
            index = named[0]
        else:
            raise HTTPException(status_code=409, detail="Multiple .index files found; cannot pair them safely")
    if checkpoint.stat().st_size <= 1024 * 1024:
        raise HTTPException(status_code=422, detail="Checkpoint is unexpectedly small; refusing to load it")
    if index and index.stat().st_size == 0:
        raise HTTPException(status_code=422, detail="Index file is empty")
    return checkpoint, index


def validate_model_files(root: Path) -> None:
    checkpoints = [p for p in root.rglob("*.pth") if p.is_file()]
    if not checkpoints:
        raise HTTPException(status_code=422, detail="Drive source contains no .pth checkpoint")
    if any(p.stat().st_size <= 1024 * 1024 for p in checkpoints):
        raise HTTPException(status_code=422, detail="A checkpoint is unexpectedly small; refusing to cache it")
    for checkpoint in checkpoints:
        indexes = list(checkpoint.parent.glob("*.index"))
        if len(indexes) > 1:
            named = [
                p for p in indexes
                if p.stem.casefold() in {
                    checkpoint.stem.casefold(), checkpoint.stem.casefold() + "_added"
                }
            ]
            if len(named) != 1:
                raise HTTPException(status_code=409, detail=f"Cannot safely pair index files for {checkpoint.name}")


def download_library(url: str, model_id: str, kind: str) -> None:
    validate_drive_url(url, kind)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    destination = model_cache_dir(model_id)
    with DOWNLOAD_LOCK:
        if destination.exists() and any(destination.rglob("*.pth")):
            return
        staging = CACHE_DIR / (model_id + ".staging")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        try:
            if kind == "drive-folder":
                result = gdown.download_folder(
                    url=url, output=str(staging), quiet=True,
                    use_cookies=False, remaining_ok=True,
                )
                if not result:
                    raise HTTPException(
                        status_code=502,
                        detail="Google Drive folder download failed; check link sharing and quota",
                    )
            elif kind == "drive-file-zip":
                archive = staging / "model.zip"
                result = gdown.download(url=url, output=str(archive), quiet=True, fuzzy=True)
                if not result or not archive.is_file():
                    raise HTTPException(
                        status_code=502,
                        detail="Google Drive model archive download failed; check sharing and quota",
                    )
                if archive.stat().st_size > MAX_MODEL_DOWNLOAD:
                    raise HTTPException(status_code=413, detail="Model archive exceeds configured download limit")
                extract_dir = staging / "extracted"
                extract_dir.mkdir()
                with zipfile.ZipFile(archive) as zf:
                    members = zf.infolist()
                    if len(members) > MAX_ARCHIVE_FILES:
                        raise HTTPException(status_code=413, detail="Model archive contains too many files")
                    if sum(item.file_size for item in members) > MAX_MODEL_DOWNLOAD:
                        raise HTTPException(status_code=413, detail="Expanded model archive exceeds configured size limit")
                    for item in members:
                        if item.is_dir():
                            continue
                        member = PurePosixPath(item.filename)
                        mode = item.external_attr >> 16
                        if member.is_absolute() or ".." in member.parts or stat.S_ISLNK(mode):
                            raise HTTPException(status_code=400, detail="Unsafe path or symlink in model archive")
                        if member.suffix.lower() not in {".pth", ".index"}:
                            continue
                        target = extract_dir.joinpath(*member.parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(item) as source, target.open("wb") as output:
                            shutil.copyfileobj(source, output)
                archive.unlink(missing_ok=True)
                extract_dir.replace(staging / "archive")
            else:
                raise HTTPException(status_code=400, detail="Unsupported Drive source format")

            total = sum(p.stat().st_size for p in staging.rglob("*") if p.is_file())
            if total > MAX_MODEL_DOWNLOAD:
                raise HTTPException(status_code=413, detail="Downloaded model library exceeds configured size limit")
            validate_model_files(staging)
            shutil.rmtree(destination, ignore_errors=True)
            staging.replace(destination)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise



def sync_drive_library(force: bool = False) -> None:
    global _last_library_sync
    import time

    if not DRIVE_FOLDER_URL:
        return
    now = time.time()
    if not force and now - _last_library_sync < LIBRARY_SYNC_SECONDS:
        return
    with DOWNLOAD_LOCK:
        now = time.time()
        if not force and now - _last_library_sync < LIBRARY_SYNC_SECONDS:
            return
        validate_drive_url(DRIVE_FOLDER_URL, "drive-folder")
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        staging = CACHE_DIR / "library.staging"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        try:
            result = gdown.download_folder(
                url=DRIVE_FOLDER_URL, output=str(staging), quiet=True,
                use_cookies=False, remaining_ok=True,
            )
            if not result:
                raise HTTPException(status_code=502, detail="Google Drive library sync failed; verify folder sharing and quota")
            checkpoints = [p for p in staging.rglob("*.pth") if p.is_file()]
            if any(p.stat().st_size <= 1024 * 1024 for p in checkpoints):
                raise HTTPException(status_code=422, detail="Library contains an invalid or incomplete .pth file")
            if not checkpoints:
                raise HTTPException(status_code=422, detail="No .pth checkpoints found in the shared Drive folder")
            for checkpoint in checkpoints:
                indexes = list(checkpoint.parent.glob("*.index"))
                if len(indexes) > 1:
                    named = [p for p in indexes if p.stem.casefold() in {checkpoint.stem.casefold(), checkpoint.stem.casefold() + "_added"}]
                    if len(named) != 1:
                        raise HTTPException(status_code=409, detail=f"Cannot safely pair indexes for {checkpoint.name}")
            previous = CACHE_DIR / "library.previous"
            shutil.rmtree(previous, ignore_errors=True)
            if LIBRARY_DIR.exists():
                LIBRARY_DIR.replace(previous)
            staging.replace(LIBRARY_DIR)
            shutil.rmtree(previous, ignore_errors=True)
            _last_library_sync = time.time()
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise


def check_wav(data: bytes) -> None:
    if len(data) < 44 or len(data) > MAX_AUDIO or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise HTTPException(status_code=400, detail="Input must be a valid WAV under 12 MB")
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as f:
            f.write(data)
            f.flush()
            with wave.open(f.name, "rb") as wav:
                if wav.getnchannels() not in (1, 2) or wav.getframerate() < 8000:
                    raise HTTPException(status_code=400, detail="Unsupported WAV audio parameters")
    except (wave.Error, EOFError) as exc:
        raise HTTPException(status_code=400, detail="Malformed WAV file") from exc


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "Juliette RVC", "status": "ok"}


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "model_cache_populated": any(CACHE_DIR.rglob("*.pth")) if CACHE_DIR.exists() else False,
        "rvc_cli": shutil.which(RVC_BIN) is not None,
    }


@app.get("/models")
def models(authorization: str | None = Header(default=None), refresh: bool = False) -> dict[str, Any]:
    authorize(authorization)
    sync_drive_library(force=refresh)
    return {"models": list_models(), "auto_sync_seconds": LIBRARY_SYNC_SECONDS if DRIVE_FOLDER_URL else None}


@app.post("/convert")
def convert(body: ConvertRequest, authorization: str | None = Header(default=None)) -> dict[str, str]:
    authorize(authorization)
    if body.input_format.lower() != "wav":
        raise HTTPException(status_code=400, detail="Only WAV input is supported")
    if body.model_download_url:
        if body.model_download_format not in {"drive-folder", "drive-file-zip"}:
            raise HTTPException(status_code=400, detail="Supported model sources: drive-folder, drive-file-zip")
        download_library(body.model_download_url, body.model, body.model_download_format)
    checkpoint, index = locate_model(body.model)
    try:
        audio = base64.b64decode(body.audio_base64, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="audio_base64 is invalid") from exc
    check_wav(audio)
    if not shutil.which(RVC_BIN):
        raise HTTPException(status_code=503, detail="RVC CLI is not installed on this host")
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="juliette-rvc-", dir=WORK_DIR) as tmp:
        tmpdir = Path(tmp)
        input_path, output_path = tmpdir / "input.wav", tmpdir / "output.wav"
        input_path.write_bytes(audio)
        command = [
            RVC_BIN, "infer", "-m", str(checkpoint), "-i", str(input_path), "-o", str(output_path),
            "--pitch", str(body.pitch), "--f0-method", body.f0_method,
            "--index-rate", str(body.index_rate), "--rms-mix-rate", str(body.rms_mix_rate),
            "--protect", str(body.protect),
        ]
        if index and body.index_rate > 0:
            command.extend(["--index", str(index)])
        try:
            with INFER_LOCK:
                result = subprocess.run(command, capture_output=True, text=True, timeout=240, check=False)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="RVC inference timed out") from exc
        if result.returncode != 0 or not output_path.exists():
            detail = (result.stderr or result.stdout or "RVC inference failed")[-1200:]
            raise HTTPException(status_code=502, detail=detail)
        converted = output_path.read_bytes()
        check_wav(converted)
    return {
        "audio_base64": base64.b64encode(converted).decode("ascii"),
        "model": body.model,
        "model_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
    }
