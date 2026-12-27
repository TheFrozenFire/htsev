"""generate -> validate -> repair/retry -> save pipeline."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from htsev.bundle import load_bundle, write_bundle
from htsev.generate.templates import (
    FAMILIES,
    GeneratedProblem,
    OfflineTemplateGenerator,
    families_for_tier,
)
from htsev.llm import LLMClient, LLMError, LLMMessage, extract_json_object
from htsev.schema import ProblemSpec, SchemaError
from htsev.soundness import SoundnessReport, validate_bundle


@dataclass
class GenerateRequest:
    out_dir: Path
    count: int = 1
    seed: int = 1
    family: str | None = None
    tier: int | None = None
    offline: bool = True
    max_attempts: int = 6
    repeats: int = 2


@dataclass
class GenerateItemResult:
    problem_id: str
    path: str
    attempts: int
    repaired: bool
    report: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "path": self.path,
            "attempts": self.attempts,
            "repaired": self.repaired,
            "report": self.report,
        }


@dataclass
class GenerateResult:
    ok: bool
    items: list[GenerateItemResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "items": [item.to_dict() for item in self.items],
            "errors": list(self.errors),
        }


LLM_SYSTEM = """You generate Hard-to-Solve, Easy-to-Verify problem bundles.
Return a single JSON object with keys:
- spec: problem.json object using schema_version "1.0"
- verifier_source: complete self-contained Python verifier (stdlib, plus argon2 only for PoW families)
- files: object mapping relative case paths to file contents as strings

The verifier must:
- define verify(candidate) and main()
- read one candidate from stdin and write one JSON object to stdout
- return ok, code, reason, and optional metrics
- use code ok/reject/malformed
- be deterministic, offline, and free of file or network side effects

soundness.valid needs at least one known-valid witness.
soundness.invalid needs multiple cases covering kinds malformed, empty, near_miss, and cheating.
"""


def _materialize(problem: GeneratedProblem, root: Path) -> Path:
    return write_bundle(root, problem.spec, problem.verifier_source, problem.files)


def _validate_generated(problem: GeneratedProblem, repeats: int) -> SoundnessReport:
    with tempfile.TemporaryDirectory(prefix="htsev-gen-") as tmp:
        path = _materialize(problem, Path(tmp))
        bundle = load_bundle(path)
        return validate_bundle(bundle, repeats=repeats)


def _choose_family(request: GenerateRequest, index: int) -> str:
    if request.family:
        if request.family not in FAMILIES:
            raise KeyError(f"unknown family {request.family!r}")
        return request.family
    names = families_for_tier(request.tier)
    if not names:
        raise KeyError(f"no families for tier {request.tier}")
    return names[index % len(names)]


def _offline_problem(family: str, seed: int) -> GeneratedProblem:
    return OfflineTemplateGenerator().generate(family, seed)


def _repair_offline(problem: GeneratedProblem, report: SoundnessReport, seed: int) -> GeneratedProblem:
    family = str(problem.spec.metadata.get("family") or "")
    if family in FAMILIES:
        return OfflineTemplateGenerator().generate(family, seed + 17)
    return problem


def _llm_problem(client: LLMClient, family: str, seed: int, tier: int | None) -> GeneratedProblem:
    user = {
        "task": "generate",
        "family_hint": family,
        "tier_hint": tier,
        "seed": seed,
        "schema_version": "1.0",
    }
    text = client.complete(
        [
            LLMMessage(role="system", content=LLM_SYSTEM),
            LLMMessage(role="user", content=json.dumps(user, indent=2)),
        ]
    )
    return _problem_from_llm_payload(extract_json_object(text))


def _repair_llm(
    client: LLMClient,
    problem: GeneratedProblem,
    report: SoundnessReport,
) -> GeneratedProblem:
    payload = {
        "task": "repair",
        "spec": problem.spec.to_dict(),
        "verifier_source": problem.verifier_source,
        "files": problem.files,
        "soundness_report": report.to_dict(),
    }
    text = client.complete(
        [
            LLMMessage(role="system", content=LLM_SYSTEM),
            LLMMessage(
                role="user",
                content="Repair this bundle so every soundness check passes.\n"
                + json.dumps(payload),
            ),
        ]
    )
    return _problem_from_llm_payload(extract_json_object(text))


def _problem_from_llm_payload(payload: dict[str, Any]) -> GeneratedProblem:
    try:
        spec = ProblemSpec.from_dict(payload["spec"])
        verifier_source = str(payload["verifier_source"])
        files_raw = payload["files"]
    except (KeyError, TypeError, SchemaError) as exc:
        raise LLMError(f"LLM payload missing required bundle fields: {exc}") from exc
    if not isinstance(files_raw, dict) or not files_raw:
        raise LLMError("LLM payload files must be a non-empty object")
    files = {str(path): str(content) for path, content in files_raw.items()}
    return GeneratedProblem(spec=spec, verifier_source=verifier_source, files=files)


def generate_problems(
    request: GenerateRequest,
    *,
    llm_client: LLMClient | None = None,
) -> GenerateResult:
    request.out_dir.mkdir(parents=True, exist_ok=True)
    result = GenerateResult(ok=True)
    for index in range(request.count):
        family = _choose_family(request, index)
        seed = request.seed + index
        problem: GeneratedProblem | None = None
        report: SoundnessReport | None = None
        repaired = False
        last_error = ""
        for attempt in range(1, request.max_attempts + 1):
            try:
                if problem is None:
                    if request.offline:
                        problem = _offline_problem(family, seed + attempt - 1)
                    else:
                        if llm_client is None:
                            raise LLMError("LLM generation requested but no client was provided")
                        problem = _llm_problem(llm_client, family, seed, request.tier)
                report = _validate_generated(problem, repeats=request.repeats)
                if report.ok:
                    path = _materialize(problem, request.out_dir)
                    result.items.append(
                        GenerateItemResult(
                            problem_id=problem.spec.id,
                            path=str(path),
                            attempts=attempt,
                            repaired=repaired,
                            report=report.to_dict(),
                        )
                    )
                    break
                repaired = True
                if request.offline:
                    problem = _repair_offline(problem, report, seed + attempt)
                else:
                    assert llm_client is not None
                    problem = _repair_llm(llm_client, problem, report)
            except (LLMError, SchemaError, KeyError, OSError, ValueError) as exc:
                last_error = str(exc)
                problem = None
                repaired = True
        else:
            result.ok = False
            detail = last_error or (report.summary() if report is not None else "generation failed")
            result.errors.append(f"{family} seed={seed}: {detail}")
    return result
