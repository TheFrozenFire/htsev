"""Child-process bootstrap that applies OS resource limits, then runs a verifier."""

from __future__ import annotations

import os
import runpy
import sys


def _set_limit(resource_mod: object, name: str, soft: int, hard: int | None = None) -> None:
    setter = getattr(resource_mod, "setrlimit", None)
    ident = getattr(resource_mod, name, None)
    if setter is None or ident is None:
        return
    try:
        setter(ident, (soft, hard if hard is not None else soft))
    except (ValueError, OSError):
        return


def apply_limits(memory_mb: int, cpu_seconds: float) -> None:
    try:
        import resource
    except ImportError:
        return
    memory_bytes = max(32, int(memory_mb)) * 1024 * 1024
    cpu = max(1, int(cpu_seconds) + 1)
    _set_limit(resource, "RLIMIT_AS", memory_bytes)
    _set_limit(resource, "RLIMIT_DATA", memory_bytes)
    _set_limit(resource, "RLIMIT_CPU", cpu, cpu + 1)
    _set_limit(resource, "RLIMIT_CORE", 0)
    _set_limit(resource, "RLIMIT_FSIZE", 1_000_000)
    _set_limit(resource, "RLIMIT_NOFILE", 32)
    _set_limit(resource, "RLIMIT_NPROC", 32)


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        raise SystemExit("sandbox requires a verifier path")
    verifier = args[0]
    memory_mb = int(os.environ.get("HTSEV_MEM_MB", "256"))
    cpu_seconds = float(os.environ.get("HTSEV_CPU_SEC", "2"))
    apply_limits(memory_mb, cpu_seconds)
    sys.argv = [verifier, *args[1:]]
    runpy.run_path(verifier, run_name="__main__")


if __name__ == "__main__":
    main()
