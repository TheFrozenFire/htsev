from __future__ import annotations

import json

from htsev.bundle import read_case
from htsev.generate.templates import OfflineTemplateGenerator


def _witness_vertices(problem) -> list[int]:
    return json.loads(problem.files["cases/valid/witness.json"])["vertices"]


def _assert_edges_are_shuffled(edges) -> None:
    normalized = [(min(a, b), max(a, b)) for a, b in edges]
    assert normalized != sorted(normalized)


def test_generated_independent_set_witness_is_not_a_trivial_prefix():
    generator = OfflineTemplateGenerator()
    for seed in range(24):
        problem = generator.generate("independent_set", seed)
        vertices = _witness_vertices(problem)
        k = 11
        assert len(vertices) == k
        assert set(vertices) != set(range(k)), seed
        assert vertices != list(range(k)), seed
        _assert_edges_are_shuffled(problem.spec.metadata["instance"]["edges"])


def test_seed_independent_set_witness_is_permuted(seed_bundles):
    bundle = next(item for item in seed_bundles if item.id == "t2-independent-set")
    loaded = read_case(bundle, bundle.spec.soundness.valid[0])
    vertices = loaded.value["vertices"]
    k = 11
    assert set(vertices) != set(range(k))
    assert vertices != list(range(k))
    _assert_edges_are_shuffled(bundle.spec.metadata["instance"]["edges"])


def test_subset_sum_witness_indices_are_not_a_prefix():
    generated = OfflineTemplateGenerator().generate("wide_subset_sum", 42)
    indices = json.loads(generated.files["cases/valid/witness.json"])["indices"]
    assert indices != list(range(18))
