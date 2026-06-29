from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict


def _root_dir() -> str:
    """Folder for user files (credentials/token/settings/output).

    When frozen by PyInstaller these live next to the .exe; otherwise they
    live in the project root (one level above this ``app`` package).
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT_DIR = _root_dir()
SETTINGS_PATH = os.path.join(ROOT_DIR, "settings.json")

CREDENTIALS_PATH = os.path.join(ROOT_DIR, "credentials.json")
TOKEN_PATH = os.path.join(ROOT_DIR, "token.json")

OUTPUT_DIR = os.path.join(ROOT_DIR, "output")

DEFAULTS: Dict[str, Any] = {
    "spreadsheet_url": "",
    "barcodes_tab_name": "Barcodes",
    "barcode_length": 12,
    "max_per_sheet": 300,
    "last_starting_sheet": "",
}


def load_settings() -> Dict[str, Any]:
    """Load settings from disk, filling in any missing keys with defaults."""
    data = dict(DEFAULTS)
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                data.update({k: v for k, v in stored.items() if k in DEFAULTS})
        except (json.JSONDecodeError, OSError):
            pass
    return data


def save_settings(settings: Dict[str, Any]) -> None:
    """Persist the given settings dictionary to disk."""
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in settings.items() if k in DEFAULTS})
    with open(SETTINGS_PATH, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=2)


def ensure_output_dir() -> str:
    """Make sure the output directory exists and return its path."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    return OUTPUT_DIR