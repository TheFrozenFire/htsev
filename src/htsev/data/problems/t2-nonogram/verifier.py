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


SIZE = 10
ROW_CLUES = [[2], [3, 3], [1, 1, 2, 2], [1, 1], [6, 1], [2, 1, 1, 1], [1, 1, 3], [1, 2, 1], [1, 2, 1], [5, 1]]
COL_CLUES = [[1, 1], [2, 2, 1], [1, 2, 1, 2], [2, 1, 1], [6], [1, 1, 3], [5, 1], [2, 2], [2, 1, 4], [1, 1]]

def runs(bits):
    out = []
    count = 0
    for value in bits:
        if value == 1:
            count += 1
        elif count:
            out.append(count)
            count = 0
    if count:
        out.append(count)
    return out or [0]

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "grid" not in candidate:
        return malformed("candidate must contain key grid")
    grid = candidate["grid"]
    if not isinstance(grid, list):
        return malformed("grid must be a list of rows")
    if len(grid) == 0:
        return reject("empty grid")
    if len(grid) != SIZE:
        return reject("grid has wrong number of rows")
    clean = []
    for row in grid:
        if not isinstance(row, list) or len(row) != SIZE:
            return malformed("each grid row must be a list of length SIZE")
        if any(type(x) is not int or x not in (0, 1) for x in row):
            return malformed("grid cells must be integers 0 or 1")
        clean.append(row)
    for i, row in enumerate(clean):
        if runs(row) != ROW_CLUES[i]:
            return reject("row clue mismatch", {"row": i, "got": runs(row)})
    for c in range(SIZE):
        column = [clean[r][c] for r in range(SIZE)]
        if runs(column) != COL_CLUES[c]:
            return reject("column clue mismatch", {"column": c, "got": runs(column)})
    filled = sum(sum(row) for row in clean)
    return accept("grid matches every clue", {"filled": filled})

if __name__ == "__main__":
    main()
