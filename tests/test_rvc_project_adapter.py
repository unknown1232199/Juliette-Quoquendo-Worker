import os
import unittest
from unittest.mock import patch

import rvc_project_adapter

WAV = b"RIFF" + b"\x24\x00\x00\x00" + b"WAVE" + b"\x00" * 36


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        import base64
        import json
        return json.dumps({"audio_base64": base64.b64encode(WAV).decode("ascii")}).encode()


class RVCProjectAdapterTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "JULIETTE_RVC_URL": "https://rvc.example.test",
            "JULIETTE_RVC_API_KEY": "test-secret",
            "JULIETTE_RVC_LIBRARY_URL": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_rejects_non_wav(self):
        with self.assertRaises(ValueError):
            rvc_project_adapter.convert_wav(b"not audio", "test")

    def test_requires_https(self):
        with self.assertRaises(rvc_project_adapter.RVCError):
            rvc_project_adapter.convert_wav(WAV, "test", endpoint="http://rvc.example.test")

    @patch("urllib.request.urlopen")
    def test_posts_upstream_cli_parameters_to_standalone_api(self, urlopen):
        urlopen.return_value = FakeResponse()
        result = rvc_project_adapter.convert_wav(
            WAV, "teto", semitone_shift=5, retrieval_blend=0.6,
            f0_method="rmvpe", rms_mix_rate=0.4, unvoiced_protection=0.2,
        )
        self.assertEqual(result, WAV)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://rvc.example.test/convert")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
        self.assertIn(b'"pitch": 5', request.data)
        self.assertIn(b'"index_rate": 0.6', request.data)
        self.assertIn(b'"f0_method": "rmvpe"', request.data)

    def test_rejects_unsupported_f0_method(self):
        with self.assertRaises(ValueError):
            rvc_project_adapter.convert_wav(WAV, "teto", f0_method="crepe")


if __name__ == "__main__":
    unittest.main()
