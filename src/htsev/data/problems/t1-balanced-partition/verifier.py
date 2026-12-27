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


NUMBERS = [10, 24, 38, 11, 18, 26, 7, 32, 13, 37]
MUST_A = 13
MUST_B = 26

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
        return reject("side sums differ by more than 1", {"sum_a": sum_a, "sum_b": sum_b})
    return accept("balanced partition", {"sum_a": sum_a, "sum_b": sum_b, "size": len(side_a)})

if __name__ == "__main__":
    main()
