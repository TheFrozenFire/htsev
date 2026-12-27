"""Static hygiene checks for self-contained verifiers."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_MODULES = frozenset(
    {
        "json",
        "sys",
        "math",
        "itertools",
        "collections",
        "functools",
        "operator",
        "re",
        "hashlib",
        "typing",
        "dataclasses",
        "enum",
        "heapq",
        "bisect",
        "array",
        "copy",
        "decimal",
        "fractions",
        "statistics",
        "string",
        "textwrap",
        "collections.abc",
        "argon2",
        "argon2.low_level",
    }
)

FORBIDDEN_MODULES = frozenset(
    {
        "os",
        "os.path",
        "sysconfig",
        "socket",
        "ssl",
        "http",
        "http.client",
        "urllib",
        "urllib.request",
        "urllib.parse",
        "requests",
        "httpx",
        "aiohttp",
        "ftplib",
        "smtplib",
        "subprocess",
        "multiprocessing",
        "threading",
        "ctypes",
        "pathlib",
        "shutil",
        "tempfile",
        "glob",
        "pickle",
        "shelve",
        "sqlite3",
        "asyncio",
        "selectors",
        "signal",
        "resource",
        "pty",
        "fcntl",
        "mmap",
        "webbrowser",
        "xmlrpc",
        "importlib",
        "pkgutil",
        "runpy",
        "random",
        "secrets",
        "time",
        "datetime",
        "calendar",
        "uuid",
    }
)

FORBIDDEN_CALLS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "open",
        "input",
        "breakpoint",
        "exit",
        "quit",
    }
)

FORBIDDEN_ATTRS = frozenset(
    {
        "system",
        "popen",
        "remove",
        "unlink",
        "rmdir",
        "mkdir",
        "makedirs",
        "chmod",
        "chown",
        "rename",
        "replace",
        "walk",
        "listdir",
        "scandir",
        "getenv",
        "putenv",
        "unsetenv",
        "execv",
        "execve",
        "fork",
        "kill",
        "spawn",
    }
)


@dataclass
class HygieneReport:
    ok: bool
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "issues": list(self.issues)}


class _HygieneVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.issues: list[str] = []

    def _add(self, node: ast.AST, message: str) -> None:
        lineno = getattr(node, "lineno", "?")
        self.issues.append(f"line {lineno}: {message}")

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._check_module(node, alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if node.level and node.level > 0:
            self._add(node, "relative imports are forbidden")
        self._check_module(node, module)
        self.generic_visit(node)

    def _check_module(self, node: ast.AST, name: str) -> None:
        root = name.split(".")[0]
        if name in FORBIDDEN_MODULES or root in FORBIDDEN_MODULES:
            self._add(node, f"forbidden import {name!r}")
            return
        if name not in ALLOWED_MODULES and root not in ALLOWED_MODULES:
            self._add(node, f"import {name!r} is outside the verifier whitelist")

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name) and func.id in FORBIDDEN_CALLS:
            self._add(node, f"forbidden call {func.id}()")
        if isinstance(func, ast.Attribute) and func.attr in FORBIDDEN_ATTRS:
            self._add(node, f"forbidden attribute call {func.attr}()")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in {"__subclasses__", "__globals__", "__code__", "__reduce__"}:
            self._add(node, f"forbidden attribute {node.attr}")
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        self._add(node, "with-statements are forbidden in verifiers")
        self.generic_visit(node)


def check_verifier_source(source: str) -> HygieneReport:
    issues: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return HygieneReport(ok=False, issues=[f"syntax error: {exc}"])

    visitor = _HygieneVisitor()
    visitor.visit(tree)
    issues.extend(visitor.issues)

    defined = {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if "verify" not in defined:
        issues.append("verifier must define verify(candidate)")
    if "main" not in defined:
        issues.append("verifier must define main() as the process entry point")

    lowered = source.lower()
    for needle, label in (
        ("socket.", "network socket usage"),
        ("urllib.", "network urllib usage"),
        ("http.client", "HTTP client usage"),
        ("subprocess.", "subprocess usage"),
    ):
        if needle in lowered and not any(label in issue for issue in issues):
            issues.append(f"source text suggests {label}")

    return HygieneReport(ok=not issues, issues=issues)


def check_verifier_file(path: Path) -> HygieneReport:
    return check_verifier_source(path.read_text(encoding="utf-8"))
