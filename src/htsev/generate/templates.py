"""Offline parametric problem families used when no LLM key is available."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Any, Callable

from htsev.schema import SCHEMA_VERSION, ProblemSpec, ResourceLimits, SoundnessCase, SoundnessSpec

VERIFIER_PRELUDE = '''\
"""Self-contained deterministic verifier. Reads one candidate from stdin."""
import json
import sys

def _result(ok, code, reason, metrics=None):
    return {"ok": ok, "code": code, "reason": reason, "metrics": metrics or {}}

def accept(reason, metrics=None):
    return _result(True, "ok", reason, metrics)

def reject(reason, metrics=None):
    return _result(False, "reject", reason, metrics)

def malformed(reason, metrics=None):
    return _result(False, "malformed", reason, metrics)

def main():
    raw = sys.stdin.read()
    if raw is None or not str(raw).strip():
        json.dump(malformed("empty stdin"), sys.stdout)
        return
    try:
        candidate = json.loads(raw)
    except json.JSONDecodeError as exc:
        json.dump(malformed("invalid json: %s" % exc), sys.stdout)
        return
    json.dump(verify(candidate), sys.stdout)

'''

VERIFIER_EPILOGUE = '''
if __name__ == "__main__":
    main()
'''


@dataclass
class GeneratedProblem:
    spec: ProblemSpec
    verifier_source: str
    files: dict[str, str]


def _limits(tier: int) -> tuple[ResourceLimits, ResourceLimits]:
    if tier == 1:
        return (
            ResourceLimits(timeout_seconds=2.0, memory_mb=256),
            ResourceLimits(timeout_seconds=10.0, memory_mb=512),
        )
    if tier == 2:
        return (
            ResourceLimits(timeout_seconds=2.0, memory_mb=256),
            ResourceLimits(timeout_seconds=8.0, memory_mb=512),
        )
    return (
        ResourceLimits(timeout_seconds=2.0, memory_mb=256),
        ResourceLimits(timeout_seconds=6.0, memory_mb=512),
    )


def _dump(value: Any) -> str:
    return json.dumps(value, indent=2) + "\n"


def _soundness(
    valid_path: str,
    invalid: list[tuple[str, str, str, str]],
) -> tuple[SoundnessSpec, dict[str, str]]:
    files: dict[str, str] = {}
    invalid_cases = []
    for case_id, path, encoding, kind in invalid:
        invalid_cases.append(SoundnessCase(id=case_id, path=path, encoding=encoding, kind=kind))
    spec = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path=valid_path, encoding="json"),),
        invalid=tuple(invalid_cases),
    )
    return spec, files


def _spec(
    *,
    problem_id: str,
    title: str,
    tier: int,
    category: str,
    prompt: str,
    solution_format: str,
    metadata: dict[str, Any],
    soundness: SoundnessSpec,
    verifier_limits: ResourceLimits | None = None,
    solver_limits: ResourceLimits | None = None,
) -> ProblemSpec:
    default_verifier, default_solver = _limits(tier)
    verifier_limits = verifier_limits or default_verifier
    solver_limits = solver_limits or default_solver
    return ProblemSpec(
        schema_version=SCHEMA_VERSION,
        id=problem_id,
        title=title,
        tier=tier,
        category=category,
        prompt=prompt,
        solution_format=solution_format,
        verifier_limits=verifier_limits,
        solver_limits=solver_limits,
        metadata=metadata,
        soundness=soundness,
    )


def generate_balanced_partition(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    n = 10
    values = rng.sample(range(2, 30), n)
    # Force a feasible witness by planting two sides.
    left = sorted(values[: n // 2])
    right = sorted(values[n // 2 :])
    # Repair sums to differ by at most 1 by moving the search to a constructed list.
    # Rebuild from a known partition with distinct values.
    pool = list(range(3, 40))
    rng.shuffle(pool)
    left = []
    right = []
    for value in pool:
        if len(left) < 5 and (sum(left) <= sum(right) or len(right) == 5):
            left.append(value)
        elif len(right) < 5:
            right.append(value)
        if len(left) == 5 and len(right) == 5:
            break
    # Adjust last elements if imbalance is large: swap search.
    numbers = left + right
    target_left = left[0]
    target_right = right[0]
    # If sums differ by more than 1, swap a pair.
    for _ in range(200):
        if abs(sum(left) - sum(right)) <= 1:
            break
        i = rng.randrange(5)
        j = rng.randrange(5)
        left[i], right[j] = right[j], left[i]
    if abs(sum(left) - sum(right)) > 1:
        # Deterministic fallback instance with a known witness.
        numbers = [4, 7, 11, 3, 8, 15, 6, 9, 2, 13]
        left = [2, 4, 7, 11, 15]
        right = [3, 6, 8, 9, 13]
        rng.shuffle(numbers)
        rng.shuffle(left)
        rng.shuffle(right)
        target_left, target_right = 15, 13
    else:
        target_left = left[0]
        target_right = right[0]
        numbers = left + right
        rng.shuffle(numbers)
        rng.shuffle(left)
        rng.shuffle(right)

    pid = problem_id or f"gen-t1-partition-{seed}"
    prompt = (
        "Partition the integers {numbers} into two sets A and B such that:\n"
        "- every number appears in exactly one set;\n"
        "- A and B have the same cardinality;\n"
        "- |sum(A) - sum(B)| <= 1;\n"
        "- A contains {must_a};\n"
        "- B contains {must_b}.\n"
        "Return the two sets."
    ).format(numbers=numbers, must_a=target_left, must_b=target_right)
    solution_format = (
        'JSON object {"A": [int, ...], "B": [int, ...]}. '
        "Each list is a set of distinct integers from the instance."
    )
    verifier = VERIFIER_PRELUDE + f"""
