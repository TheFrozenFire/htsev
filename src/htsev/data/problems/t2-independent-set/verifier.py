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


N = 29
K = 11
EDGES = [(19, 26), (1, 4), (18, 19), (4, 23), (1, 16), (9, 16), (6, 27), (3, 14), (14, 23), (13, 15), (3, 13), (13, 28), (4, 13), (9, 24), (13, 22), (1, 22), (13, 14), (15, 26), (2, 14), (9, 14), (0, 6), (4, 24), (0, 14), (4, 19), (3, 21), (4, 22), (4, 18), (16, 28), (1, 3), (14, 18), (13, 24), (14, 28), (15, 22), (9, 19), (12, 20), (16, 25), (19, 23), (0, 28), (1, 23), (2, 24), (15, 16), (13, 19), (3, 15), (13, 16), (2, 13), (14, 15), (7, 21), (3, 28), (16, 22), (10, 21), (7, 18), (15, 24), (19, 28), (21, 24), (2, 18), (7, 27), (13, 17), (1, 15), (1, 24), (19, 21), (0, 16), (12, 16), (19, 27), (15, 23), (19, 24), (7, 13), (16, 27), (15, 28), (3, 19), (13, 18), (1, 19), (7, 16), (13, 25), (3, 16), (7, 14), (16, 19), (16, 24), (1, 18), (15, 25), (18, 28), (7, 9), (0, 18), (2, 3), (0, 13), (3, 26), (5, 9), (9, 28), (18, 24), (3, 7), (4, 7), (7, 28), (14, 19), (4, 14), (17, 24), (11, 23), (24, 25), (4, 26), (21, 28), (3, 18), (1, 12), (18, 27), (1, 13), (24, 27), (15, 19), (1, 28), (1, 17), (16, 17), (4, 28), (8, 9), (23, 24), (3, 17), (7, 24), (24, 26), (11, 26), (16, 21), (2, 20), (18, 26), (10, 17), (7, 12), (3, 12), (5, 22), (12, 15), (2, 28), (7, 17), (22, 28), (3, 27), (3, 24), (24, 28), (4, 25), (4, 12), (14, 16), (4, 15), (18, 25), (8, 25), (3, 4), (15, 18), (16, 18), (0, 1)]
EDGE_SET = set((min(a, b), max(a, b)) for a, b in EDGES)

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "vertices" not in candidate:
        return malformed("candidate must contain key vertices")
    vertices = candidate["vertices"]
    if not isinstance(vertices, list):
        return malformed("vertices must be a list")
    if len(vertices) == 0:
        return reject("empty vertex set")
    if any(type(x) is not int for x in vertices):
        return malformed("vertices must be integers")
    if len(set(vertices)) != len(vertices):
        return reject("duplicate vertices")
    if any(v < 0 or v >= N for v in vertices):
        return reject("vertex id out of range")
    chosen = sorted(vertices)
    for i, a in enumerate(chosen):
        for b in chosen[i + 1 :]:
            if (a, b) in EDGE_SET:
                return reject("set is not independent", {"edge": [a, b]})
    if len(chosen) < K:
        return reject("independent set is smaller than the threshold", {"size": len(chosen)})
    return accept("independent set meets the threshold", {"size": len(chosen)})

if __name__ == "__main__":
    main()
