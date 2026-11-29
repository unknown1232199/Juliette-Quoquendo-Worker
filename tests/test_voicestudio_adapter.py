import json
import os
import unittest
from email.message import Message
from unittest.mock import patch

import voicestudio_adapter as vs
from voicestudio_adapter import VoiceStudioError


class FakeResponse:
    def __init__(self, body, content_type="application/json"):
        self.body = body
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, *args):
        return self.body


class VoiceStudioAdapterTests(unittest.TestCase):
    def test_voices_reads_ids_and_names(self):
        body = json.dumps({"data": [
            {"voice_id": "voice-123", "name": "Jorge"},
            {"id": "voice-456"},
            {"name": "Marta"},
        ]}).encode()
        with patch.dict(os.environ, {"VOICESTUDIO_BASE_URL": "http://127.0.0.1:3900"}), \
             patch("voicestudio_adapter.urllib.request.urlopen", return_value=FakeResponse(body)):
            self.assertEqual(vs.voices(), ["Jorge", "Marta", "voice-123", "voice-456"])

    def test_synthesize_sends_openai_compatible_payload_and_returns_wav(self):
        wav = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVE" + b"test" + b"\x00" * 28
        captured = {}

        def fake_open(request, timeout):
            captured["url"] = request.full_url
            captured["payload"] = json.loads(request.data.decode())
            captured["auth"] = request.get_header("Authorization")
            return FakeResponse(wav, "audio/wav")

        with patch.dict(os.environ, {
            "VOICESTUDIO_BASE_URL": "https://tts.example.com",
            "VOICESTUDIO_API_KEY": "test-key",
            "VOICESTUDIO_MODEL": "omnivoice",
        }), patch("voicestudio_adapter.urllib.request.urlopen", side_effect=fake_open):
            self.assertEqual(vs.synthesize("Hola", "Jorge"), wav)

        self.assertEqual(captured["url"], "https://tts.example.com/v1/audio/speech")
        self.assertEqual(captured["payload"], {
            "model": "omnivoice", "voice": "Jorge", "input": "Hola", "response_format": "wav"
        })
        self.assertEqual(captured["auth"], "Bearer test-key")

    def test_rejects_remote_http_without_explicit_opt_in(self):
        with patch.dict(os.environ, {"VOICESTUDIO_BASE_URL": "http://tts.example.com"}, clear=True):
            with self.assertRaises(VoiceStudioError):
                vs.voices()

    def test_rejects_invalid_wav(self):
        with patch.dict(os.environ, {"VOICESTUDIO_BASE_URL": "http://127.0.0.1:3900"}), \
             patch("voicestudio_adapter.urllib.request.urlopen", return_value=FakeResponse(b"not wav", "text/plain")):
            with self.assertRaises(VoiceStudioError):
                vs.synthesize("Hola")

    def test_rejects_empty_text(self):
        with self.assertRaises(ValueError):
            vs.synthesize("  ")


if __name__ == "__main__":
    unittest.main()
