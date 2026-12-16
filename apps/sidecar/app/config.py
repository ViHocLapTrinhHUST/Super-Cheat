"""Runtime configuration from environment variables set by the Electron main process."""

from __future__ import annotations

import os
from pathlib import Path

SIDECAR_DIR = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    d = Path(os.getenv("SUPERCHEAT_DATA_DIR") or SIDECAR_DIR / "data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def models_dir() -> Path:
    d = Path(os.getenv("SUPERCHEAT_MODELS_DIR") or SIDECAR_DIR / "models")
    d.mkdir(parents=True, exist_ok=True)
    return d
