"""Write htsev.web.packed_data so the Worker can restore files with no real disk."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBLEMS = ROOT / "src" / "htsev" / "data" / "problems"
STATIC = ROOT / "src" / "htsev" / "web" / "static"
TARGET = ROOT / "src" / "htsev" / "web" / "packed_data.py"


def _collect(root: Path, prefix: str) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            files[f"{prefix}/{path.relative_to(root).as_posix()}"] = path.read_text(encoding="utf-8")
    return files


def main() -> None:
    files = _collect(PROBLEMS, "problems")
    files.update(_collect(STATIC, "static"))
    TARGET.write_text(f"FILES = {files!r}\n", encoding="utf-8")
    print(f"wrote {TARGET} ({len(files)} files)")


if __name__ == "__main__":
    main()
