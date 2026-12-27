"""Restore packaged seed problems and static files on an in-memory filesystem."""

from __future__ import annotations

from pathlib import Path


def materialize_packaged_files() -> None:
    import htsev.bundle as bundle

    seed = Path(bundle.__file__).resolve().parent / "data" / "problems"
    web_root = Path(__file__).resolve().parent
    static = web_root / "static"
    if (seed / "t1-balanced-partition" / "problem.json").is_file() and (static / "index.html").is_file():
        return
    from htsev.web.packed_data import FILES

    data_root = seed.parent
    for relative, content in FILES.items():
        if relative.startswith("problems/"):
            target = data_root / relative
        elif relative.startswith("static/"):
            target = web_root / relative
        else:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file():
            target.write_text(content, encoding="utf-8")
