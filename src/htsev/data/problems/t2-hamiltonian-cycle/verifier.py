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


N = 22
EDGES = [(0, 4), (0, 9), (0, 13), (0, 14), (0, 15), (0, 16), (0, 21), (1, 2), (1, 6), (1, 18), (2, 9), (2, 12), (2, 17), (2, 18), (2, 21), (3, 9), (3, 12), (3, 14), (3, 15), (4, 20), (5, 6), (5, 12), (5, 19), (6, 16), (6, 18), (7, 8), (7, 10), (7, 16), (7, 19), (8, 10), (8, 12), (8, 13), (9, 10), (9, 20), (10, 14), (11, 13), (11, 18), (14, 17), (14, 20), (15, 20), (16, 19), (17, 21), (19, 20), (19, 21)]
EDGE_SET = set((min(a, b), max(a, b)) for a, b in EDGES)

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "order" not in candidate:
        return malformed("candidate must contain key order")
    order = candidate["order"]
    if not isinstance(order, list):
        return malformed("order must be a list")
    if len(order) == 0:
        return reject("empty order")
    if any(type(vertex) is not int for vertex in order):
        return malformed("order must contain integers")
    if len(order) != N:
        return reject("order must visit every vertex", {"length": len(order)})
    if len(set(order)) != len(order):
        return reject("order repeats a vertex")
    if any(vertex < 0 or vertex >= N for vertex in order):
        return reject("vertex id out of range")
    for index in range(N):
        left = order[index]
        right = order[(index + 1) % N]
        if (min(left, right), max(left, right)) not in EDGE_SET:
            return reject("consecutive vertices are not joined by an edge", {"edge": [left, right]})
    return accept("order is a Hamiltonian cycle", {"start": order[0]})

if __name__ == "__main__":
    main()
