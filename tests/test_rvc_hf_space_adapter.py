import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rvc_hf_space_adapter as adapter
from rvc_adapter import RVCError


WAV = b"RIFF" + b"\x24\x00\x00\x00" + b"WAVE" + b"\x00" * 36
MODEL = "kasane-teto-synthv-rvc-v2"


class HuggingFaceRVCAdapterTests(unittest.TestCase):
    def test_maps_rmvpe_to_supported_space_value_and_returns_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            model_path = Path(tmp) / "model.zip"
            model_path.write_bytes(b"placeholder")
            output_path = Path(tmp) / "converted.wav"
            output_path.write_bytes(WAV)
            with patch.object(adapter, "_download_model_bundle", return_value=model_path), \
                 patch.object(adapter, "_call_space", return_value=output_path) as call:
                result = adapter.convert_wav(
                    WAV, MODEL, model_info={"id": MODEL},
                    semitone_shift=5, retrieval_blend=0.7, f0_method="rmvpe",
                )
        self.assertEqual(result, WAV)
        self.assertEqual(call.call_args.kwargs["pitch"], 5)
        self.assertEqual(call.call_args.kwargs["f0_method"], "rmvpe+")
        self.assertEqual(call.call_args.kwargs["index_rate"], 0.7)

    def test_rejects_mismatched_model_metadata(self):
        with self.assertRaisesRegex(RVCError, "metadata is missing"):
            adapter.convert_wav(WAV, MODEL, model_info={"id": "another-model"})

    def test_rejects_non_wav_audio(self):
        with self.assertRaisesRegex(ValueError, "complete WAV"):
            adapter.convert_wav(b"not-a-wav", MODEL, model_info={"id": MODEL})

    def test_rejects_non_hugging_face_checkpoint_source(self):
        with self.assertRaisesRegex(RVCError, "not a Hugging Face"):
            adapter._hf_file_url("https://example.com/model", "model.pth")


if __name__ == "__main__":
    unittest.main()
