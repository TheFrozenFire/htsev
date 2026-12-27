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


def _allow_installed_verifier_deps() -> None:
    """Expose interpreter site-packages so allowlisted verifier deps can import.

    The parent launches this process with ``python -I``, which drops user site
    and PYTHONPATH, and the runner also points HOME at a temporary directory.
    Argon2id PoW verifiers need ``argon2-cffi`` from the same environment that
    installed htsev, so the parent passes those paths in HTSEV_SITE_PATHS.
    """
    candidates = [part for part in os.environ.get("HTSEV_SITE_PATHS", "").split(os.pathsep) if part]
    try:
        import site
    except ImportError:
        site = None
    if site is not None:
        getsitepackages = getattr(site, "getsitepackages", None)
        if callable(getsitepackages):
            candidates.extend(getsitepackages())
        getusersitepackages = getattr(site, "getusersitepackages", None)
        if callable(getusersitepackages):
            candidates.append(getusersitepackages())
    for path in candidates:
        if path and path not in sys.path:
            sys.path.append(path)


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        raise SystemExit("sandbox requires a verifier path")
    verifier = args[0]
    memory_mb = int(os.environ.get("HTSEV_MEM_MB", "256"))
    cpu_seconds = float(os.environ.get("HTSEV_CPU_SEC", "2"))
    apply_limits(memory_mb, cpu_seconds)
    _allow_installed_verifier_deps()
    sys.argv = [verifier, *args[1:]]
    runpy.run_path(verifier, run_name="__main__")


if __name__ == "__main__":
    main()
