"""In-process catalog of seed and generated problem bundles."""

from __future__ import annotations

import os
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from htsev.bundle import ProblemBundle, default_suite_dir, load_bundle, load_suite, read_case
from htsev.schema import SchemaError
from htsev.web.blocking import resolve, run_blocking
from htsev.web.store import DurableStore

PROBLEM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
HIDDEN_PREFIX = "cap-"
MAX_GENERATED_BUNDLES = int(os.environ.get("HTSEV_MAX_GENERATED_BUNDLES", "48"))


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

    def is_hidden(self, problem_id: str) -> bool:
        return run_blocking(self.ais_hidden(problem_id))

    async def ais_hidden(self, problem_id: str) -> bool:
        if problem_id.startswith(HIDDEN_PREFIX):
            return True
        if self.store is not None and await resolve(self.store.bundle_hidden(problem_id)):
            return True
        return False

    def list_bundles(self, *, include_hidden: bool = False) -> list[tuple[ProblemBundle, str]]:
        return run_blocking(self.alist_bundles(include_hidden=include_hidden))

    async def alist_bundles(self, *, include_hidden: bool = False) -> list[tuple[ProblemBundle, str]]:
        items: list[tuple[ProblemBundle, str]] = []
        for bundle in load_suite(self.seed_dir):
            items.append((bundle, "seed"))
        seen = {bundle.id for bundle, _origin in items}
        if self.generated_dir.is_dir():
            for child in sorted(self.generated_dir.iterdir()):
                if child.is_dir() and (child / "problem.json").is_file():
                    if not include_hidden and await self.ais_hidden(child.name):
                        continue
                    items.append((load_bundle(child), "generated"))
                    seen.add(child.name)
        if include_hidden and self.store is not None:
            for problem_id, hidden, _created in await resolve(self.store.list_bundles()):
                if problem_id in seen:
                    continue
                if hidden or problem_id.startswith(HIDDEN_PREFIX):
                    try:
                        items.append(await self.aget(problem_id, include_hidden=True))
                    except FileNotFoundError:
                        continue
        return items

    def get(self, problem_id: str, *, include_hidden: bool = True) -> tuple[ProblemBundle, str]:
        return run_blocking(self.aget(problem_id, include_hidden=include_hidden))

    async def aget(self, problem_id: str, *, include_hidden: bool = True) -> tuple[ProblemBundle, str]:
        if not PROBLEM_ID_RE.match(problem_id):
            raise FileNotFoundError(problem_id)
        if not include_hidden and await self.ais_hidden(problem_id):
            raise FileNotFoundError(problem_id)
        seed_path = self.seed_dir / problem_id
        if seed_path.is_dir():
            return load_bundle(seed_path), "seed"
        generated_path = self.generated_dir / problem_id
        if generated_path.is_dir() and (generated_path / "problem.json").is_file():
            return load_bundle(generated_path), "generated"
        if self.store is not None:
            files = await resolve(self.store.load_bundle(problem_id))
            if files:
                self._materialize(problem_id, files)
                return load_bundle(generated_path), "generated"
        raise FileNotFoundError(problem_id)

    def persist_generated(self, problem_id: str, *, hidden: bool = False) -> None:
        run_blocking(self.apersist_generated(problem_id, hidden=hidden))

    async def apersist_generated(self, problem_id: str, *, hidden: bool = False) -> None:
        if self.store is None:
            return
        root = self.generated_dir / problem_id
        if not root.is_dir():
            return
        files: dict[str, str] = {}
        for path in root.rglob("*"):
            if path.is_file():
                files[str(path.relative_to(root))] = path.read_text(encoding="utf-8")
        await resolve(
            self.store.save_bundle(problem_id, files, hidden=hidden or problem_id.startswith(HIDDEN_PREFIX))
        )

    def prune_generated(self, *, keep_ids: set[str] | None = None) -> None:
        run_blocking(self.aprune_generated(keep_ids=keep_ids))

    async def aprune_generated(self, *, keep_ids: set[str] | None = None) -> None:
        keep = set(keep_ids or ())
        entries: list[tuple[float, str]] = []
        if self.generated_dir.is_dir():
            for child in self.generated_dir.iterdir():
                if child.is_dir() and (child / "problem.json").is_file():
                    entries.append((child.stat().st_mtime, child.name))
        if self.store is not None:
            for problem_id, _hidden, created_at in await resolve(self.store.list_bundles()):
                if problem_id not in {item[1] for item in entries}:
                    entries.append((created_at, problem_id))
        entries.sort()
        overflow = max(0, len(entries) - MAX_GENERATED_BUNDLES)
        removed = 0
        for _stamp, problem_id in entries:
            if removed >= overflow:
                break
            if problem_id in keep:
                continue
            await self._adelete_generated(problem_id)
            removed += 1

    async def _adelete_generated(self, problem_id: str) -> None:
        root = self.generated_dir / problem_id
        if root.is_dir():
            shutil.rmtree(root, ignore_errors=True)
        if self.store is not None:
            await resolve(self.store.delete_bundle(problem_id))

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
