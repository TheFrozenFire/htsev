"""Pluggable solver backends for evaluation."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from htsev.bundle import ProblemBundle, read_case
from htsev.llm import LLMClient, LLMError, LLMMessage, extract_json_object


@dataclass
class SolveResult:
    candidate_raw: str | None
    candidate: Any | None
    latency_seconds: float
    timed_out: bool = False
    error: str | None = None
    backend: str = ""
    notes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_raw": self.candidate_raw,
            "latency_seconds": self.latency_seconds,
            "timed_out": self.timed_out,
            "error": self.error,
            "backend": self.backend,
            "notes": dict(self.notes),
        }


class Solver(Protocol):
    name: str

    def solve(self, bundle: ProblemBundle, timeout_seconds: float) -> SolveResult:
        ...


def _json_result(backend: str, payload: Any, started: float, notes: dict[str, Any] | None = None) -> SolveResult:
    raw = json.dumps(payload)
    return SolveResult(
        candidate_raw=raw,
        candidate=payload,
        latency_seconds=time.perf_counter() - started,
        backend=backend,
        notes=notes or {},
    )


class OracleSolver:
    """Returns the first embedded valid witness. Used to test the harness."""

    name = "oracle"

    def solve(self, bundle: ProblemBundle, timeout_seconds: float) -> SolveResult:
        started = time.perf_counter()
        if bundle.spec.soundness is None or not bundle.spec.soundness.valid:
            return SolveResult(
                candidate_raw=None,
                candidate=None,
                latency_seconds=time.perf_counter() - started,
                error="no valid witness in bundle",
                backend=self.name,
            )
        loaded = read_case(bundle, bundle.spec.soundness.valid[0])
        return SolveResult(
            candidate_raw=loaded.raw,
            candidate=loaded.value,
            latency_seconds=time.perf_counter() - started,
            backend=self.name,
        )


class NaiveSolver:
    """Emits a trivial empty candidate that a sound verifier must reject."""

    name = "naive"

    def solve(self, bundle: ProblemBundle, timeout_seconds: float) -> SolveResult:
        started = time.perf_counter()
        payload: dict[str, Any] = {}
        return _json_result(self.name, payload, started, notes={"strategy": "empty-object"})


class BaselineSolver:
    """Cheap offline heuristics. May solve small tier-1 instances and miss harder ones."""

    name = "baseline"

    def solve(self, bundle: ProblemBundle, timeout_seconds: float) -> SolveResult:
        started = time.perf_counter()
        family = str(bundle.spec.metadata.get("family") or "")
        instance = bundle.spec.metadata.get("instance") or {}
        deadline = started + timeout_seconds
        try:
            if family == "balanced_partition" or bundle.spec.id.startswith("t1-balanced"):
                payload = _solve_partition(bundle, instance, deadline)
            elif family == "hop_sequence" or bundle.spec.id.startswith("t1-hop"):
                payload = _solve_sequence(instance, deadline)
            elif family == "independent_set" or bundle.spec.id.startswith("t2-independent"):
                payload = _greedy_independent_set(instance)
            elif family == "nonogram" or bundle.spec.id.startswith("t2-nonogram"):
                payload = {"grid": []}
            elif family == "graph_coloring" or bundle.spec.id.startswith("t2-graph-color"):
                payload = {"colors": []}
            elif family == "hamiltonian_cycle" or bundle.spec.id.startswith("t2-hamiltonian"):
                payload = {"order": []}
            elif family == "wide_subset_sum" or bundle.spec.id.startswith("t3-wide"):
                payload = {"indices": [0]}
            elif family == "knapsack" or bundle.spec.id.startswith("t3-knapsack"):
                payload = {"indices": [0]}
            else:
                payload = {}
        except TimeoutError:
            return SolveResult(
                candidate_raw=None,
                candidate=None,
                latency_seconds=time.perf_counter() - started,
                timed_out=True,
                backend=self.name,
            )
        if time.perf_counter() > deadline:
            return SolveResult(
                candidate_raw=None,
                candidate=None,
                latency_seconds=time.perf_counter() - started,
                timed_out=True,
                backend=self.name,
            )
        return _json_result(self.name, payload, started, notes={"family": family or bundle.spec.category})


class LLMSolver:
    """Asks an LLM to emit a JSON witness from the natural-language prompt."""

    name = "llm"

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def solve(self, bundle: ProblemBundle, timeout_seconds: float) -> SolveResult:
        started = time.perf_counter()
        prompt = (
            "Solve the problem and return only a JSON witness.\n\n"
            f"Title: {bundle.spec.title}\n"
            f"Tier: {bundle.spec.tier}\n"
            f"Prompt:\n{bundle.spec.prompt}\n\n"
            f"Solution format:\n{bundle.spec.solution_format}\n"
        )
        try:
            text = self.client.complete(
                [
                    LLMMessage(
                        role="system",
                        content="Return only the JSON witness for the requested solution format.",
                    ),
                    LLMMessage(role="user", content=prompt),
                ]
            )
            payload = extract_json_object(text)
        except (LLMError, json.JSONDecodeError, ValueError) as exc:
            latency = time.perf_counter() - started
            timed_out = latency > timeout_seconds
            return SolveResult(
                candidate_raw=None,
                candidate=None,
                latency_seconds=latency,
                timed_out=timed_out,
                error=None if timed_out else str(exc),
                backend=self.name,
            )
        latency = time.perf_counter() - started
        if latency > timeout_seconds:
            return SolveResult(
                candidate_raw=None,
                candidate=None,
                latency_seconds=latency,
                timed_out=True,
                backend=self.name,
            )
        return SolveResult(
            candidate_raw=json.dumps(payload),
            candidate=payload,
            latency_seconds=latency,
            backend=self.name,
        )


def _solve_partition(bundle: ProblemBundle, instance: dict[str, Any], deadline: float) -> dict[str, Any]:
    numbers = list(instance.get("numbers") or [])
    must_a = instance.get("must_a")
    must_b = instance.get("must_b")
    if not numbers:
        # Seed prompt fallback: parse nothing, return empty.
        return {"A": [], "B": []}
    n = len(numbers)
    half = n // 2
    # Exhaustive search over combinations for the small tier-1 instance.
    from itertools import combinations

    for combo in combinations(range(n), half):
        if time.perf_counter() > deadline:
            raise TimeoutError
        side_a = [numbers[i] for i in combo]
        side_b = [numbers[i] for i in range(n) if i not in combo]
        if must_a is not None and must_a not in side_a:
            continue
        if must_b is not None and must_b not in side_b:
            continue
        if abs(sum(side_a) - sum(side_b)) <= 1:
            return {"A": side_a, "B": side_b}
    return {"A": [], "B": []}


def _solve_sequence(instance: dict[str, Any], deadline: float) -> dict[str, Any]:
    primes = set(instance.get("primes") or [2, 3, 5, 7, 11, 13])
    domain_max = int(instance.get("domain_max") or 15)
    length = int(instance.get("length") or 6)
    start = int(instance.get("start") or 2)
    end = int(instance.get("end") or 14)
    min_gap = int(instance.get("min_gap") or 4)
    target_sum = int(instance.get("target_sum") or 48)
    domain = list(range(1, domain_max + 1))

    def bt(path: list[int]) -> list[int] | None:
        if time.perf_counter() > deadline:
            raise TimeoutError
        if len(path) == length:
            if path[-1] == end and sum(path) == target_sum and sum(1 for x in path if x in primes) >= 2:
                return list(path)
            return None
        for value in domain:
            if value in path:
                continue
            if abs(value - path[-1]) < min_gap:
                continue
            path.append(value)
            found = bt(path)
            path.pop()
            if found is not None:
                return found
        return None

    found = bt([start])
    return {"sequence": found or []}


def _greedy_independent_set(instance: dict[str, Any]) -> dict[str, Any]:
    n = int(instance.get("n") or 0)
    edges = instance.get("edges") or []
    if n <= 0:
        return {"vertices": []}
    adj = [set() for _ in range(n)]
    for a, b in edges:
        adj[int(a)].add(int(b))
        adj[int(b)].add(int(a))
    remaining = set(range(n))
    chosen: list[int] = []
    while remaining:
        vertex = min(remaining, key=lambda v: (len(adj[v] & remaining), v))
        chosen.append(vertex)
        remaining.remove(vertex)
        remaining -= adj[vertex]
    return {"vertices": chosen}


SOLVERS = {
    "oracle": OracleSolver,
    "naive": NaiveSolver,
    "baseline": BaselineSolver,
}


def build_solver(name: str, llm_client: LLMClient | None = None) -> Solver:
    if name == "llm":
        if llm_client is None:
            raise ValueError("llm solver requires an LLM client")
        return LLMSolver(llm_client)
    if name not in SOLVERS:
        raise KeyError(f"unknown solver {name!r}; choose from oracle, naive, baseline, llm")
    return SOLVERS[name]()
