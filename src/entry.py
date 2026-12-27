"""Cloudflare Worker entrypoint.

The runtime looks up ``Default`` on this module. Session rows live in the D1
binding ``DB``.
"""

from __future__ import annotations

import os
import sys

if sys.platform == "emscripten":
    os.environ["HTSEV_INPROCESS_VERIFIER"] = "1"

from htsev.web.edge import Default

__all__ = ["Default"]
