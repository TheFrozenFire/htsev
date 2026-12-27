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
EDGES = [(0, 11), (0, 16), (0, 17), (0, 18), (0, 20), (0, 21), (0, 23), (0, 28), (1, 11), (1, 18), (1, 22), (1, 24), (1, 25), (1, 26), (1, 28), (2, 12), (2, 17), (2, 18), (2, 19), (2, 21), (2, 23), (2, 28), (3, 12), (3, 19), (3, 21), (3, 23), (3, 24), (3, 26), (3, 28), (4, 13), (4, 18), (4, 20), (4, 24), (4, 26), (4, 27), (4, 28), (5, 13), (5, 17), (5, 19), (5, 21), (5, 23), (5, 27), (5, 28), (6, 14), (6, 17), (6, 19), (6, 21), (6, 22), (6, 25), (6, 27), (7, 14), (7, 17), (7, 20), (7, 21), (7, 22), (7, 24), (7, 25), (8, 15), (8, 18), (8, 19), (8, 20), (8, 21), (8, 26), (8, 27), (9, 15), (9, 19), (9, 22), (9, 23), (9, 24), (9, 25), (9, 28), (10, 16), (10, 21), (10, 22), (10, 25), (10, 26), (10, 27), (10, 28), (17, 18), (17, 19), (17, 20), (17, 21), (17, 22), (17, 24), (17, 25), (17, 26), (17, 27), (17, 28), (18, 19), (18, 20), (18, 21), (18, 22), (18, 23), (18, 24), (18, 25), (18, 26), (18, 27), (18, 28), (19, 20), (19, 21), (19, 22), (19, 23), (19, 24), (19, 25), (19, 26), (19, 27), (19, 28), (20, 22), (20, 23), (20, 25), (20, 26), (20, 27), (20, 28), (21, 22), (21, 23), (21, 24), (21, 25), (21, 26), (21, 27), (21, 28), (22, 23), (22, 24), (22, 25), (22, 26), (22, 27), (23, 26), (23, 27), (23, 28), (24, 25), (24, 26), (24, 27), (24, 28), (25, 26), (25, 27), (25, 28), (26, 27), (26, 28), (27, 28)]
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
