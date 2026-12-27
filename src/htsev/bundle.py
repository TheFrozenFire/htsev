"""On-disk problem bundle layout and loading."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from htsev.schema import ProblemSpec, SchemaError, SoundnessCase

PROBLEM_FILENAME = "problem.json"
VERIFIER_FILENAME = "verifier.py"


@dataclass(frozen=True)
class LoadedCase:
    spec: SoundnessCase
    raw: str
    value: Any | None


@dataclass(frozen=True)
class ProblemBundle:
    root: Path
    spec: ProblemSpec
    verifier_path: Path

    @property
    def id(self) -> str:
        return self.spec.id


def default_suite_dir() -> Path:
    return Path(__file__).resolve().parent / "data" / "problems"


def load_spec(path: Path) -> ProblemSpec:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SchemaError(f"{path} is not valid JSON: {exc}") from exc
    return ProblemSpec.from_dict(data)


def load_bundle(path: Path) -> ProblemBundle:
    root = path.resolve()
    spec_path = root / PROBLEM_FILENAME
    verifier_path = root / VERIFIER_FILENAME
    if not spec_path.is_file():
        raise FileNotFoundError(f"missing {PROBLEM_FILENAME} in {root}")
    if not verifier_path.is_file():
        raise FileNotFoundError(f"missing {VERIFIER_FILENAME} in {root}")
    spec = load_spec(spec_path)
    if spec.id != root.name:
        raise SchemaError(f"problem id {spec.id!r} does not match directory {root.name!r}")
    if spec.soundness is None:
        raise SchemaError(f"{spec.id} is missing soundness cases")
    return ProblemBundle(root=root, spec=spec, verifier_path=verifier_path)


def iter_suite(suite_dir: Path | None = None) -> Iterator[ProblemBundle]:
    root = (suite_dir or default_suite_dir()).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"suite directory not found: {root}")
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / PROBLEM_FILENAME).is_file():
            yield load_bundle(child)


def load_suite(suite_dir: Path | None = None) -> list[ProblemBundle]:
    return list(iter_suite(suite_dir))


def get_problem(problem_id: str, suite_dir: Path | None = None) -> ProblemBundle:
    root = (suite_dir or default_suite_dir()).resolve()
    return load_bundle(root / problem_id)


def read_case(bundle: ProblemBundle, case: SoundnessCase) -> LoadedCase:
    path = (bundle.root / case.path).resolve()
    if bundle.root not in path.parents and path != bundle.root:
        raise SchemaError(f"case path escapes bundle: {case.path}")
    if not path.is_file():
        raise FileNotFoundError(f"missing case file {case.path} for {bundle.id}")
    raw = path.read_text(encoding="utf-8")
    value: Any | None
    if case.encoding == "json":
        try:
            value = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            value = None
    else:
        value = None
    return LoadedCase(spec=case, raw=raw, value=value)


def write_bundle(
    dest_root: Path,
    spec: ProblemSpec,
    verifier_source: str,
    files: dict[str, str],
) -> Path:
    """Write a complete problem bundle. `files` maps relative paths to text."""
    bundle_dir = dest_root / spec.id
    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / PROBLEM_FILENAME).write_text(
        json.dumps(spec.to_dict(), indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    (bundle_dir / VERIFIER_FILENAME).write_text(verifier_source, encoding="utf-8")
    for relative, content in files.items():
        path = bundle_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return bundle_dir


def candidate_stdin(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)