NUMBERS = {numbers!r}
MUST_A = {target_left}
MUST_B = {target_right}

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "A" not in candidate or "B" not in candidate:
        return malformed("candidate must contain keys A and B")
    side_a = candidate["A"]
    side_b = candidate["B"]
    if not isinstance(side_a, list) or not isinstance(side_b, list):
        return malformed("A and B must be lists")
    if not side_a and not side_b:
        return reject("empty partition")
    if any(type(x) is not int for x in side_a + side_b):
        return malformed("A and B must contain integers")
    if len(side_a) != len(set(side_a)) or len(side_b) != len(set(side_b)):
        return reject("duplicate values inside a side")
    if set(side_a) & set(side_b):
        return reject("A and B overlap")
    if sorted(side_a + side_b) != sorted(NUMBERS):
        return reject("A and B must partition the instance numbers exactly")
    if len(side_a) != len(side_b):
        return reject("A and B must have equal cardinality")
    if MUST_A not in side_a:
        return reject("A must contain %s" % MUST_A)
    if MUST_B not in side_b:
        return reject("B must contain %s" % MUST_B)
    sum_a = sum(side_a)
    sum_b = sum(side_b)
    if abs(sum_a - sum_b) > 1:
        return reject("side sums differ by more than 1", {{"sum_a": sum_a, "sum_b": sum_b}})
    return accept("balanced partition", {{"sum_a": sum_a, "sum_b": sum_b, "size": len(side_a)}})
""" + VERIFIER_EPILOGUE

    witness = {"A": left, "B": right}
    near = {"A": list(left), "B": list(right)}
    # Swap two non-required values if possible to break the sum.
    swap_a = next(x for x in near["A"] if x != target_left)
    swap_b = next(x for x in near["B"] if x != target_right)
    near["A"] = [swap_b if x == swap_a else x for x in near["A"]]
    near["B"] = [swap_a if x == swap_b else x for x in near["B"]]
    files = {
        "cases/valid/witness.json": _dump(witness),
        "cases/invalid/empty.json": _dump({"A": [], "B": []}),
        "cases/invalid/malformed.json": _dump({"left": left, "right": right}),
        "cases/invalid/near_miss.json": _dump(near),
        "cases/invalid/cheat.json": _dump({"A": numbers, "B": []}),
        "cases/invalid/not_json.txt": "A={0}; B={1}\n".format(left, right),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-keys", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="near-miss-swap", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="all-in-a", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(
                id="plain-text",
                path="cases/invalid/not_json.txt",
                encoding="raw",
                kind="malformed",
            ),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Balanced partition with side constraints",
        tier=1,
        category="constraint",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "balanced_partition",
            "seed": seed,
            "tags": ["partition", "sums"],
            "instance": {"numbers": numbers, "must_a": target_left, "must_b": target_right},
        },
        soundness=soundness,
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


def generate_hop_sequence(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    # Search a short constrained sequence; fall back to a known witness.
    witness = None
    domain = list(range(1, 16))
    start, end, length, min_gap, target_sum = 2, 14, 6, 4, 48
    primes = {2, 3, 5, 7, 11, 13}

    def search() -> list[int] | None:
        found: list[int] | None = None

        def bt(path: list[int]) -> None:
            nonlocal found
            if found is not None:
                return
            if len(path) == length:
                if (
                    path[-1] == end
                    and sum(path) == target_sum
                    and sum(1 for x in path if x in primes) >= 2
                ):
                    found = list(path)
                return
            choices = domain[:]
            rng.shuffle(choices)
            for value in choices:
                if value in path:
                    continue
                if abs(value - path[-1]) < min_gap:
                    continue
                path.append(value)
                bt(path)
                path.pop()

        bt([start])
        return found

    witness = search()
    if witness is None:
        witness = [2, 6, 11, 5, 10, 14]

    pid = problem_id or f"gen-t1-sequence-{seed}"
    prompt = (
        "Find a sequence of {length} distinct integers from 1 to 15 such that:\n"
        "- the first value is {start} and the last value is {end};\n"
        "- consecutive values differ by at least {min_gap};\n"
        "- the values sum to {target_sum};\n"
        "- at least two values are prime.\n"
        "Return the sequence in order."
    ).format(
        length=length,
        start=start,
        end=end,
        min_gap=min_gap,
        target_sum=target_sum,
    )
    solution_format = 'JSON object {"sequence": [int, ...]} with exactly the required length.'
    verifier = VERIFIER_PRELUDE + f"""
