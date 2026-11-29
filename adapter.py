"""Low-overhead Python adapter for the persistent Quoquendo worker."""
from __future__ import annotations

import atexit
import base64
import json
import os
import select
import subprocess
import threading
from pathlib import Path

from loqdave_adapter import synthesize as synthesize_loqdave
from voicestudio_adapter import voices as voicestudio_voices, synthesize as synthesize_voicestudio


class QuoquendoError(RuntimeError):
    pass


_WORKER_LOCK = threading.RLock()
_WORKER_PROCESS: subprocess.Popen | None = None
_WORKER_COMMAND: str | None = None
_WORKER_TIMEOUT = max(5.0, float(os.getenv("QUOQUENDO_TIMEOUT", "90")))


def _engine() -> str:
    return os.getenv("QUOQUENDO_ENGINE", "quoquendo").strip().lower()


def _worker_path() -> str:
    worker = os.environ.get("QUOQUENDO_WORKER", "").strip()
    if not worker or not Path(worker).is_file():
        raise QuoquendoError("QUOQUENDO_WORKER does not point to an existing worker binary")
    return worker


def _data_path() -> str:
    data_dir = os.environ.get("QUOQUENDO_DATA", "").strip()
    if not data_dir or not Path(data_dir).is_dir():
        raise QuoquendoError("QUOQUENDO_DATA does not point to an LTTS7 data directory")
    return str(Path(data_dir).resolve())


def _stop_worker() -> None:
    global _WORKER_PROCESS, _WORKER_COMMAND
    process = _WORKER_PROCESS
    _WORKER_PROCESS = None
    _WORKER_COMMAND = None
    if process is None:
        return
    try:
        if process.stdin:
            process.stdin.close()
        process.terminate()
        process.wait(timeout=2)
    except Exception:
        try:
            process.kill()
            process.wait(timeout=2)
        except Exception:
            pass
    for stream in (process.stdout, process.stderr):
        try:
            if stream:
                stream.close()
        except Exception:
            pass


def _start_worker(command: str) -> subprocess.Popen:
    global _WORKER_PROCESS, _WORKER_COMMAND
    _stop_worker()
    try:
        _WORKER_PROCESS = subprocess.Popen(
            [command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise QuoquendoError(f"could not start Quoquendo worker: {exc}") from exc
    _WORKER_COMMAND = command
    return _WORKER_PROCESS


def _request_worker(payload: dict) -> dict:
    command = _worker_path()
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with _WORKER_LOCK:
        for attempt in range(2):
            process = _WORKER_PROCESS
            if process is None or process.poll() is not None or _WORKER_COMMAND != command:
                process = _start_worker(command)
            try:
                if process.stdin is None or process.stdout is None:
                    raise QuoquendoError("worker pipes are unavailable")
                process.stdin.write(encoded + "\n")
                process.stdin.flush()
                ready, _, _ = select.select([process.stdout], [], [], _WORKER_TIMEOUT)
                if not ready:
                    _stop_worker()
                    raise QuoquendoError("Quoquendo worker timed out")
                line = process.stdout.readline()
                if not line:
                    raise BrokenPipeError("worker closed its output")
                response = json.loads(line)
                if not isinstance(response, dict):
                    raise ValueError("worker returned an invalid response")
                return response
            except (BrokenPipeError, OSError, json.JSONDecodeError, ValueError) as exc:
                _stop_worker()
                if attempt:
                    raise QuoquendoError(f"Quoquendo worker communication failed: {exc}") from exc
        raise QuoquendoError("Quoquendo worker communication failed")


def voices() -> list[str]:
    if _engine() == "voicestudio":
        try:
            return voicestudio_voices()
        except Exception as exc:
            raise QuoquendoError(str(exc)) from exc

    if _engine() == "loqdave":
        binary = Path(os.getenv("LOQ_DAVE_BIN", "").strip() or Path(__file__).with_name("bin") / "loqdave")
        return ["Dave"] if binary.is_file() else []

    data_dir = os.environ.get("QUOQUENDO_DATA", "").strip()
    root = Path(data_dir) if data_dir else Path()
    if not data_dir or not root.is_dir():
        return []
    names: set[str] = set()
    for item in root.glob("*.vcf"):
        try:
            for line in item.read_text(encoding="latin-1", errors="replace").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip().lower() == "basevoice" and value.strip():
                    names.add(value.strip())
        except OSError:
            continue
    return sorted(names, key=str.casefold)


def synthesize(text: str, voice: str = "Jorge") -> bytes:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must not be empty")
    if len(text) > 4000:
        raise ValueError("text exceeds the 4000-character limit")

    if _engine() == "voicestudio":
        try:
            return synthesize_voicestudio(text, voice=(os.getenv("VOICESTUDIO_VOICE") if voice == "Jorge" and os.getenv("VOICESTUDIO_VOICE") else voice))
        except Exception as exc:
            raise QuoquendoError(str(exc)) from exc

    if _engine() == "loqdave":
        if voice.strip().lower() not in {"dave", "loqdave"}:
            raise QuoquendoError("LoqDave only provides the built-in Dave voice")
        try:
            return synthesize_loqdave(text)
        except Exception as exc:
            raise QuoquendoError(str(exc)) from exc

    response = _request_worker({
        "data_dir": _data_path(),
        "voice": voice,
        "text": text,
    })
    if not response.get("ok"):
        raise QuoquendoError(response.get("error") or "speech generation failed")
    try:
        wav = base64.b64decode(response["wav_base64"], validate=True)
    except (KeyError, ValueError, TypeError) as exc:
        raise QuoquendoError("worker returned invalid WAV data") from exc
    if len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise QuoquendoError("worker output is not a valid WAV container")
    return wav


atexit.register(_stop_worker)
