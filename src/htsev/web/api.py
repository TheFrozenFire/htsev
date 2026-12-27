"""JSON API handlers backed by the real htsev engine."""

from __future__ import annotations

import json
import secrets
from typing import Any

from htsev.bundle import read_case
from htsev.captcha import CaptchaError, ChallengeStore
from htsev.evaluate.harness import evaluate_suite
from htsev.evaluate.solvers import build_solver
from htsev.generate.pipeline import GenerateRequest, generate_problems
from htsev.generate.templates import FAMILIES, FAMILY_TIERS, families_for_tier
from htsev.runner import run_verifier
from htsev.schema import SchemaError
from htsev.soundness import validate_bundle
from htsev.web.catalog import Catalog

MAX_CANDIDATE_CHARS = 64_000
ALLOWED_SOLVERS = ("oracle", "baseline", "naive")


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _require_object(payload: Any) -> dict[str, Any]:
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ApiError(400, "JSON body must be an object")
    return payload


def handle_meta() -> dict[str, Any]:
    families = [
        {"id": name, "tier": FAMILY_TIERS[name]}
        for name in FAMILIES
    ]
    return {
        "name": "htsev",
        "title": "Hard to Solve, Easy to Verify",
        "families": families,
        "solvers": list(ALLOWED_SOLVERS),
        "tiers": [1, 2, 3],
    }


def handle_list(catalog: Catalog, query: dict[str, str]) -> dict[str, Any]:
    tier = query.get("tier")
    category = query.get("category")
    source = query.get("source")
    items = []
    categories = set()
    for bundle, origin in catalog.list_bundles():
        categories.add(bundle.spec.category)
        if tier and str(bundle.spec.tier) != str(tier):
            continue
        if category and bundle.spec.category != category:
            continue
        if source and origin != source:
            continue
        items.append(catalog.summary(bundle, origin))
    return {"problems": items, "categories": sorted(categories)}


def handle_detail(catalog: Catalog, problem_id: str) -> dict[str, Any]:
    try:
        bundle, source = catalog.get(problem_id)
    except FileNotFoundError as exc:
        raise ApiError(404, f"unknown problem {problem_id}") from exc
    return catalog.detail(bundle, source)