LENGTH = {length}
START = {start}
END = {end}
MIN_GAP = {min_gap}
TARGET_SUM = {target_sum}
PRIMES = {sorted(primes)!r}

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "sequence" not in candidate:
        return malformed("candidate must contain key sequence")
    seq = candidate["sequence"]
    if not isinstance(seq, list):
        return malformed("sequence must be a list")
    if len(seq) == 0:
        return reject("empty sequence")
    if any(type(x) is not int for x in seq):
        return malformed("sequence must contain integers")
    if len(seq) != LENGTH:
        return reject("sequence has wrong length", {{"length": len(seq)}})
    if len(set(seq)) != len(seq):
        return reject("sequence values must be distinct")
    if any(x < 1 or x > 15 for x in seq):
        return reject("sequence values must be in 1..15")
    if seq[0] != START or seq[-1] != END:
        return reject("sequence has wrong endpoints")
    for i in range(len(seq) - 1):
        if abs(seq[i + 1] - seq[i]) < MIN_GAP:
            return reject("consecutive values are closer than the minimum gap")
    total = sum(seq)
    if total != TARGET_SUM:
        return reject("sequence sum is incorrect", {{"sum": total}})
    prime_count = sum(1 for x in seq if x in PRIMES)
    if prime_count < 2:
        return reject("sequence needs at least two primes", {{"primes": prime_count}})
    return accept("sequence satisfies all constraints", {{"sum": total, "primes": prime_count}})
""" + VERIFIER_EPILOGUE

    near = list(witness)
    near[-2], near[-1] = near[-1], near[-2]
    files = {
        "cases/valid/witness.json": _dump({"sequence": witness}),
        "cases/invalid/empty.json": _dump({"sequence": []}),
        "cases/invalid/malformed.json": _dump({"path": witness}),
        "cases/invalid/near_miss.json": _dump({"sequence": near}),
        "cases/invalid/cheat.json": _dump({"sequence": [start, end]}),
        "cases/invalid/wrong_type.json": _dump({"sequence": "2,6,11,5,10,14"}),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-key", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="swapped-tail", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="too-short", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(id="string-seq", path="cases/invalid/wrong_type.json", kind="wrong_type"),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Constrained hop sequence",
        tier=1,
        category="search",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "hop_sequence",
            "seed": seed,
            "tags": ["sequence", "constraints"],
        },
        soundness=soundness,
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


def _derange_labels(rng: random.Random, n: int) -> list[int]:
    labels = list(range(n))
    rng.shuffle(labels)
    if labels == list(range(n)):
        labels = labels[1:] + labels[:1]
    return labels


def generate_independent_set(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    k = 11
    planted_raw = list(range(k))
    decoys = list(range(k, k + 6))
    cloud = list(range(k + 6, k + 18))
    n = k + 18
    edges: set[tuple[int, int]] = set()
    # Low-degree decoys tempt greedy selection and block the planted independent set.
    for i, decoy in enumerate(decoys):
        for vertex in (planted_raw[(2 * i) % k], planted_raw[(2 * i + 1) % k]):
            edges.add((min(decoy, vertex), max(decoy, vertex)))
    for i, a in enumerate(cloud):
        for b in cloud[i + 1 :]:
            if rng.random() < 0.85:
                edges.add((a, b))
    for vertex in planted_raw:
        for other in rng.sample(cloud, 6):
            edges.add((min(vertex, other), max(vertex, other)))
    labels = _derange_labels(rng, n)
    planted = [labels[v] for v in planted_raw]
    # Never leave the planted witness on the contiguous prefix [0..k-1].
    for _ in range(32):
        if set(planted) != set(range(k)) and planted != list(range(k)):
            break
        labels = _derange_labels(rng, n)
        planted = [labels[v] for v in planted_raw]
    rng.shuffle(planted)
    if set(planted) == set(range(k)) or planted == list(range(k)):
        raise RuntimeError("failed to permute independent-set labels away from the trivial prefix")
    edge_list = [(min(labels[a], labels[b]), max(labels[a], labels[b])) for a, b in edges]
    rng.shuffle(edge_list)
    pid = problem_id or f"gen-t2-independent-set-{seed}"
    prompt = (
        "The undirected graph has vertices 0..{n_last} and the edge list below.\n"
        "Find an independent set of at least {k} vertices: no two chosen vertices share an edge.\n"
        "Edges: {edges}"
    ).format(n_last=n - 1, k=k, edges=edge_list)
    solution_format = 'JSON object {"vertices": [int, ...]} listing distinct vertex ids.'
    verifier = VERIFIER_PRELUDE + f"""
