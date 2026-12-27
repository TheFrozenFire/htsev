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


from argon2.low_level import Type, hash_secret_raw

CHALLENGE = 'htsev-hybrid-13-6407400315'
SALT = 'htsev-argon2-pow'
TIME_COST = 1
MEMORY_COST = 8192
PARALLELISM = 1
HASH_LEN = 32
DIFFICULTY_BITS = 8

def leading_zero_bits(digest):
    bits = 0
    for byte in digest:
        if byte == 0:
            bits += 8
            continue
        for shift in range(7, -1, -1):
            if byte & (1 << shift):
                return bits
            bits += 1
    return bits

def argon2_digest(nonce):
    return hash_secret_raw(
        secret=(CHALLENGE + nonce).encode("utf-8"),
        salt=SALT.encode("utf-8"),
        time_cost=TIME_COST,
        memory_cost=MEMORY_COST,
        parallelism=PARALLELISM,
        hash_len=HASH_LEN,
        type=Type.ID,
    )

DIGIT_SUM = 26

def verify(candidate):
    if not isinstance(candidate, dict):
        return malformed("candidate must be a JSON object")
    if "nonce" not in candidate:
        return malformed("candidate must contain key nonce")
    nonce = candidate["nonce"]
    if nonce == "" or nonce is None:
        return reject("empty nonce")
    if type(nonce) is int:
        nonce = str(nonce)
    if type(nonce) is not str:
        return malformed("nonce must be a string or integer")
    if not nonce.isdigit() or len(nonce) < 3:
        return reject("nonce must be a decimal string with at least 3 digits")
    if sum(int(ch) for ch in nonce) != DIGIT_SUM:
        return reject("nonce digits do not sum to the required total")
    digest = argon2_digest(nonce)
    bits = leading_zero_bits(digest)
    if bits < DIFFICULTY_BITS:
        return reject("Argon2id digest does not meet the difficulty target", {"bits": bits})
    return accept("hybrid constrained preimage accepted", {"bits": bits, "digit_sum": DIGIT_SUM})

if __name__ == "__main__":
    main()
