"""Publish/runtime entry point for the htsev web app."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir():
    _src = str(_SRC)
    if _src not in sys.path:
        sys.path.insert(0, _src)

from htsev.web.server import main
from htsev.web.wsgi import app, application

__all__ = ["app", "application", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
