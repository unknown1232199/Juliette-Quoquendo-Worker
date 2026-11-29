"""Discover RVC model archives in a public Google Drive folder.

Uses the official Drive v3 files.list API with pagination. Requires
JULIETTE_GOOGLE_DRIVE_API_KEY; never falls back to incomplete HTML scraping.
Discovered entries remain disabled until downloaded, inspected and conversion-tested.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API_ROOT = "https://www.googleapis.com/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
FOLDER_ID = "1zUEGXqS5aK8wVSuHiUsGJiVOqQHGQI7i"
CATALOG_PATH = Path(__file__).with_name("rvc_models.json")
PAGE_SIZE = 1000
ALLOWED_ARCHIVES = {".zip"}


class DriveCatalogError(RuntimeError):
    pass


def _request_page(folder_id: str, api_key: str, page_token: str | None) -> dict[str, Any]:
    params = {
        "q": f"'{folder_id}' in parents and trashed = false",
        "key": api_key,
        "pageSize": str(PAGE_SIZE),
        "orderBy": "name",
        "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime,webViewLink)",
        "supportsAllDrives": "true",
        "includeItemsFromAllDrives": "true",
    }
    if page_token:
        params["pageToken"] = page_token
    url = API_ROOT + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "Juliette-RVC-DriveCatalog/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise DriveCatalogError(f"Google Drive listing failed for folder {folder_id}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("files", []), list):
        raise DriveCatalogError("Google Drive returned an invalid files.list response")
    return payload


def list_public_folder(folder_id: str, api_key: str) -> list[dict[str, Any]]:
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,200}", folder_id):
        raise ValueError("Invalid Google Drive folder ID")
    if not api_key or not api_key.strip():
        raise DriveCatalogError("Set JULIETTE_GOOGLE_DRIVE_API_KEY to list the public Drive folder")
    found: list[dict[str, Any]] = []
    pending = [folder_id]
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        token = None
        while True:
            page = _request_page(current, api_key.strip(), token)
            for item in page["files"]:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                if item.get("mimeType") == FOLDER_MIME:
                    pending.append(str(item["id"]))
                else:
                    found.append(item)
            token = page.get("nextPageToken")
            if not token:
                break
    return found


def sync_catalog(folder_id: str = FOLDER_ID, api_key: str | None = None) -> dict[str, Any]:
    key = (api_key or os.getenv("JULIETTE_GOOGLE_DRIVE_API_KEY", "")).strip()
    files = list_public_folder(folder_id, key)
    try:
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DriveCatalogError("Could not read rvc_models.json") from exc
    models = catalog.get("models") if isinstance(catalog, dict) else None
    if not isinstance(models, list):
        raise DriveCatalogError("RVC catalog has no valid models list")

    by_drive_id = {
        item.get("drive_file_id"): item for item in models
        if isinstance(item, dict) and item.get("drive_file_id")
    }
    discovered = 0
    for file_info in files:
        name = str(file_info.get("name", ""))
        suffix = Path(name).suffix.lower()
        if suffix not in ALLOWED_ARCHIVES:
            continue
        file_id = str(file_info["id"])
        model = by_drive_id.get(file_id)
        if model is None:
            stable = hashlib.sha256(file_id.encode("utf-8")).hexdigest()[:16]
            model = {
                "id": f"drive-{stable}",
                "name": Path(name).stem[:120] or f"Drive model {stable}",
                "engine": "rvc-v2",
                "drive_file_id": file_id,
                "download_page": str(file_info.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"),
                "download_url": f"https://drive.google.com/uc?export=download&id={file_id}",
                "archive_format": "zip",
                "enabled": False,
                "discovery_status": "discovered",
                "notes": "Discovered automatically. Must be downloaded, inspected and conversion-tested before enabling.",
            }
            models.append(model)
            by_drive_id[file_id] = model
            discovered += 1
        model["drive_name"] = name
        model["drive_modified_time"] = file_info.get("modifiedTime")
        model["drive_size_bytes"] = int(file_info.get("size") or 0)
        model["enabled"] = False if model.get("discovery_status") == "discovered" else model.get("enabled", False)

    catalog["schema_version"] = max(int(catalog.get("schema_version", 2)), 3)
    temp = CATALOG_PATH.with_suffix(".json.tmp")
    temp.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(CATALOG_PATH)
    return {"files_seen": len(files), "archives_added": discovered, "models_total": len(models)}


if __name__ == "__main__":
    print(json.dumps(sync_catalog(), ensure_ascii=False))
