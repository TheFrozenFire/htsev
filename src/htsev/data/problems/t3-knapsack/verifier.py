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


WEIGHTS = [612875, 499822, 911412, 383698, 448920, 369230, 248709, 868857, 804931, 803964, 631961, 759046, 357330, 181049, 1027597, 93781, 326529, 468368, 920320, 848188, 505483, 330179, 967001, 591504, 906886, 398390, 737174, 952975, 783217, 824990, 486634, 209758, 643494, 130749, 212212, 917618]
VALUES = [895614, 983371, 271649, 223782, 991224, 805378, 624277, 651576, 906277, 784681, 285747, 412652, 631728, 195035, 990858, 815885, 735338, 138074, 389755, 495110, 151376, 597466, 965983, 562664, 736808, 694621, 214021, 781305, 917193, 494061, 918424, 596188, 1030199, 418258, 84236, 519340]
CAPACITY = 8426934
TARGET = 8265772

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "indices" not in candidate:
        return malformed("candidate must contain key indices")
    indices = candidate["indices"]
    if not isinstance(indices, list):
        return malformed("indices must be a list")
    if len(indices) == 0:
        return reject("empty subset")
    if any(type(index) is not int for index in indices):
        return malformed("indices must be integers")
    if len(set(indices)) != len(indices):
        return reject("duplicate indices")
    if any(index < 0 or index >= len(WEIGHTS) for index in indices):
        return reject("index out of range")
    weight = 0
    value = 0
    for index in indices:
        weight += WEIGHTS[index]
        value += VALUES[index]
    if weight > CAPACITY:
        return reject("subset exceeds the capacity", {"weight": weight})
    if value < TARGET:
        return reject("subset misses the value target", {"value": value})
    return accept("feasible knapsack subset", {"weight": weight, "value": value, "size": len(indices)})

if __name__ == "__main__":
    main()