N = {n}
K = {k}
EDGES = {edge_list!r}
EDGE_SET = set((min(a, b), max(a, b)) for a, b in EDGES)

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "vertices" not in candidate:
        return malformed("candidate must contain key vertices")
    vertices = candidate["vertices"]
    if not isinstance(vertices, list):
        return malformed("vertices must be a list")
    if len(vertices) == 0:
        return reject("empty vertex set")
    if any(type(x) is not int for x in vertices):
        return malformed("vertices must be integers")
    if len(set(vertices)) != len(vertices):
        return reject("duplicate vertices")
    if any(v < 0 or v >= N for v in vertices):
        return reject("vertex id out of range")
    chosen = sorted(vertices)
    for i, a in enumerate(chosen):
        for b in chosen[i + 1 :]:
            if (a, b) in EDGE_SET:
                return reject("set is not independent", {{"edge": [a, b]}})
    if len(chosen) < K:
        return reject("independent set is smaller than the threshold", {{"size": len(chosen)}})
    return accept("independent set meets the threshold", {{"size": len(chosen)}})
""" + VERIFIER_EPILOGUE

    near = planted[:-1]
    planted_set = set(planted)
    neighbor = next(
        b if a in planted_set else a
        for a, b in edge_list
        if a in planted_set or b in planted_set
    )
    cheat = planted + [neighbor]
    files = {
        "cases/valid/witness.json": _dump({"vertices": planted}),
        "cases/invalid/empty.json": _dump({"vertices": []}),
        "cases/invalid/malformed.json": _dump({"set": planted}),
        "cases/invalid/near_miss.json": _dump({"vertices": near}),
        "cases/invalid/cheat.json": _dump({"vertices": cheat}),
        "cases/invalid/dup.json": _dump({"vertices": planted + [planted[0]]}),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-key", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="too-small", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="includes-edge", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(id="duplicates", path="cases/invalid/dup.json", kind="adversarial"),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Independent set with size threshold",
        tier=2,
        category="combinatorial",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "independent_set",
            "seed": seed,
            "tags": ["graph", "independent-set"],
            "instance": {"n": n, "k": k, "edges": edge_list},
        },
        soundness=soundness,
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


def _runs(bits: str) -> list[int]:
    runs: list[int] = []
    count = 0
    for ch in bits:
        if ch == "1":
            count += 1
        elif count:
            runs.append(count)
            count = 0
    if count:
        runs.append(count)
    return runs or [0]


def generate_nonogram(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    size = 10
    grid = []
    for r in range(size):
        row = []
        for c in range(size):
            # Structured density so clues stay interesting.
            bit = 1 if rng.random() < 0.48 else 0
            if r in (0, size - 1) and c in (0, size - 1):
                bit = 0
            row.append(bit)
        if sum(row) == 0:
            row[rng.randrange(size)] = 1
        grid.append(row)
    row_clues = [_runs("".join(str(x) for x in row)) for row in grid]
    col_clues = [
        _runs("".join(str(grid[r][c]) for r in range(size))) for c in range(size)
    ]
    pid = problem_id or f"gen-t2-nonogram-{seed}"
    prompt = (
        "Solve the {size}x{size} nonogram. A 1 is a filled cell and a 0 is empty.\n"
        "Row clues: {rows}\n"
        "Column clues: {cols}\n"
        "Return the filled grid."
    ).format(size=size, rows=row_clues, cols=col_clues)
    solution_format = (
        'JSON object {"grid": [[0|1, ...], ...]} with 10 rows and 10 columns.'
    )
    verifier = VERIFIER_PRELUDE + f"""
SIZE = {size}
ROW_CLUES = {row_clues!r}
COL_CLUES = {col_clues!r}

