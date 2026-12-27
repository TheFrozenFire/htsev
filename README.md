# Hard to Solve, Easy to Verify

`htsev` is a Python library and CLI for problems that are **hard to solve** and **easy to verify**. A solver must produce a witness; a small deterministic checker decides whether that witness is valid. Checking stays cheap even when search is expensive.

The project focuses on that solve-vs-verify asymmetry:

- a proposed solution is a concrete witness (sets, sequences, grids, indices);
- verification is a short, stdlib-only Python program with a documented entry point;
- evaluation records solve latency, verify latency, and the ratio between them.

This is a local CLI/library. It does not use Docker. Verifiers run in isolated subprocesses with wall-clock timeouts and OS resource limits (`resource.setrlimit` where the platform supports it).

## Requirements

- Python 3.11+
- No runtime third-party dependencies
- `pytest` for the test suite

```bash
python -m pip install -e ".[dev]"
```

## Difficulty tiers

| Tier | What the solver faces | What the verifier does |
| --- | --- | --- |
| 1 | Natural-language algorithmic or constraint problems that an LLM can translate into a small Python search and execute | Checks the reconstructed witness against the stated constraints |
| 2 | Intermediate combinatorial, search, or threshold problems where naive scripts are slow or brittle | Checks independence, clues, partitions, or other local constraints |
| 3 | Hard witness problems (wide subset-sum and similar structured instances) where brute-force code times out | Recomputes the witness predicate in milliseconds |

The packaged seed suite contains five problems:

| ID | Tier | Family |
| --- | --- | --- |
| `t1-balanced-partition` | 1 | Balanced partition with side constraints |
| `t1-hop-sequence` | 1 | Constrained integer sequence |
| `t2-independent-set` | 2 | Independent set with a size threshold |
| `t2-nonogram` | 2 | 10×10 nonogram |
| `t3-wide-subset-sum` | 3 | Subset sum over ~50-bit integers |

## Problem bundle format

Each problem is a directory named after its id:

```text
<problem-id>/
  problem.json
  verifier.py
  cases/
    valid/witness.json
    invalid/...
```

`problem.json` is a versioned specification (`schema_version: "1.0"`) with:

- `id`, `title`, `tier`, `category`
- `prompt`: natural-language statement
- `solution_format`: description of the witness JSON
- `limits.verifier` and `limits.solver`: `timeout_seconds` and `memory_mb`
- `metadata`: family, tags, instance data, generator seed
- `soundness.valid`: at least one known-valid witness
- `soundness.invalid`: multiple adversarial cases covering `malformed`, `empty`, `near_miss`, and `cheating`

`verifier.py` is self-contained and stdlib-only. The runner sends one candidate on stdin and expects one JSON object on stdout:

```json
{"ok": true, "code": "ok", "reason": "accepted", "metrics": {}}
```

`code` is one of `ok`, `reject`, `malformed`, or `error`. The process entry point is `main()`, which calls `verify(candidate)`.

## Architecture

1. **Schema and bundles** load and validate `problem.json` plus case files.
2. **Hygiene** rejects verifiers that import network/process/file modules, call `open`/`eval`/`exec`, or omit the entry points.
3. **Subprocess runner** copies the verifier into a temporary directory, applies memory/CPU limits, and enforces a wall-clock timeout.
4. **Soundness validator** checks hygiene, accepts every valid witness, rejects every invalid/adversarial candidate, probes malformed stdin, repeats valid runs for determinism, and checks the latency budget.
5. **Generator pipeline** runs `generate -> validate -> repair/retry -> save`. Offline mode uses parametric templates. LLM mode uses an OpenAI-compatible client configured by `OPENAI_API_KEY`, `OPENAI_BASE_URL`, and `OPENAI_MODEL`.
6. **Evaluation harness** runs a solver (`oracle`, `naive`, `baseline`, or `llm`) and classifies each problem as `valid`, `wrong_answer`, `format_error`, `timeout`, or `error`.

## CLI

```bash
htsev list
htsev validate
htsev validate t3-wide-subset-sum
htsev generate --offline --count 2 --out generated
htsev generate --offline --family wide_subset_sum --seed 9 --out generated
htsev eval --solver oracle --out eval-out
htsev eval --solver baseline --out eval-out
htsev eval --solver naive --out eval-out
```

`eval` writes `results.json` and `summary.md`. The asymmetry ratio is `solve_latency / verify_latency`. Verify latency includes isolated subprocess startup, so ratios below 1 are expected for oracle and other instant solvers. `generate` without `--offline` expects an OpenAI-compatible API key.

## Agent CAPTCHA feed

`htsev captcha` mints a fresh offline problem and grades a witness against its verifier. The public payload is the prompt, the witness format, the resource limits, and the instance data. It does not include the known witness, the verifier source, the soundness cases, or the generator seed. The templates are deterministic, so publishing the seed would rebuild the witness. The seed stays in `challenge.json` on disk. If the first draw fails the soundness check, the stored seed is the draw that succeeded. The HTTP feed picks that seed itself and ignores any seed in the request. The CLI `--seed` flag is only for a local reproducible challenge.

A challenge accepts at most 5 graded submissions. A further submission is refused, and so is any submission after a witness has been accepted. Refusal does not run the verifier and does not spend another attempt.

```bash
htsev captcha issue --family hop_sequence --seed 3 --json
htsev captcha show c0123456789abcdef
htsev captcha submit c0123456789abcdef --candidate witness.json
```

The default store is `./htsev-captcha`. The web app exposes the same feed:

- `POST /api/captcha` with `{family, tier}` issues a challenge. The server chooses the seed.
- `GET /api/captcha/<id>` returns the public view
- `POST /api/captcha/<id>/submit` with `{candidate}` runs the isolated verifier

The CAPTCHA tab in the web app issues a challenge and submits a witness. Generated showcase problems stay on `/api/problems`. Challenge bundles are not listed there.

Useful flags:

- `--suite DIR` to use a suite other than the packaged seeds
- `--json` for machine-readable output
- `--repeats N` on `validate`

## Python API

```python
from htsev.bundle import load_suite
from htsev.soundness import validate_bundle
from htsev.evaluate.harness import evaluate_suite
from htsev.evaluate.solvers import OracleSolver

bundles = load_suite()
assert validate_bundle(bundles[0]).ok
report = evaluate_suite(bundles, OracleSolver())
print(report.to_markdown())
```

## Web app

The interactive showcase is a stdlib `ThreadingHTTPServer` plus a static frontend. It binds to `0.0.0.0` and reads `PORT` (default `8765`).

```bash
htsev serve
# or
python -m htsev.web
```

Open `http://127.0.0.1:8765`. The UI talks to the real engine:

- `GET /api/problems` and `GET /api/problems/<id>` for the explorer
- `POST /api/problems/<id>/verify` for the isolated subprocess verifier
- `POST /api/problems/<id>/soundness` and `POST /api/soundness` for the validator
- `POST /api/generate` for the offline parametric generator
- `POST /api/eval` for oracle, baseline, and naive solvers
- `POST /api/captcha`, `GET /api/captcha/<id>`, and `POST /api/captcha/<id>/submit` for the agent feed

Generated instances are stored under `$HTSEV_DATA_DIR` or a temporary directory for the life of the process.

## Tests

```bash
python -m pytest
```

The suite covers the schema, subprocess runner, hygiene/soundness checks, every seed problem, the offline generator pipeline, the evaluation harness, and the web API.
