import unittest
from unittest.mock import patch

import rvc_stage


WAV = b"RIFF" + b"\x24\x00\x00\x00" + b"WAVE" + b"\x00" * 36
MODEL = "kasane-teto-synthv-rvc-v2"


class RVCStageTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_returns_original(self):
        self.assertIs(await rvc_stage.process_tts_audio(WAV, {"rvc_enabled": False}), WAV)

    async def test_no_model_returns_original(self):
        self.assertIs(await rvc_stage.process_tts_audio(WAV, {"rvc_enabled": True}), WAV)

    async def test_enabled_converts_wav(self):
        with patch.object(rvc_stage, "selected_backend", return_value="engine"), \
             patch.object(rvc_stage, "get_model", return_value={"id": MODEL, "enabled": True}), \
             patch.object(rvc_stage, "convert_wav", return_value=WAV) as convert:
            result = await rvc_stage.process_tts_audio(
                WAV, {"rvc_enabled": True, "rvc_model": MODEL}
            )
        self.assertEqual(result, WAV)
        convert.assert_called_once_with(
            WAV,
            MODEL,
            semitone_shift=0,
            retrieval_blend=0.0,
            f0_method=None,
            rms_mix_rate=0.25,
            unvoiced_protection=0.33,
        )

    async def test_rvc_project_backend_uses_standalone_adapter(self):
        with patch.object(rvc_stage, "selected_backend", return_value="rvc-project-api"), \
             patch.object(rvc_stage, "get_model", return_value={"id": MODEL, "enabled": True}), \
             patch.object(rvc_stage, "convert_with_rvc_project", return_value=WAV) as convert:
            result = await rvc_stage.process_tts_audio(
                WAV, {"rvc_enabled": True, "rvc_model": MODEL, "rvc_semitone_shift": 7}
            )
        self.assertEqual(result, WAV)
        convert.assert_called_once_with(
            WAV, MODEL, semitone_shift=7, retrieval_blend=0.0, f0_method=None,
            rms_mix_rate=0.25, unvoiced_protection=0.33,
        )

    async def test_hf_rvc_zero_backend_passes_model_metadata(self):
        model_info = {"id": MODEL, "enabled": True, "download_url": "https://drive.google.com/file/d/example"}
        with patch.object(rvc_stage, "selected_backend", return_value="hf-rvc-zero"), \
             patch.object(rvc_stage, "get_model", return_value=model_info), \
             patch.object(rvc_stage, "convert_with_hf_space", return_value=WAV) as convert:
            result = await rvc_stage.process_tts_audio(
                WAV, {"rvc_enabled": True, "rvc_model": MODEL, "rvc_semitone_shift": 3}
            )
        self.assertEqual(result, WAV)
        convert.assert_called_once_with(
            WAV, MODEL, model_info=model_info, semitone_shift=3, retrieval_blend=0.0,
            f0_method=None, rms_mix_rate=0.25, unvoiced_protection=0.33,
        )

    async def test_hf_rvc_zero_needs_no_custom_service_url_or_api_key(self):
        with patch.dict("os.environ", {"JULIETTE_RVC_BACKEND": "hf-rvc-zero"}, clear=True):
            self.assertTrue(rvc_stage.service_configured())

    async def test_unknown_backend_is_not_silently_used(self):
        with patch.object(rvc_stage, "selected_backend", return_value="unknown"), \
             patch.object(rvc_stage, "get_model", return_value={"id": MODEL, "enabled": True}):
            with self.assertRaisesRegex(rvc_stage.RVCError, "Unsupported JULIETTE_RVC_BACKEND"):
                await rvc_stage.process_tts_audio(
                    WAV, {"rvc_enabled": True, "rvc_model": MODEL, "rvc_fallback": False}
                )

    async def test_model_must_be_enabled_locally(self):
        with patch.object(rvc_stage, "get_model", return_value=None):
            with self.assertRaisesRegex(rvc_stage.RVCError, "missing or disabled"):
                await rvc_stage.process_tts_audio(
                    WAV, {"rvc_enabled": True, "rvc_model": MODEL, "rvc_fallback": True}
                )

    async def test_fallback_returns_original_on_service_error(self):
        with patch.object(rvc_stage, "selected_backend", return_value="engine"), \
             patch.object(rvc_stage, "get_model", return_value={"id": MODEL, "enabled": True}), \
             patch.object(rvc_stage, "convert_wav", side_effect=RuntimeError("offline")):
            result = await rvc_stage.process_tts_audio(
                WAV, {"rvc_enabled": True, "rvc_model": MODEL, "rvc_fallback": True}
            )
        self.assertEqual(result, WAV)

    async def test_disabled_fallback_propagates_error(self):
        with patch.object(rvc_stage, "selected_backend", return_value="engine"), \
             patch.object(rvc_stage, "get_model", return_value={"id": MODEL, "enabled": True}), \
             patch.object(rvc_stage, "convert_wav", side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                await rvc_stage.process_tts_audio(
                    WAV, {"rvc_enabled": True, "rvc_model": MODEL, "rvc_fallback": False}
                )


if __name__ == "__main__":
    unittest.main()
