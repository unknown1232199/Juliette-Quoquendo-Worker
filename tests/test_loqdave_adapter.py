import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from loqdave_adapter import LoqDaveError, synthesize


class LoqDaveAdapterTests(unittest.TestCase):
    def test_requires_binary(self):
        with patch.dict(os.environ, {"LOQ_DAVE_BIN": "/missing/loqdave"}):
            with self.assertRaises(LoqDaveError):
                synthesize("Hola")

    def test_rejects_empty_text(self):
        with self.assertRaises(ValueError):
            synthesize(" ")

    def test_reads_valid_wav(self):
        wav = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVE" + b"test" + b"\x00" * 28
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "loqdave"
            binary.touch()
            def fake_run(command, **kwargs):
                output = Path(command[command.index("-o") + 1])
                output.write_bytes(wav)
                class Result:
                    returncode = 0
                    stdout = b""
                    stderr = b""
                return Result()
            with patch.dict(os.environ, {"LOQ_DAVE_BIN": str(binary)}), \
                 patch("loqdave_adapter.subprocess.run", side_effect=fake_run):
                self.assertEqual(synthesize("Hola, ¿cómo estás?"), wav)

    def test_rejects_invalid_wav(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "loqdave"
            binary.touch()
            def fake_run(command, **kwargs):
                Path(command[command.index("-o") + 1]).write_bytes(b"not wav")
                class Result:
                    returncode = 0
                    stdout = b""
                    stderr = b""
                return Result()
            with patch.dict(os.environ, {"LOQ_DAVE_BIN": str(binary)}), \
                 patch("loqdave_adapter.subprocess.run", side_effect=fake_run):
                with self.assertRaises(LoqDaveError):
                    synthesize("Hola")


if __name__ == "__main__":
    unittest.main()
