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


N = 18
K = 3
EDGES = [(0, 6), (0, 9), (0, 12), (0, 13), (0, 14), (0, 16), (1, 6), (1, 7), (1, 12), (1, 13), (2, 7), (2, 9), (2, 12), (2, 13), (3, 7), (3, 8), (3, 9), (3, 11), (3, 12), (3, 13), (3, 14), (3, 15), (4, 6), (4, 7), (4, 8), (4, 9), (4, 12), (4, 13), (4, 17), (5, 10), (5, 12), (5, 13), (5, 14), (6, 12), (6, 17), (7, 13), (7, 14), (7, 15), (7, 17), (8, 14), (8, 15), (8, 17), (9, 14), (10, 12), (10, 17), (11, 15), (11, 16), (11, 17)]

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "colors" not in candidate:
        return malformed("candidate must contain key colors")
    colors = candidate["colors"]
    if not isinstance(colors, list):
        return malformed("colors must be a list")
    if len(colors) == 0:
        return reject("empty coloring")
    if any(type(color) is not int for color in colors):
        return malformed("colors must be integers")
    if len(colors) != N:
        return reject("coloring must assign every vertex", {"length": len(colors)})
    if any(color < 0 or color >= K for color in colors):
        return reject("color out of range")
    for left, right in EDGES:
        if colors[left] == colors[right]:
            return reject("edge is monochromatic", {"edge": [left, right]})
    return accept("proper coloring", {"colors_used": len(set(colors))})

if __name__ == "__main__":
    main()
