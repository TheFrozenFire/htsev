"""Filesystem locations used by the htsev web app."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def default_generated_dir() -> Path:
    override = os.environ.get("HTSEV_DATA_DIR")
    if override:
        return Path(override)
    return Path(tempfile.gettempdir()) / "htsev-web" / "generated"


def default_store_path(generated_dir: Path | None = None) -> Path:
    override = os.environ.get("HTSEV_STORE_PATH")
    if override:
        return Path(override)
    root = generated_dir or default_generated_dir()
    return Path(root).resolve().parent / "htsev.db"


def static_dir() -> Path:
    packaged = Path(__file__).resolve().parent / "static"
    if (packaged / "index.html").is_file():
        return packaged
    cwd_public = Path.cwd() / "public"
    if (cwd_public / "index.html").is_file():
        return cwd_public
    raise FileNotFoundError("htsev web static files are missing")
