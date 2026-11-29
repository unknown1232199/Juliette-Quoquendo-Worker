"""Optional native Loquendo 6.9 Dave adapter.

This is separate from the Quoquendo LTTS7 adapter. It uses the upstream
self-contained Linux x86_64 binary and does not require .vcf voice files.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path


class LoqDaveError(RuntimeError):
    pass


def _binary() -> Path:
    configured = os.getenv("LOQ_DAVE_BIN", "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).with_name("bin") / "loqdave"


def synthesize(text: str, *, timeout: float = 60.0) -> bytes:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must not be empty")
    if len(text) > 16000:
        raise ValueError("text exceeds the 16000-character limit")

    binary = _binary()
    if not binary.is_file():
        raise LoqDaveError(
            f"LoqDave binary not found at {binary}; run scripts/install_loqdave.sh"
        )

    with tempfile.TemporaryDirectory(prefix="juliette-loqdave-") as folder:
        work = Path(folder)
        text_file = work / "input.txt"
        wav_file = work / "output.wav"
        text_file.write_text(text, encoding="utf-8")
        command = [str(binary), "--file", str(text_file), "-o", str(wav_file), "--rate", "16000"]

        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LoqDaveError("LoqDave synthesis timed out") from exc
        except OSError as exc:
            raise LoqDaveError(f"could not start LoqDave: {exc}") from exc

        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise LoqDaveError(detail or f"LoqDave exited with code {result.returncode}")
        if not wav_file.is_file():
            raise LoqDaveError("LoqDave finished without creating a WAV file")

        wav = wav_file.read_bytes()

    if len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise LoqDaveError("LoqDave returned an invalid WAV file")
    return wav
