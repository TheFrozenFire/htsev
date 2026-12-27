"""Versioned problem specification and verifier result models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

SCHEMA_VERSION = "1.0"
SUPPORTED_SCHEMA_PREFIX = "1."
VALID_TIERS = (1, 2, 3)
INVALID_KINDS = (
    "malformed",
    "empty",
    "near_miss",
    "cheating",
    "wrong_type",
    "adversarial",
)
VERIFIER_CODES = ("ok", "reject", "malformed", "error")


class SchemaError(ValueError):
    """Raised when a problem specification is invalid."""


@dataclass(frozen=True)
class ResourceLimits:
    timeout_seconds: float
    memory_mb: int

    def to_dict(self) -> dict[str, Any]:
        return {"timeout_seconds": self.timeout_seconds, "memory_mb": self.memory_mb}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, field_name: str) -> ResourceLimits:
        if not isinstance(data, Mapping):
            raise SchemaError(f"{field_name} must be an object")
        try:
            timeout = float(data["timeout_seconds"])
            memory = int(data["memory_mb"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SchemaError(f"{field_name} needs timeout_seconds and memory_mb") from exc
        if timeout <= 0:
            raise SchemaError(f"{field_name}.timeout_seconds must be positive")
        if memory <= 0:
            raise SchemaError(f"{field_name}.memory_mb must be positive")
        return cls(timeout_seconds=timeout, memory_mb=memory)


@dataclass(frozen=True)
class SoundnessCase:
    id: str
    path: str
    encoding: str = "json"
    kind: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "path": self.path,
            "encoding": self.encoding,
        }
        if self.kind is not None:
            payload["kind"] = self.kind
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, require_kind: bool) -> SoundnessCase:
        if not isinstance(data, Mapping):
            raise SchemaError("soundness case must be an object")
        case_id = str(data.get("id") or "").strip()
        path = str(data.get("path") or "").strip()
        encoding = str(data.get("encoding") or "json").strip()
        kind = data.get("kind")
        if not case_id or not path:
            raise SchemaError("soundness case requires id and path")
        if encoding not in {"json", "raw"}:
            raise SchemaError(f"unsupported case encoding: {encoding}")
        if require_kind:
            if kind not in INVALID_KINDS:
                raise SchemaError(
                    f"invalid case {case_id!r} needs kind in {INVALID_KINDS}"
                )
        elif kind is not None:
            raise SchemaError(f"valid case {case_id!r} must not set kind")
        return cls(id=case_id, path=path, encoding=encoding, kind=kind)


@dataclass(frozen=True)
class SoundnessSpec:
    valid: tuple[SoundnessCase, ...]
    invalid: tuple[SoundnessCase, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": [case.to_dict() for case in self.valid],
            "invalid": [case.to_dict() for case in self.invalid],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SoundnessSpec:
        if not isinstance(data, Mapping):
            raise SchemaError("soundness must be an object")
        valid_raw = data.get("valid")
        invalid_raw = data.get("invalid")
        if not isinstance(valid_raw, list) or not valid_raw:
            raise SchemaError("soundness.valid must be a non-empty list")
        if not isinstance(invalid_raw, list) or len(invalid_raw) < 2:
            raise SchemaError("soundness.invalid must list at least two cases")
        valid = tuple(SoundnessCase.from_dict(item, require_kind=False) for item in valid_raw)
        invalid = tuple(SoundnessCase.from_dict(item, require_kind=True) for item in invalid_raw)
        kinds = {case.kind for case in invalid}
        missing = [kind for kind in ("malformed", "empty", "near_miss", "cheating") if kind not in kinds]
        if missing:
            raise SchemaError(
                "soundness.invalid must include kinds: " + ", ".join(missing)
            )
        return cls(valid=valid, invalid=invalid)


@dataclass(frozen=True)
class ProblemSpec:
    schema_version: str
    id: str
    title: str
    tier: int
    category: str
    prompt: str
    solution_format: str
    verifier_limits: ResourceLimits
    solver_limits: ResourceLimits
    metadata: dict[str, Any] = field(default_factory=dict)
    soundness: SoundnessSpec | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema_version": self.schema_version,
            "id": self.id,
            "title": self.title,
            "tier": self.tier,
            "category": self.category,
            "prompt": self.prompt,
            "solution_format": self.solution_format,
            "limits": {
                "verifier": self.verifier_limits.to_dict(),
                "solver": self.solver_limits.to_dict(),
            },
            "metadata": dict(self.metadata),
        }
        if self.soundness is not None:
            payload["soundness"] = self.soundness.to_dict()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProblemSpec:
        if not isinstance(data, Mapping):
            raise SchemaError("problem spec must be an object")
        version = str(data.get("schema_version") or "")
        if not version.startswith(SUPPORTED_SCHEMA_PREFIX):
            raise SchemaError(
                f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}"
            )
        problem_id = str(data.get("id") or "").strip()
        if not problem_id or any(ch in problem_id for ch in "/\\ ") or problem_id.startswith("."):
            raise SchemaError("id must be a non-empty slug without spaces or path separators")
        title = str(data.get("title") or "").strip()
        prompt = str(data.get("prompt") or "").strip()
        solution_format = str(data.get("solution_format") or "").strip()
        category = str(data.get("category") or "").strip()
        if not title or not prompt or not solution_format or not category:
            raise SchemaError("title, category, prompt, and solution_format are required")
        try:
            tier = int(data.get("tier"))
        except (TypeError, ValueError) as exc:
            raise SchemaError("tier must be an integer") from exc
        if tier not in VALID_TIERS:
            raise SchemaError(f"tier must be one of {VALID_TIERS}")
        limits = data.get("limits")
        if not isinstance(limits, Mapping):
            raise SchemaError("limits must be an object")
        metadata = data.get("metadata") or {}
        if not isinstance(metadata, Mapping):
            raise SchemaError("metadata must be an object")
        soundness_raw = data.get("soundness")
        soundness = SoundnessSpec.from_dict(soundness_raw) if soundness_raw is not None else None
        return cls(
            schema_version=version,
            id=problem_id,
            title=title,
            tier=tier,
            category=category,
            prompt=prompt,
            solution_format=solution_format,
            verifier_limits=ResourceLimits.from_dict(
                limits.get("verifier") or {}, field_name="limits.verifier"
            ),
            solver_limits=ResourceLimits.from_dict(
                limits.get("solver") or {}, field_name="limits.solver"
            ),
            metadata=dict(metadata),
            soundness=soundness,
        )


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    code: str
    reason: str
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "code": self.code,
            "reason": self.reason,
            "metrics": dict(self.metrics),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VerifyResult:
        if not isinstance(data, Mapping):
            raise SchemaError("verifier result must be an object")
        if "ok" not in data or "reason" not in data:
            raise SchemaError("verifier result requires ok and reason")
        ok = bool(data["ok"])
        reason = str(data["reason"])
        code = str(data.get("code") or ("ok" if ok else "reject"))
        if code not in VERIFIER_CODES:
            raise SchemaError(f"verifier code must be one of {VERIFIER_CODES}")
        if ok and code != "ok":
            raise SchemaError("successful verifier result must use code 'ok'")
        if not ok and code == "ok":
            raise SchemaError("failed verifier result cannot use code 'ok'")
        metrics = data.get("metrics") or {}
        if not isinstance(metrics, Mapping):
            raise SchemaError("metrics must be an object")
        return cls(ok=ok, code=code, reason=reason, metrics=dict(metrics))


def spec_from_json_obj(data: Mapping[str, Any]) -> ProblemSpec:
    return ProblemSpec.from_dict(data)


def dump_dataclass(obj: Any) -> dict[str, Any]:
    return asdict(obj)