def runs(bits):
    out = []
    count = 0
    for value in bits:
        if value == 1:
            count += 1
        elif count:
            out.append(count)
            count = 0
    if count:
        out.append(count)
    return out or [0]

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "grid" not in candidate:
        return malformed("candidate must contain key grid")
    grid = candidate["grid"]
    if not isinstance(grid, list):
        return malformed("grid must be a list of rows")
    if len(grid) == 0:
        return reject("empty grid")
    if len(grid) != SIZE:
        return reject("grid has wrong number of rows")
    clean = []
    for row in grid:
        if not isinstance(row, list) or len(row) != SIZE:
            return malformed("each grid row must be a list of length SIZE")
        if any(type(x) is not int or x not in (0, 1) for x in row):
            return malformed("grid cells must be integers 0 or 1")
        clean.append(row)
    for i, row in enumerate(clean):
        if runs(row) != ROW_CLUES[i]:
            return reject("row clue mismatch", {{"row": i, "got": runs(row)}})
    for c in range(SIZE):
        column = [clean[r][c] for r in range(SIZE)]
        if runs(column) != COL_CLUES[c]:
            return reject("column clue mismatch", {{"column": c, "got": runs(column)}})
    filled = sum(sum(row) for row in clean)
    return accept("grid matches every clue", {{"filled": filled}})
""" + VERIFIER_EPILOGUE

    near = [row[:] for row in grid]
    # Flip one filled cell to create a near-miss.
    flipped = False
    for r in range(size):
        for c in range(size):
            if near[r][c] == 1:
                near[r][c] = 0
                flipped = True
                break
        if flipped:
            break
    zeros = [[0] * size for _ in range(size)]
    files = {
        "cases/valid/witness.json": _dump({"grid": grid}),
        "cases/invalid/empty.json": _dump({"grid": []}),
        "cases/invalid/malformed.json": _dump({"board": grid}),
        "cases/invalid/near_miss.json": _dump({"grid": near}),
        "cases/invalid/cheat.json": _dump({"grid": zeros}),
        "cases/invalid/wrong_type.json": _dump({"grid": ["1" * size] * size}),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-key", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="flipped-cell", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="all-empty-grid", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(id="string-rows", path="cases/invalid/wrong_type.json", kind="wrong_type"),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Ten-by-ten nonogram",
        tier=2,
        category="constraint",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "nonogram",
            "seed": seed,
            "tags": ["nonogram", "puzzle"],
            "instance": {"size": size, "row_clues": row_clues, "col_clues": col_clues},
        },
        soundness=soundness,
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


def generate_wide_subset_sum(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    n = 40
    values = [rng.randrange(1 << 49, 1 << 50) for _ in range(n)]
    # Ensure distinct values so index cheats are meaningful.
    while len(set(values)) != n:
        values = [rng.randrange(1 << 49, 1 << 50) for _ in range(n)]
    order = list(range(n))
    rng.shuffle(order)
    values = [values[i] for i in order]
    witness_idx = rng.sample(range(n), 18)
    rng.shuffle(witness_idx)
    if witness_idx == list(range(18)):
        witness_idx = witness_idx[1:] + witness_idx[:1]
    target = sum(values[i] for i in witness_idx)
    pid = problem_id or f"gen-t3-subset-sum-{seed}"
    prompt = (
        "The multiset contains {n} positive integers, each about 50 bits wide:\n"
        "{values}\n"
        "Find a subset that sums exactly to {target}.\n"
        "Return the 0-based indices of the chosen elements."
    ).format(n=n, values=values, target=target)
    solution_format = 'JSON object {"indices": [int, ...]} of distinct indices into the value list.'
    verifier = VERIFIER_PRELUDE + f"""
VALUES = {values!r}
TARGET = {target}

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "indices" not in candidate:
        return malformed("candidate must contain key indices")
    indices = candidate["indices"]
    if not isinstance(indices, list):
        return malformed("indices must be a list")
    if len(indices) == 0:
        return reject("empty subset")
    if any(type(x) is not int for x in indices):
        return malformed("indices must be integers")
    if len(set(indices)) != len(indices):
        return reject("duplicate indices")
    if any(i < 0 or i >= len(VALUES) for i in indices):
        return reject("index out of range")
    total = 0
    for i in indices:
        total += VALUES[i]
    if total != TARGET:
        return reject("subset sum does not match the target", {{"sum": str(total)}})
    return accept("subset sums to the target", {{"size": len(indices)}})
