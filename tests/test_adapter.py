import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

import adapter
from adapter import QuoquendoError, synthesize


class AdapterTests(unittest.TestCase):
    def tearDown(self):
        with adapter._WORKER_LOCK:
            adapter._stop_worker()

    def test_rejects_empty_text(self):
        with self.assertRaises(ValueError):
            synthesize("  ")

    def test_rejects_missing_worker(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(QuoquendoError):
                synthesize("Hola")

    def test_persistent_worker_is_reused_and_wav_decoded(self):
        wav = b"RIFF" + b"\\x00\\x00\\x00\\x00" + b"WAVE" + b"test"
        response = json.dumps({
            "ok": True,
            "wav_base64": base64.b64encode(wav).decode(),
            "error": None,
        }) + "\\n"

        process = MagicMock()
        process.poll.return_value = None
        process.stdin = MagicMock()
        process.stdout = MagicMock()
        process.stdout.readline.return_value = response

        with tempfile.TemporaryDirectory() as folder:
            worker = Path(folder) / "worker"
            data = Path(folder) / "data"
            worker.touch()
            data.mkdir()
            with patch.dict(os.environ, {
                "QUOQUENDO_WORKER": str(worker),
                "QUOQUENDO_DATA": str(data),
            }), patch("adapter.subprocess.Popen", return_value=process) as popen, \\
                 patch("adapter.select.select", return_value=([process.stdout], [], [])):
                self.assertEqual(synthesize("Hola"), wav)
                self.assertEqual(synthesize("Otra frase"), wav)
                self.assertEqual(popen.call_count, 1)
                self.assertEqual(process.stdin.write.call_count, 2)


if __name__ == "__main__":
    unittest.main()
