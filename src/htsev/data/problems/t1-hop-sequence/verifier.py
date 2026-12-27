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


LENGTH = 6
START = 2
END = 14
MIN_GAP = 4
TARGET_SUM = 48
PRIMES = [2, 3, 5, 7, 11, 13]

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "sequence" not in candidate:
        return malformed("candidate must contain key sequence")
    seq = candidate["sequence"]
    if not isinstance(seq, list):
        return malformed("sequence must be a list")
    if len(seq) == 0:
        return reject("empty sequence")
    if any(type(x) is not int for x in seq):
        return malformed("sequence must contain integers")
    if len(seq) != LENGTH:
        return reject("sequence has wrong length", {"length": len(seq)})
    if len(set(seq)) != len(seq):
        return reject("sequence values must be distinct")
    if any(x < 1 or x > 15 for x in seq):
        return reject("sequence values must be in 1..15")
    if seq[0] != START or seq[-1] != END:
        return reject("sequence has wrong endpoints")
    for i in range(len(seq) - 1):
        if abs(seq[i + 1] - seq[i]) < MIN_GAP:
            return reject("consecutive values are closer than the minimum gap")
    total = sum(seq)
    if total != TARGET_SUM:
        return reject("sequence sum is incorrect", {"sum": total})
    prime_count = sum(1 for x in seq if x in PRIMES)
    if prime_count < 2:
        return reject("sequence needs at least two primes", {"primes": prime_count})
    return accept("sequence satisfies all constraints", {"sum": total, "primes": prime_count})

if __name__ == "__main__":
    main()
