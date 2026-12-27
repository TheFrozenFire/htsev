from __future__ import annotations

from htsev.hygiene import check_verifier_source

CLEAN = '''
import json
import sys

def verify(candidate):
    return {"ok": False, "code": "reject", "reason": "no", "metrics": {}}

def main():
    json.dump(verify(None), sys.stdout)

if __name__ == "__main__":
    main()
'''


def test_clean_verifier_passes_hygiene():
    report = check_verifier_source(CLEAN)
    assert report.ok, report.issues


def test_network_and_file_side_effects_fail_hygiene():
    dirty = CLEAN.replace("import json", "import json\nimport socket\nimport os")
    report = check_verifier_source(dirty)
    assert not report.ok
    joined = " ".join(report.issues)
    assert "socket" in joined
    assert "os" in joined


def test_argon2_is_allowlisted_for_pow_verifiers():
    source = CLEAN.replace("import json", "import json\nfrom argon2.low_level import hash_secret_raw")
    report = check_verifier_source(source)
    assert report.ok, report.issues


def test_open_and_eval_are_forbidden():
    dirty = CLEAN.replace(
        "return {\"ok\": False, \"code\": \"reject\", \"reason\": \"no\", \"metrics\": {}}",
        "open('x'); eval('1'); return {\"ok\": False, \"code\": \"reject\", \"reason\": \"no\", \"metrics\": {}}",
    )
    report = check_verifier_source(dirty)
    assert not report.ok
