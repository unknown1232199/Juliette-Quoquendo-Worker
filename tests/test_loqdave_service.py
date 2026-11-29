import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import loqdave_service


class LoqDaveServiceTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(loqdave_service.app)
        self.env = patch.dict(os.environ, {"JULIETTE_TTS_API_KEY": "test-secret"})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_models_requires_bearer_key(self):
        response = self.client.get("/v1/models")
        self.assertEqual(response.status_code, 401)

    def test_models_lists_dave(self):
        with patch("loqdave_service.adapter.voices", return_value=["Dave"]):
            response = self.client.get(
                "/v1/models", headers={"Authorization": "Bearer test-secret"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"][0]["id"], "Dave")

    def test_speech_returns_wav(self):
        wav = b"RIFF" + b"\\x00\\x00\\x00\\x00" + b"WAVE" + b"test"
        with patch("loqdave_service.adapter.synthesize", return_value=wav):
            response = self.client.post(
                "/v1/audio/speech",
                headers={"Authorization": "Bearer test-secret"},
                json={"model": "Dave", "voice": "Dave", "input": "Hello"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "audio/wav")
        self.assertEqual(response.content, wav)


if __name__ == "__main__":
    unittest.main()
