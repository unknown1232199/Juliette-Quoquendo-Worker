import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rvc_drive_catalog_sync as sync


class DriveCatalogSyncTests(unittest.TestCase):
    def test_lists_nested_folders_and_all_pages(self):
        pages = {
            ("root-folder-id", None): {
                "files": [{"id": "sub-folder-id", "mimeType": sync.FOLDER_MIME}]
            },
            ("sub-folder-id", None): {
                "files": [{"id": "zip-one", "name": "Teto.zip", "mimeType": "application/zip"}],
                "nextPageToken": "next",
            },
            ("sub-folder-id", "next"): {
                "files": [{"id": "zip-two", "name": "Voice.zip", "mimeType": "application/zip"}]
            },
        }

        def page(folder_id, api_key, token):
            return pages[(folder_id, token)]

        with patch.object(sync, "_request_page", side_effect=page):
            files = sync.list_public_folder("root-folder-id", "test-key")
        self.assertEqual({item["id"] for item in files}, {"zip-one", "zip-two"})

    def test_rejects_missing_api_key(self):
        with self.assertRaisesRegex(sync.DriveCatalogError, "JULIETTE_GOOGLE_DRIVE_API_KEY"):
            sync.list_public_folder("valid-folder-id", "")

    def test_adds_discovered_archives_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog_path = Path(tmp) / "rvc_models.json"
            catalog_path.write_text(json.dumps({"schema_version": 2, "models": []}), encoding="utf-8")
            files = [
                {"id": "archive-123", "name": "New Voice.zip", "mimeType": "application/zip", "size": "1024"}
            ]
            with patch.object(sync, "CATALOG_PATH", catalog_path), \
                 patch.object(sync, "list_public_folder", return_value=files):
                result = sync.sync_catalog(api_key="test-key")
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        self.assertEqual(result["archives_added"], 1)
        model = catalog["models"][0]
        self.assertFalse(model["enabled"])
        self.assertEqual(model["drive_file_id"], "archive-123")
        self.assertEqual(model["discovery_status"], "discovered")


if __name__ == "__main__":
    unittest.main()
