"""OpenAI-compatible HTTP API for the native LoqDave engine.

Run with:
    QUOQUENDO_ENGINE=loqdave JULIETTE_TTS_API_KEY=... \
      uvicorn loqdave_service:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import hmac
import os
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

import adapter

app = FastAPI(title="Juliette LoqDave API", version="1.0.0")


class SpeechRequest(BaseModel):
    model: str = "Dave"
    input: str = Field(min_length=1, max_length=16000)
    voice: str = "Dave"
    response_format: Literal["wav"] = "wav"


def _authorize(authorization: str | None) -> None:
    expected = os.getenv("JULIETTE_TTS_API_KEY", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="TTS API key is not configured")
    supplied = ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid API key")


@app.get("/health")
async def health():
    return {"ok": True, "engine": os.getenv("QUOQUENDO_ENGINE", "quoquendo")}


@app.get("/v1/models")
async def models(authorization: str | None = Header(default=None)):
    _authorize(authorization)
    try:
        available = await __import__("asyncio").to_thread(adapter.voices)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"object": "list", "data": [{"id": name, "object": "model"} for name in available]}


@app.post("/v1/audio/speech")
async def speech(
    request: SpeechRequest,
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    if request.model.lower() not in {"dave", "loqdave"}:
        raise HTTPException(status_code=400, detail="Only the Dave model is available")
    try:
        wav = await __import__("asyncio").to_thread(
            adapter.synthesize, request.input, request.voice
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Dave synthesis failed: {exc}") from exc
    return Response(content=wav, media_type="audio/wav", headers={
        "Content-Disposition": 'inline; filename="juliette-dave.wav"'
    })
