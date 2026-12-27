from __future__ import annotations

import json
from pathlib import Path

from htsev.cli import main


def test_cli_list_and_validate(capsys):
    assert main(["list"]) == 0
    listed = capsys.readouterr().out
    assert "t1-balanced-partition" in listed
    assert main(["validate", "--repeats", "2"]) == 0
    validated = capsys.readouterr().out
    assert "PASS" in validated


def test_cli_generate_offline_and_eval(tmp_path: Path, capsys):
    gen_dir = tmp_path / "generated"
    eval_dir = tmp_path / "eval"
    assert (
        main(
            [
                "generate",
                "--offline",
                "--family",
                "balanced_partition",
                "--count",
                "1",
                "--seed",
                "8",
                "--out",
                str(gen_dir),
            ]
        )
        == 0
    )
    assert any(gen_dir.iterdir())
    assert main(["eval", "--solver", "oracle", "--out", str(eval_dir)]) == 0
    payload = json.loads((eval_dir / "results.json").read_text(encoding="utf-8"))
    assert payload["passed"] == payload["problems"]
    assert (eval_dir / "summary.md").is_file()
    capsys.readouterr()
