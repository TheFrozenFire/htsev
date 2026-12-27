"""Command-line interface for htsev."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from htsev.bundle import default_suite_dir, get_problem, load_suite
from htsev.captcha import CaptchaError, ChallengeStore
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


def _captcha_store(value: str | None) -> ChallengeStore:
    return ChallengeStore(Path(value).resolve() if value else Path("htsev-captcha").resolve())


def _print_captcha(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2))
        return
    problem = payload["problem"]
    print(f"challenge {payload['challenge_id']}")
    print(
        f"family {payload['family']}  tier {payload['tier']}  "
        f"attempts {payload['attempts']}/{payload['attempt_limit']}"
    )
    print(f"accepted {payload['accepted']}  closed {payload['closed']}")
    print()
    print(problem["title"])
    print(problem["prompt"])
    print()
    print(problem["solution_format"])


def cmd_captcha_issue(args: argparse.Namespace) -> int:
    store = _captcha_store(args.store)
    try:
        record = store.issue(family=args.family, tier=args.tier, seed=args.seed)
        payload = store.describe(record.challenge_id)
    except CaptchaError as exc:
        print(exc.message, file=sys.stderr)
        return 1 if exc.status >= 500 else 2
    _print_captcha(payload, args.json)
    return 0


def cmd_captcha_show(args: argparse.Namespace) -> int:
    store = _captcha_store(args.store)
    try:
        payload = store.describe(args.challenge_id)
    except FileNotFoundError:
        print(f"unknown challenge {args.challenge_id}", file=sys.stderr)
        return 2
    _print_captcha(payload, args.json)
    return 0


def cmd_captcha_submit(args: argparse.Namespace) -> int:
    store = _captcha_store(args.store)
    if args.candidate is None:
        raw = sys.stdin.read()
    else:
        raw = Path(args.candidate).read_text(encoding="utf-8")
    try:
        payload = store.submit(args.challenge_id, raw)
    except FileNotFoundError:
        print(f"unknown challenge {args.challenge_id}", file=sys.stderr)
        return 2
    except CaptchaError as exc:
        print(exc.message, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        status = "accepted" if payload["ok"] else "rejected"
        print(
            f"{status}  code={payload['code']}  attempts={payload['attempts']}  "
            f"latency_ms={payload['latency_ms']}"
        )
        print(payload["reason"])
    return 0 if payload["ok"] else 1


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

    captcha_parser = sub.add_parser("captcha", help="Issue and grade agent-CAPTCHA challenges")
    captcha_sub = captcha_parser.add_subparsers(dest="captcha_command", required=True)

    captcha_issue = captcha_sub.add_parser("issue", help="Mint a challenge with no witness attached")
    captcha_issue.add_argument("--family", choices=sorted(FAMILIES))
    captcha_issue.add_argument("--tier", type=int, choices=[1, 2, 3])
    captcha_issue.add_argument(
        "--seed",
        type=int,
        default=1,
        help="Local reproducible seed. Not used by the HTTP feed.",
    )
    captcha_issue.add_argument("--store", help="Challenge directory (default: ./htsev-captcha)")
    captcha_issue.add_argument("--json", action="store_true")
    captcha_issue.set_defaults(func=cmd_captcha_issue)

    captcha_show = captcha_sub.add_parser("show", help="Print a challenge without its witness")
    captcha_show.add_argument("challenge_id")
    captcha_show.add_argument("--store", help="Challenge directory (default: ./htsev-captcha)")
    captcha_show.add_argument("--json", action="store_true")
    captcha_show.set_defaults(func=cmd_captcha_show)

    captcha_submit = captcha_sub.add_parser("submit", help="Grade a witness against a challenge")
    captcha_submit.add_argument("challenge_id")
    captcha_submit.add_argument("--candidate", help="Witness file. Omit to read stdin.")
    captcha_submit.add_argument("--store", help="Challenge directory (default: ./htsev-captcha)")
    captcha_submit.add_argument("--json", action="store_true")
    captcha_submit.set_defaults(func=cmd_captcha_submit)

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
