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


VALUES = [688297025304989, 838670855197271, 720056520824542, 678350297850025, 598733138104729, 668438773156462, 824900947847307, 1035287027337462, 1068713364081632, 876167269326252, 742710680628157, 1038770903794554, 875805422561398, 805371460288816, 678026457845625, 990707619606801, 967123971237783, 950209319625747, 860774168644099, 611873097512319, 1080217473889232, 703492176363141, 651668423680275, 893037740984561, 970116554085057, 779448849619391, 641263118242288, 990930993363664, 1073442370176825, 746080335930433, 962950437547528, 643341639591339, 838582611217876, 1083406202224367, 866884943871479, 810213612732985, 928059473715503, 625930391776825, 1014618659063804, 637468785945246]
TARGET = 15949026040926518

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
    if any(type(x) is not int for x in indices):
        return malformed("indices must be integers")
    if len(set(indices)) != len(indices):
        return reject("duplicate indices")
    if any(i < 0 or i >= len(VALUES) for i in indices):
        return reject("index out of range")
    total = 0
    for i in indices:
        total += VALUES[i]
    if total != TARGET:
        return reject("subset sum does not match the target", {"sum": str(total)})
    return accept("subset sums to the target", {"size": len(indices)})

if __name__ == "__main__":
    main()
