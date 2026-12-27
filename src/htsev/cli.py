"""Command-line interface for htsev."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from htsev.bundle import default_suite_dir, get_problem, load_suite
from htsev.evaluate.harness import evaluate_suite, write_eval_outputs
from htsev.evaluate.solvers import build_solver
from htsev.generate.pipeline import GenerateRequest, generate_problems
from htsev.generate.templates import FAMILIES
from htsev.llm import OpenAICompatibleClient
from htsev.soundness import validate_bundle, validate_suite


def _suite_path(value: str | None) -> Path:
    return Path(value).resolve() if value else default_suite_dir()


def cmd_list(args: argparse.Namespace) -> int:
    bundles = load_suite(_suite_path(args.suite))
    if args.json:
        payload = [
            {
                "id": bundle.id,
                "title": bundle.spec.title,
                "tier": bundle.spec.tier,
                "category": bundle.spec.category,
            }
            for bundle in bundles
        ]
        print(json.dumps(payload, indent=2))
        return 0
    if not bundles:
        print("No problems found.")
        return 0
    print(f"{'ID':<32} {'TIER':<6} {'CATEGORY':<16} TITLE")
    for bundle in bundles:
        print(
            f"{bundle.id:<32} {bundle.spec.tier:<6} {bundle.spec.category:<16} {bundle.spec.title}"
        )
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    suite = _suite_path(args.suite)
    if args.problem_id:
        reports = [validate_bundle(get_problem(args.problem_id, suite), repeats=args.repeats)]
    else:
        reports = validate_suite(load_suite(suite), repeats=args.repeats)
    ok = all(report.ok for report in reports)
    if args.json:
        print(json.dumps([report.to_dict() for report in reports], indent=2))
    else:
        for report in reports:
            print(report.summary())
            if not report.ok:
                for check in report.checks:
                    if not check.ok:
                        print(f"  - {check.name}: {check.detail}")
    return 0 if ok else 1


def cmd_generate(args: argparse.Namespace) -> int:
    client = None
    offline = args.offline
    if not offline:
        client = OpenAICompatibleClient.from_env()
        if not client.available():
            print("OPENAI_API_KEY is not set; re-run with --offline or export a key.", file=sys.stderr)
            return 2
    request = GenerateRequest(
        out_dir=Path(args.out).resolve(),
        count=args.count,
        seed=args.seed,
        family=args.family,
        tier=args.tier,
        offline=offline,
        max_attempts=args.max_attempts,
    )
    result = generate_problems(request, llm_client=client)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        for item in result.items:
            print(f"saved {item.problem_id} -> {item.path} (attempts={item.attempts})")
        for error in result.errors:
            print(f"error: {error}", file=sys.stderr)
    return 0 if result.ok else 1


def cmd_serve(args: argparse.Namespace) -> int:
    import os

    from htsev.web.server import create_server

    host = args.host or os.environ.get("HOST", "0.0.0.0")
    port = args.port if args.port is not None else int(os.environ.get("PORT", "8765"))
    server = create_server(host, port)
    print(f"htsev web listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down", flush=True)
    finally:
        server.server_close()
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    client = None
    if args.solver == "llm":
        client = OpenAICompatibleClient.from_env()
        if not client.available():
            print("OPENAI_API_KEY is not set; llm solver is unavailable.", file=sys.stderr)
            return 2
    solver = build_solver(args.solver, llm_client=client)
    bundles = load_suite(_suite_path(args.suite))
    if args.problem_id:
        bundles = [bundle for bundle in bundles if bundle.id == args.problem_id]
        if not bundles:
            print(f"unknown problem {args.problem_id}", file=sys.stderr)
            return 2
    report = evaluate_suite(bundles, solver)
    out_dir = Path(args.out).resolve()
    json_path, md_path = write_eval_outputs(report, out_dir)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.to_markdown())
        print(f"wrote {json_path}")
        print(f"wrote {md_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="htsev",
        description="Hard to Solve, Easy to Verify — problem generation and evaluation.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list", help="List problems in a suite")
    list_parser.add_argument("--suite", help="Suite directory (default: packaged seeds)")
    list_parser.add_argument("--json", action="store_true")
    list_parser.set_defaults(func=cmd_list)

    validate_parser = sub.add_parser("validate", help="Run verifier soundness checks")
    validate_parser.add_argument("problem_id", nargs="?", help="Optional problem id")
    validate_parser.add_argument("--suite", help="Suite directory (default: packaged seeds)")
    validate_parser.add_argument("--repeats", type=int, default=3)
    validate_parser.add_argument("--json", action="store_true")
    validate_parser.set_defaults(func=cmd_validate)

    generate_parser = sub.add_parser("generate", help="Generate problems")
    generate_parser.add_argument("--offline", action="store_true", help="Use the parametric template generator")
    generate_parser.add_argument("--family", choices=sorted(FAMILIES), help="Problem family")
    generate_parser.add_argument("--tier", type=int, choices=[1, 2, 3])
    generate_parser.add_argument("--count", type=int, default=1)
    generate_parser.add_argument("--seed", type=int, default=1)
    generate_parser.add_argument("--out", default="generated")
    generate_parser.add_argument("--max-attempts", type=int, default=6)
    generate_parser.add_argument("--json", action="store_true")
    generate_parser.set_defaults(func=cmd_generate)

    serve_parser = sub.add_parser("serve", help="Start the interactive web app")
    serve_parser.add_argument("--host", default=None, help="Bind address (default: HOST or 0.0.0.0)")
    serve_parser.add_argument("--port", type=int, default=None, help="Port (default: PORT or 8765)")
    serve_parser.set_defaults(func=cmd_serve)

    eval_parser = sub.add_parser("eval", help="Evaluate a solver on a suite")
    eval_parser.add_argument("--solver", choices=["oracle", "naive", "baseline", "llm"], default="oracle")
    eval_parser.add_argument("--suite", help="Suite directory (default: packaged seeds)")
    eval_parser.add_argument("--problem-id")
    eval_parser.add_argument("--out", default="eval-out")
    eval_parser.add_argument("--json", action="store_true")
    eval_parser.set_defaults(func=cmd_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