def handle_verify(catalog: Catalog, problem_id: str, payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    try:
        bundle, source = catalog.get(problem_id)
    except FileNotFoundError as exc:
        raise ApiError(404, f"unknown problem {problem_id}") from exc

    candidate_raw: str
    case_id = body.get("case_id")
    if case_id:
        if bundle.spec.soundness is None:
            raise ApiError(400, "problem has no soundness cases")
        match = None
        for case in (*bundle.spec.soundness.valid, *bundle.spec.soundness.invalid):
            if case.id == case_id:
                match = case
                break
        if match is None:
            raise ApiError(404, f"unknown case {case_id}")
        candidate_raw = read_case(bundle, match).raw
    else:
        if "candidate" not in body:
            raise ApiError(400, "provide candidate text or case_id")
        candidate = body["candidate"]
        if not isinstance(candidate, str):
            raise ApiError(400, "candidate must be a string")
        candidate_raw = candidate

    if len(candidate_raw) > MAX_CANDIDATE_CHARS:
        raise ApiError(413, "candidate is too large")

    run = run_verifier(bundle, candidate_raw=candidate_raw)
    result = run.to_dict()
    result["latency_ms"] = round(run.latency_seconds * 1000, 3)
    result["problem_id"] = bundle.id
    result["source"] = source
    result["case_id"] = case_id
    return result


def handle_soundness(catalog: Catalog, problem_id: str | None, payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    repeats = body.get("repeats", 2)
    try:
        repeats = int(repeats)
    except (TypeError, ValueError) as exc:
        raise ApiError(400, "repeats must be an integer") from exc
    if repeats < 1 or repeats > 5:
        raise ApiError(400, "repeats must be between 1 and 5")

    if problem_id:
        try:
            bundle, _source = catalog.get(problem_id)
        except FileNotFoundError as exc:
            raise ApiError(404, f"unknown problem {problem_id}") from exc
        report = validate_bundle(bundle, repeats=repeats)
        data = report.to_dict()
        data["max_verify_latency_ms"] = round(report.max_verify_latency_seconds * 1000, 3)
        for check in data["checks"]:
            if check.get("latency_seconds") is not None:
                check["latency_ms"] = round(check["latency_seconds"] * 1000, 3)
        return {"reports": [data], "ok": report.ok}

    reports = []
    ok = True
    for bundle, _source in catalog.list_bundles():
        report = validate_bundle(bundle, repeats=repeats)
        data = report.to_dict()
        data["max_verify_latency_ms"] = round(report.max_verify_latency_seconds * 1000, 3)
        for check in data["checks"]:
            if check.get("latency_seconds") is not None:
                check["latency_ms"] = round(check["latency_seconds"] * 1000, 3)
        reports.append(data)
        ok = ok and report.ok
    return {"reports": reports, "ok": ok}


def handle_generate(catalog: Catalog, payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    family = body.get("family")
    tier = body.get("tier")
    seed = body.get("seed", 1)
    try:
        seed = int(seed)
    except (TypeError, ValueError) as exc:
        raise ApiError(400, "seed must be an integer") from exc
    if family is not None:
        family = str(family)
        if family not in FAMILIES:
            raise ApiError(400, f"unknown family {family}")
    if tier is not None:
        try:
            tier = int(tier)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "tier must be 1, 2, or 3") from exc
        if tier not in (1, 2, 3):
            raise ApiError(400, "tier must be 1, 2, or 3")
        if family and FAMILY_TIERS[family] != tier:
            raise ApiError(400, "family does not belong to the selected tier")
        if family is None:
            names = families_for_tier(tier)
            family = names[seed % len(names)]
    if family is None:
        family = families_for_tier(None)[seed % len(FAMILIES)]

    with catalog.lock():
        request = GenerateRequest(
            out_dir=catalog.generated_dir,
            count=1,
            seed=seed,
            family=family,
            tier=tier,
            offline=True,
            max_attempts=6,
            repeats=2,
        )
        result = generate_problems(request)
        if not result.ok or not result.items:
            raise ApiError(500, result.errors[0] if result.errors else "generation failed")
        item = result.items[0]
        # Ensure the generated id does not collide with a seed problem.
        bundle, source = catalog.get(item.problem_id)
        detail = catalog.detail(bundle, source)
        return {
            "ok": True,
            "problem": detail,
            "attempts": item.attempts,
            "repaired": item.repaired,
            "report": item.report,
        }


def handle_eval(catalog: Catalog, payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    solvers = body.get("solvers") or list(ALLOWED_SOLVERS)
    if isinstance(solvers, str):
        solvers = [solvers]
    if not isinstance(solvers, list) or not solvers:
        raise ApiError(400, "solvers must be a non-empty list")
    cleaned = []
    for name in solvers:
        if name not in ALLOWED_SOLVERS:
            raise ApiError(400, f"unsupported solver {name}")
        cleaned.append(name)

    problem_id = body.get("problem_id")
    bundles = []
    if problem_id:
        try:
            bundle, _source = catalog.get(str(problem_id))
        except FileNotFoundError as exc:
            raise ApiError(404, f"unknown problem {problem_id}") from exc
        bundles = [bundle]
    else:
        bundles = [bundle for bundle, _source in catalog.list_bundles()]

    reports = []
    for name in cleaned:
        report = evaluate_suite(bundles, build_solver(name))
        data = report.to_dict()
        for item in data["results"]:
            item["solve_latency_ms"] = round(item["solve_latency_seconds"] * 1000, 3)
            if item["verify_latency_seconds"] is not None:
                item["verify_latency_ms"] = round(item["verify_latency_seconds"] * 1000, 3)
            else:
                item["verify_latency_ms"] = None
        reports.append(data)
    return {"reports": reports}


def handle_captcha_issue(store: ChallengeStore, payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    family = body.get("family")
    tier = body.get("tier")
    if family is not None:
        family = str(family)
    if tier is not None:
        try:
            tier = int(tier)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "tier must be 1, 2, or 3") from exc
    # The templates are deterministic. A client-supplied seed would recreate the witness.
    seed = secrets.randbits(128)
    try:
        record = store.issue(family=family, tier=tier, seed=seed)
    except CaptchaError as exc:
        raise ApiError(exc.status, exc.message) from exc
    return store.describe(record.challenge_id)


def handle_captcha_show(store: ChallengeStore, challenge_id: str) -> dict[str, Any]:
    try:
        return store.describe(challenge_id)
    except FileNotFoundError as exc:
        raise ApiError(404, f"unknown challenge {challenge_id}") from exc


def handle_captcha_submit(store: ChallengeStore, challenge_id: str, payload: Any) -> dict[str, Any]:
    body = _require_object(payload)
    candidate = body.get("candidate")
    if not isinstance(candidate, str):
        raise ApiError(400, "candidate must be a string")
    if len(candidate) > MAX_CANDIDATE_CHARS:
        raise ApiError(413, "candidate is too large")
    try:
        return store.submit(challenge_id, candidate)
    except CaptchaError as exc:
        raise ApiError(exc.status, exc.message) from exc
    except FileNotFoundError as exc:
        raise ApiError(404, f"unknown challenge {challenge_id}") from exc


def dumps(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, indent=2).encode("utf-8")
