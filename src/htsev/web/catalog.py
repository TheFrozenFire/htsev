"""In-process catalog of seed and generated problem bundles."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from htsev.bundle import ProblemBundle, default_suite_dir, load_bundle, load_suite, read_case
from htsev.schema import SchemaError
from htsev.web.store import DurableStore

PROBLEM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")


class Catalog:
    def __init__(
        self,
        generated_dir: Path,
        seed_dir: Path | None = None,
        store: DurableStore | None = None,
    ) -> None:
        self.seed_dir = (seed_dir or default_suite_dir()).resolve()
        self.generated_dir = generated_dir.resolve()
        self.generated_dir.mkdir(parents=True, exist_ok=True)
        self.store = store
        self._lock = threading.Lock()

    def list_bundles(self) -> list[tuple[ProblemBundle, str]]:
        items: list[tuple[ProblemBundle, str]] = []
        for bundle in load_suite(self.seed_dir):
            items.append((bundle, "seed"))
        if self.generated_dir.is_dir():
            for child in sorted(self.generated_dir.iterdir()):
                if child.is_dir() and (child / "problem.json").is_file():
                    items.append((load_bundle(child), "generated"))
        return items

    def get(self, problem_id: str) -> tuple[ProblemBundle, str]:
        if not PROBLEM_ID_RE.match(problem_id):
            raise FileNotFoundError(problem_id)
        seed_path = self.seed_dir / problem_id
        if seed_path.is_dir():
            return load_bundle(seed_path), "seed"
        generated_path = self.generated_dir / problem_id
        if generated_path.is_dir() and (generated_path / "problem.json").is_file():
            return load_bundle(generated_path), "generated"
        if self.store is not None:
            files = self.store.load_bundle(problem_id)
            if files:
                self._materialize(problem_id, files)
                return load_bundle(generated_path), "generated"
        raise FileNotFoundError(problem_id)

    def persist_generated(self, problem_id: str) -> None:
        if self.store is None:
            return
        root = self.generated_dir / problem_id
        if not root.is_dir():
            return
        files: dict[str, str] = {}
        for path in root.rglob("*"):
            if path.is_file():
                files[str(path.relative_to(root))] = path.read_text(encoding="utf-8")
        self.store.save_bundle(problem_id, files)

    def _materialize(self, problem_id: str, files: dict[str, str]) -> None:
        root = self.generated_dir / problem_id
        root.mkdir(parents=True, exist_ok=True)
        for relative, content in files.items():
            target = (root / relative).resolve()
            if root.resolve() not in target.parents and target != root.resolve():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

    def unique_id(self, preferred: str) -> str:
        base = preferred if PROBLEM_ID_RE.match(preferred) else "generated-problem"
        candidate = base
        index = 2
        existing = {bundle.id for bundle, _ in self.list_bundles()}
        while candidate in existing:
            candidate = f"{base}-{index}"
            index += 1
        return candidate

    def summary(self, bundle: ProblemBundle, source: str) -> dict[str, Any]:
        return {
            "id": bundle.id,
            "title": bundle.spec.title,
            "tier": bundle.spec.tier,
            "category": bundle.spec.category,
            "source": source,
            "family": bundle.spec.metadata.get("family"),
        }

    def detail(self, bundle: ProblemBundle, source: str) -> dict[str, Any]:
        if bundle.spec.soundness is None:
            raise SchemaError(f"{bundle.id} is missing soundness cases")
        cases = {"valid": [], "invalid": []}
        for case in bundle.spec.soundness.valid:
            loaded = read_case(bundle, case)
            cases["valid"].append(
                {
                    "id": case.id,
                    "kind": "valid",
                    "encoding": case.encoding,
                    "raw": loaded.raw,
                }
            )
        for case in bundle.spec.soundness.invalid:
            loaded = read_case(bundle, case)
            cases["invalid"].append(
                {
                    "id": case.id,
                    "kind": case.kind,
                    "encoding": case.encoding,
                    "raw": loaded.raw,
                }
            )
        return {
            **self.summary(bundle, source),
            "prompt": bundle.spec.prompt,
            "solution_format": bundle.spec.solution_format,
            "limits": {
                "verifier": bundle.spec.verifier_limits.to_dict(),
                "solver": bundle.spec.solver_limits.to_dict(),
            },
            "metadata": dict(bundle.spec.metadata),
            "verifier_source": bundle.verifier_path.read_text(encoding="utf-8"),
            "cases": cases,
        }

    def lock(self) -> threading.Lock:
        return self._lock
