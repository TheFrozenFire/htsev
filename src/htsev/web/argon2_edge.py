"""Argon2id for runtimes that cannot load argon2-cffi.

The Worker executes verifier source that imports ``argon2.low_level``. This
module installs that name over the vendored Argon2id WebAssembly build when
the native package is absent.
"""

from __future__ import annotations

import sys
import types

_LOADER = "htsev/web/argon2id/loader.js"


async def install() -> None:
    try:
        import argon2.low_level  # noqa: F401
    except ImportError:
        pass
    else:
        return
    try:
        from workers import import_from_javascript
    except ImportError:
        return
    loader = import_from_javascript(_LOADER)
    await loader.ready()
    _install_module(loader)


def _install_module(loader: object) -> None:
    class Type:
        D = 0
        I = 1
        ID = 2

    def hash_secret_raw(
        secret: bytes,
        salt: bytes,
        time_cost: int,
        memory_cost: int,
        parallelism: int,
        hash_len: int,
        type: int,
        version: int = 0x13,
    ) -> bytes:
        if type not in (Type.ID, 2):
            raise ValueError("only Argon2id is available on this runtime")
        if version not in (0x13, 19):
            raise ValueError("unsupported Argon2 version")
        digest = loader.hashRaw(  # type: ignore[attr-defined]
            secret,
            salt,
            int(time_cost),
            int(memory_cost),
            int(parallelism),
            int(hash_len),
        )
        return _as_bytes(digest)

    low_level = types.ModuleType("argon2.low_level")
    low_level.Type = Type
    low_level.hash_secret_raw = hash_secret_raw
    package = types.ModuleType("argon2")
    package.low_level = low_level
    sys.modules["argon2"] = package
    sys.modules["argon2.low_level"] = low_level


def _as_bytes(digest: object) -> bytes:
    to_py = getattr(digest, "to_py", None)
    if callable(to_py):
        digest = to_py()
    if isinstance(digest, bytes):
        return digest
    return bytes(digest)
