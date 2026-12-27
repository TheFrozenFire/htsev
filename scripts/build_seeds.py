#!/usr/bin/env python3
"""Write the packaged seed suite from offline templates with stable ids."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from htsev.bundle import load_bundle, write_bundle
from htsev.generate.templates import OfflineTemplateGenerator
from htsev.soundness import validate_bundle

SEEDS = (
    ("balanced_partition", 11, "t1-balanced-partition"),
    ("hop_sequence", 3, "t1-hop-sequence"),
    ("independent_set", 19, "t2-independent-set"),
    ("nonogram", 5, "t2-nonogram"),
    ("graph_coloring", 23, "t2-graph-coloring"),
    ("hamiltonian_cycle", 11, "t2-hamiltonian-cycle"),
    ("wide_subset_sum", 42, "t3-wide-subset-sum"),
    ("knapsack", 17, "t3-knapsack"),
)


def main() -> int:
    out = ROOT / "src" / "htsev" / "data" / "problems"
    out.mkdir(parents=True, exist_ok=True)
    generator = OfflineTemplateGenerator()
    for family, seed, problem_id in SEEDS:
        problem = None
        report = None
        for offset in range(12):
            candidate = generator.generate(family, seed + offset, problem_id)
            candidate.spec.metadata["source"] = "seed"
            # Materialize in the destination so validation uses the real layout.
            write_bundle(out, candidate.spec, candidate.verifier_source, candidate.files)
            bundle = load_bundle(out / problem_id)
            report = validate_bundle(bundle, repeats=2)
            if report.ok:
                problem = candidate
                print(report.summary())
                break
            print(f"retry {problem_id} seed={seed + offset}: {report.summary()}")
            for check in report.checks:
                if not check.ok:
                    print(f"  - {check.name}: {check.detail}")
        if problem is None:
            print(f"failed to build {problem_id}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