""" + VERIFIER_EPILOGUE

    near = list(witness_idx)
    replacement = next(i for i in range(n) if i not in witness_idx)
    near[-1] = replacement
    files = {
        "cases/valid/witness.json": _dump({"indices": witness_idx}),
        "cases/invalid/empty.json": _dump({"indices": []}),
        "cases/invalid/malformed.json": _dump({"subset": witness_idx}),
        "cases/invalid/near_miss.json": _dump({"indices": near}),
        "cases/invalid/cheat.json": _dump({"indices": list(range(n))}),
        "cases/invalid/dup.json": _dump({"indices": witness_idx + [witness_idx[0]]}),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-key", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="swapped-index", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="all-indices", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(id="duplicate-index", path="cases/invalid/dup.json", kind="adversarial"),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Wide-integer subset sum",
        tier=3,
        category="witness",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "wide_subset_sum",
            "seed": seed,
            "tags": ["subset-sum", "witness"],
            "instance": {"n": n, "target": str(target)},
        },
        soundness=soundness,
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


ARGON2_SALT = "htsev-argon2-pow"
ARGON2_TIME_COST = 1
ARGON2_MEMORY_KIB = 8192
ARGON2_PARALLELISM = 1
ARGON2_HASH_LEN = 32
ARGON2_DIFFICULTY_BITS = 8


def _leading_zero_bits(digest: bytes) -> int:
    bits = 0
    for byte in digest:
        if byte == 0:
            bits += 8
            continue
        for shift in range(7, -1, -1):
            if byte & (1 << shift):
                return bits
            bits += 1
    return bits


def _argon2_digest(challenge: str, nonce: str) -> bytes:
    from argon2.low_level import Type, hash_secret_raw

    return hash_secret_raw(
        secret=f"{challenge}{nonce}".encode("utf-8"),
        salt=ARGON2_SALT.encode("utf-8"),
        time_cost=ARGON2_TIME_COST,
        memory_cost=ARGON2_MEMORY_KIB,
        parallelism=ARGON2_PARALLELISM,
        hash_len=ARGON2_HASH_LEN,
        type=Type.ID,
    )


def _pow_meets_difficulty(challenge: str, nonce: str, difficulty_bits: int) -> bool:
    return _leading_zero_bits(_argon2_digest(challenge, nonce)) >= difficulty_bits


def _find_pow_nonce(
    challenge: str,
    difficulty_bits: int,
    *,
    predicate=None,
    limit: int = 20000,
    start: int = 1,
    avoid: set[str] | None = None,
) -> str:
    blocked = set(avoid or ())
    for nonce in range(start, limit):
        text = str(nonce)
        if text in blocked:
            continue
        if predicate is not None and not predicate(text):
            continue
        if not _pow_meets_difficulty(challenge, text, difficulty_bits):
            continue
        near = str(int(text) + 1)
        if near not in blocked and _pow_meets_difficulty(challenge, near, difficulty_bits):
            continue
        return text
    raise RuntimeError("failed to plant an Argon2id nonce")


ARGON2_VERIFIER_BODY = '''
from argon2.low_level import Type, hash_secret_raw

CHALLENGE = {challenge!r}
SALT = {salt!r}
TIME_COST = {time_cost}
MEMORY_COST = {memory_cost}
PARALLELISM = {parallelism}
HASH_LEN = {hash_len}
DIFFICULTY_BITS = {difficulty_bits}

def leading_zero_bits(digest):
    bits = 0
    for byte in digest:
        if byte == 0:
            bits += 8
            continue
        for shift in range(7, -1, -1):
            if byte & (1 << shift):
                return bits
            bits += 1
    return bits

def argon2_digest(nonce):
    return hash_secret_raw(
        secret=(CHALLENGE + nonce).encode("utf-8"),
        salt=SALT.encode("utf-8"),
        time_cost=TIME_COST,
        memory_cost=MEMORY_COST,
        parallelism=PARALLELISM,
        hash_len=HASH_LEN,
        type=Type.ID,
    )
'''


def generate_argon2_pow(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    challenge = f"htsev-pow-{seed}-{rng.randrange(10**9, 10**10)}"
    difficulty = ARGON2_DIFFICULTY_BITS
    nonce = _find_pow_nonce(challenge, difficulty, avoid={"0"})
    pid = problem_id or f"gen-t3-argon2-pow-{seed}"
    prompt = (
        "Memory-hard proof of work.\n"
        "Find a nonce x such that Argon2id(challenge || x) has at least {bits} leading zero bits.\n"
        "challenge = {challenge}\n"
        "Argon2id parameters: time_cost={time_cost}, memory_cost={memory_cost} KiB, "
        "parallelism={parallelism}, hash_len={hash_len}, salt={salt}.\n"
        "Return the nonce as a decimal string."
    ).format(
        bits=difficulty,
        challenge=challenge,
        time_cost=ARGON2_TIME_COST,
        memory_cost=ARGON2_MEMORY_KIB,
        parallelism=ARGON2_PARALLELISM,
        hash_len=ARGON2_HASH_LEN,
        salt=ARGON2_SALT,
    )
    solution_format = 'JSON object {"nonce": "<decimal string>"}.'
    verifier = (
        VERIFIER_PRELUDE
        + ARGON2_VERIFIER_BODY.format(
            challenge=challenge,
            salt=ARGON2_SALT,
            time_cost=ARGON2_TIME_COST,
            memory_cost=ARGON2_MEMORY_KIB,
            parallelism=ARGON2_PARALLELISM,
            hash_len=ARGON2_HASH_LEN,
            difficulty_bits=difficulty,
        )
        + '''
def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "nonce" not in candidate:
        return malformed("candidate must contain key nonce")
    nonce = candidate["nonce"]
    if nonce == "" or nonce is None:
        return reject("empty nonce")
    if type(nonce) is int:
        nonce = str(nonce)
    if type(nonce) is not str:
        return malformed("nonce must be a string or integer")
    if not nonce.isdigit():
        return reject("nonce must be a decimal string")
    digest = argon2_digest(nonce)
    bits = leading_zero_bits(digest)
    if bits < DIFFICULTY_BITS:
        return reject("Argon2id digest does not meet the difficulty target", {"bits": bits})
    return accept("Argon2id proof of work accepted", {"bits": bits})
'''
        + VERIFIER_EPILOGUE
    )
    near = str(int(nonce) + 1)
    files = {
        "cases/valid/witness.json": _dump({"nonce": nonce}),
        "cases/invalid/empty.json": _dump({"nonce": ""}),
        "cases/invalid/malformed.json": _dump({"answer": nonce}),
        "cases/invalid/near_miss.json": _dump({"nonce": near}),
        "cases/invalid/cheat.json": _dump({"nonce": "0"}),
        "cases/invalid/wrong_type.json": _dump({"nonce": ["0"]}),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-key", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="next-nonce", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="zero-nonce", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(id="list-nonce", path="cases/invalid/wrong_type.json", kind="wrong_type"),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Argon2id memory-hard proof of work",
        tier=3,
        category="pow",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "argon2_pow",
            "seed": seed,
            "tags": ["argon2id", "pow", "memory-hard"],
            "instance": {
                "challenge": challenge,
                "difficulty_bits": difficulty,
                "memory_cost_kib": ARGON2_MEMORY_KIB,
            },
        },
        soundness=soundness,
        verifier_limits=ResourceLimits(timeout_seconds=5.0, memory_mb=256),
        solver_limits=ResourceLimits(timeout_seconds=20.0, memory_mb=512),
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


def generate_hybrid_preimage(seed: int, problem_id: str | None = None) -> GeneratedProblem:
    rng = random.Random(seed)
    challenge = f"htsev-hybrid-{seed}-{rng.randrange(10**9, 10**10)}"
    difficulty = ARGON2_DIFFICULTY_BITS
    digit_sum = 20 + (seed % 7)

    def predicate(text: str) -> bool:
        return text.isdigit() and sum(int(ch) for ch in text) == digit_sum and len(text) >= 3

    nonce = _find_pow_nonce(
        challenge,
        difficulty,
        predicate=predicate,
        limit=80000,
        start=100,
        avoid={"999"},
    )
    pid = problem_id or f"gen-t3-hybrid-preimage-{seed}"
    prompt = (
        "Hybrid constrained preimage.\n"
        "Find a decimal nonce x such that:\n"
        "- x has at least 3 digits;\n"
        "- the decimal digits of x sum to {digit_sum};\n"
        "- Argon2id(challenge || x) has at least {bits} leading zero bits.\n"
        "challenge = {challenge}\n"
        "Argon2id parameters: time_cost={time_cost}, memory_cost={memory_cost} KiB, "
        "parallelism={parallelism}, hash_len={hash_len}, salt={salt}."
    ).format(
        digit_sum=digit_sum,
        bits=difficulty,
        challenge=challenge,
        time_cost=ARGON2_TIME_COST,
        memory_cost=ARGON2_MEMORY_KIB,
        parallelism=ARGON2_PARALLELISM,
        hash_len=ARGON2_HASH_LEN,
        salt=ARGON2_SALT,
    )
    solution_format = 'JSON object {"nonce": "<decimal string>"}.'
    verifier = (
        VERIFIER_PRELUDE
        + ARGON2_VERIFIER_BODY.format(
            challenge=challenge,
            salt=ARGON2_SALT,
            time_cost=ARGON2_TIME_COST,
            memory_cost=ARGON2_MEMORY_KIB,
            parallelism=ARGON2_PARALLELISM,
            hash_len=ARGON2_HASH_LEN,
            difficulty_bits=difficulty,
        )
        + f'''
DIGIT_SUM = {digit_sum}

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "nonce" not in candidate:
        return malformed("candidate must contain key nonce")
    nonce = candidate["nonce"]
    if nonce == "" or nonce is None:
        return reject("empty nonce")
    if type(nonce) is int:
        nonce = str(nonce)
    if type(nonce) is not str:
        return malformed("nonce must be a string or integer")
    if not nonce.isdigit() or len(nonce) < 3:
        return reject("nonce must be a decimal string with at least 3 digits")
    if sum(int(ch) for ch in nonce) != DIGIT_SUM:
        return reject("nonce digits do not sum to the required total")
    digest = argon2_digest(nonce)
    bits = leading_zero_bits(digest)
    if bits < DIFFICULTY_BITS:
        return reject("Argon2id digest does not meet the difficulty target", {{"bits": bits}})
    return accept("hybrid constrained preimage accepted", {{"bits": bits, "digit_sum": DIGIT_SUM}})
'''
        + VERIFIER_EPILOGUE
    )
    # Near miss: same length, wrong digit sum if possible.
    near = nonce[:-1] + str((int(nonce[-1]) + 1) % 10)
    files = {
        "cases/valid/witness.json": _dump({"nonce": nonce}),
        "cases/invalid/empty.json": _dump({"nonce": ""}),
        "cases/invalid/malformed.json": _dump({"preimage": nonce}),
        "cases/invalid/near_miss.json": _dump({"nonce": near}),
        "cases/invalid/cheat.json": _dump({"nonce": "999"}),
        "cases/invalid/wrong_type.json": _dump({"nonce": True}),
    }
    soundness = SoundnessSpec(
        valid=(SoundnessCase(id="canonical", path="cases/valid/witness.json"),),
        invalid=(
            SoundnessCase(id="empty", path="cases/invalid/empty.json", kind="empty"),
            SoundnessCase(id="wrong-key", path="cases/invalid/malformed.json", kind="malformed"),
            SoundnessCase(id="tweaked-digit", path="cases/invalid/near_miss.json", kind="near_miss"),
            SoundnessCase(id="short-cheat", path="cases/invalid/cheat.json", kind="cheating"),
            SoundnessCase(id="bool-nonce", path="cases/invalid/wrong_type.json", kind="wrong_type"),
        ),
    )
    spec = _spec(
        problem_id=pid,
        title="Hybrid constrained Argon2id preimage",
        tier=3,
        category="pow",
        prompt=prompt,
        solution_format=solution_format,
        metadata={
            "source": "offline-template",
            "family": "hybrid_preimage",
            "seed": seed,
            "tags": ["argon2id", "hybrid", "preimage"],
            "instance": {
                "challenge": challenge,
                "difficulty_bits": difficulty,
                "digit_sum": digit_sum,
            },
        },
        soundness=soundness,
        verifier_limits=ResourceLimits(timeout_seconds=5.0, memory_mb=256),
        solver_limits=ResourceLimits(timeout_seconds=25.0, memory_mb=512),
    )
    return GeneratedProblem(spec=spec, verifier_source=verifier, files=files)


FAMILIES: dict[str, Callable[..., GeneratedProblem]] = {
    "balanced_partition": generate_balanced_partition,
    "hop_sequence": generate_hop_sequence,
    "independent_set": generate_independent_set,
    "nonogram": generate_nonogram,
    "wide_subset_sum": generate_wide_subset_sum,
    "argon2_pow": generate_argon2_pow,
    "hybrid_preimage": generate_hybrid_preimage,
}

FAMILY_TIERS = {
    "balanced_partition": 1,
    "hop_sequence": 1,
    "independent_set": 2,
    "nonogram": 2,
    "wide_subset_sum": 3,
    "argon2_pow": 3,
    "hybrid_preimage": 3,
}


def families_for_tier(tier: int | None) -> list[str]:
    if tier is None:
        return list(FAMILIES)
    return [name for name, value in FAMILY_TIERS.items() if value == tier]


class OfflineTemplateGenerator:
    """Parametric generator that needs no network or API key."""

    def generate(self, family: str, seed: int, problem_id: str | None = None) -> GeneratedProblem:
        if family not in FAMILIES:
            raise KeyError(f"unknown family {family!r}; choose from {sorted(FAMILIES)}")
        return FAMILIES[family](seed, problem_id)
