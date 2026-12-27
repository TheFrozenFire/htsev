from __future__ import annotations

from pathlib import Path

from htsev.bundle import load_bundle, write_bundle
from htsev.generate.pipeline import GenerateRequest, generate_problems
from htsev.generate.templates import OfflineTemplateGenerator
from htsev.llm import ScriptedClient
from htsev.soundness import validate_bundle


def test_new_families_are_sound(tmp_path: Path):
    generator = OfflineTemplateGenerator()
    for family, seed in (("graph_coloring", 23), ("knapsack", 17), ("hamiltonian_cycle", 11)):
        problem = generator.generate(family, seed, f"gen-{family}")
        path = write_bundle(tmp_path, problem.spec, problem.verifier_source, problem.files)
        report = validate_bundle(load_bundle(path), repeats=1)
        assert report.ok, report.to_dict()


def test_offline_generator_emits_sound_problem(tmp_path: Path):
    problem = OfflineTemplateGenerator().generate("wide_subset_sum", 7, "gen-demo-subset")
    path = write_bundle(tmp_path, problem.spec, problem.verifier_source, problem.files)
    report = validate_bundle(load_bundle(path), repeats=2)
    assert report.ok, report.to_dict()


def test_offline_pipeline_generate_validate_save(tmp_path: Path):
    request = GenerateRequest(
        out_dir=tmp_path,
        count=2,
        seed=4,
        offline=True,
        max_attempts=6,
        repeats=2,
    )
    result = generate_problems(request)
    assert result.ok, result.errors
    assert len(result.items) == 2
    for item in result.items:
        bundle = load_bundle(Path(item.path))
        report = validate_bundle(bundle, repeats=1)
        assert report.ok, report.to_dict()


def test_llm_pipeline_uses_client_and_saves(tmp_path: Path):
    problem = OfflineTemplateGenerator().generate("hop_sequence", 2, "llm-hop-sequence")
    payload = {
        "spec": problem.spec.to_dict(),
        "verifier_source": problem.verifier_source,
        "files": problem.files,
    }
    import json

    client = ScriptedClient([json.dumps(payload)])
    request = GenerateRequest(
        out_dir=tmp_path,
        count=1,
        seed=1,
        family="hop_sequence",
        offline=False,
        repeats=1,
    )
    result = generate_problems(request, llm_client=client)
    assert result.ok, result.errors
    assert client.calls
    assert (tmp_path / "llm-hop-sequence" / "problem.json").is_file()
