import json, os, shutil, subprocess, sys, tempfile

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = [
 ("skip citation verification", 'return _verify_citations(criteria, segs, tag, lf)', 'return True'),
 ("ignore reason in decision", ' or x["reason"] != y["reason"]\n', '\n'),
 ("ignore status AND reason in decision", ' or x["status"] != y["status"]\n            or x["reason"] != y["reason"]\n', '\n'),
 ("ignore detected AND missing in decision", ' or x["detected"] != y["detected"]\n            or x["missing"] != y["missing"]\n', '\n'),
 ("ignore criterion id in decision", 'x["criterion_id"] != y["criterion_id"]', 'False'),
 ("confirm failure without independent failure", 'return mine is None and my_code == code', 'return True'),
 ("do not compare failure category", 'return mine is None and my_code == code', 'return mine is None'),
 ("verdict precedence swapped", 'if STATUS_FAIL in statuses:\n        return VERDICT_REJECTED\n    if STATUS_INDETERMINATE in statuses:\n        return VERDICT_INDETERMINATE', 'if STATUS_INDETERMINATE in statuses:\n        return VERDICT_INDETERMINATE\n    if STATUS_FAIL in statuses:\n        return VERDICT_REJECTED'),
 ("PASS allowed without evidence", 'if status == STATUS_PASS and (len(mis) > 0 or len(ev) == 0):', 'if status == STATUS_PASS and (len(mis) > 0):'),
 ("PASS allowed with missing elements", 'if status == STATUS_PASS and (len(mis) > 0 or len(ev) == 0):', 'if status == STATUS_PASS and (len(ev) == 0):'),
 ("skip content hash check", 'if content_hash != sub.content_hash:\n            _fail("CONTENT_HASH_MISMATCH")', 'if False:\n            _fail("CONTENT_HASH_MISMATCH")'),
 ("skip manifest check", 'if manifest_hash != sub.manifest_hash or len(segs) != int(sub.segment_count):\n            _fail("MANIFEST_HASH_MISMATCH")', 'if False:\n            _fail("MANIFEST_HASH_MISMATCH")'),
 ("skip stored-criteria integrity check", 'if _criteria_commitment(criteria_json) != work.criteria_hash:\n            _fail("CRITERIA_HASH_MISMATCH")', 'if False:\n            _fail("CRITERIA_HASH_MISMATCH")'),
 ("skip submission/work criteria binding", 'if sub.criteria_hash != work.criteria_hash:\n            _fail("CRITERIA_HASH_MISMATCH")', 'if False:\n            _fail("CRITERIA_HASH_MISMATCH")'),
 ("anyone may update criteria", 'def update_criteria(self, work_id: str, criteria_json: str) -> None:\n        work = self._get_work(work_id)\n        if gl.message.sender_address != work.requester:\n            _fail("NOT_REQUESTER")', 'def update_criteria(self, work_id: str, criteria_json: str) -> None:\n        work = self._get_work(work_id)'),
 ("criteria editable after activation", 'if work.status != WORK_DRAFT:\n            _fail("CRITERIA_FROZEN")', 'if False:\n            _fail("CRITERIA_FROZEN")'),
 ("anyone may submit", 'if not work.has_executor or sender != work.executor:\n            _fail("NOT_EXECUTOR")', 'if False:\n            _fail("NOT_EXECUTOR")'),
 ("executor ack not required", 'if not acknowledged:\n            _fail("ACK_REQUIRED")\n        if int(work.deliveries)', 'if int(work.deliveries)'),
 ("requester ack not required", 'if not acknowledged:\n            _fail("ACK_REQUIRED")\n        # Defensive', '# Defensive'),
 ("parallel pending deliveries allowed", 'if work.awaiting_evaluation:\n            _fail("PREVIOUS_DELIVERY_PENDING")', 'if False:\n            _fail("PREVIOUS_DELIVERY_PENDING")'),
 ("three deliveries allowed", 'MAX_DELIVERIES = 2', 'MAX_DELIVERIES = 3'),
 ("four committed attempts", 'MAX_COMMITTED_ATTEMPTS = 3', 'MAX_COMMITTED_ATTEMPTS = 4'),
 ("finalized can be re-evaluated", 'if sub.state == SUB_FINALIZED:\n            _fail("ALREADY_FINALIZED")', 'if False:\n            _fail("ALREADY_FINALIZED")'),
 ("ACCEPTED does not close work", 'if verdict == VERDICT_ACCEPTED:\n                work.status = WORK_CLOSED\n                work.close_reason = CLOSE_ACCEPTED', 'if verdict == VERDICT_ACCEPTED:\n                work.close_reason = CLOSE_ACCEPTED'),
 ("second delivery does not close work", 'elif int(work.deliveries) >= MAX_DELIVERIES:\n                work.status = WORK_CLOSED\n                work.close_reason = CLOSE_DELIVERY_LIMIT', 'elif False:\n                work.status = WORK_CLOSED\n                work.close_reason = CLOSE_DELIVERY_LIMIT'),
 ("evidence range unbounded", 'return 1 <= n <= seg_count', 'return 1 <= n'),
 ("failure retryable flag unchecked", 'if code not in RECOVERABLE_FAILURE_CODES or leader["retryable"] is not True:', 'if code not in RECOVERABLE_FAILURE_CODES:'),
 ("non-normalized leader result accepted", 'if lf is None or lf != leader["findings"]:', 'if lf is None:'),
 ("content size bound removed", 'MAX_CONTENT_BYTES = 8192', 'MAX_CONTENT_BYTES = 10_000_000'),
 ("control characters accepted", 'if _has_control_chars(content, True):\n        _fail("CONTENT_CONTROL_CHARS")', 'if False:\n        _fail("CONTENT_CONTROL_CHARS")'),
 ("failed attempt not counted", 'sub.verification_count = attempt\n            if exhausted:', 'if exhausted:'),
 ("exhaustion leaves delivery pending", 'sub.state = SUB_EXHAUSTED\n                work.awaiting_evaluation = False', 'sub.state = SUB_EXHAUSTED'),
 ("duplicate JSON keys accepted", 'if dups:\n        _fail("CRITERIA_JSON_INVALID")', 'if False:\n        _fail("CRITERIA_JSON_INVALID")'),
 ("JSON depth unchecked", 'if not _json_depth_ok(criteria_json, MAX_CRITERIA_JSON_DEPTH):\n        _fail("CRITERIA_JSON_INVALID")', 'if False:\n        _fail("CRITERIA_JSON_INVALID")'),
 ("unsandboxed-style: leader failure returns verdict", '"kind": KIND_FAILURE,\n            "schema": SCHEMA_VERSION,\n            "failure_code": code,', '"kind": KIND_FAILURE,\n            "schema": SCHEMA_VERSION,\n            "failure_code": code if code else "LLM_UNAVAILABLE",'),
 ("close allowed while evaluation pending", 'if work.awaiting_evaluation:\n            _fail("EVALUATION_PENDING")', 'if False:\n            _fail("EVALUATION_PENDING")'),
 ("explanation persisted/compared instead of dropped", '"detected": sorted(det),\n                "missing": sorted(mis),\n                "evidence": sorted(ev),\n            }', '"detected": sorted(det),\n                "missing": sorted(mis),\n                "evidence": sorted(ev),\n                "explanation": item.get("explanation", ""),\n            }'),
 ("LLM duplicate JSON keys accepted", 'if dups:\n        return None\n    return data', 'return data'),
 ("LLM JSON depth unchecked", 'if not _json_depth_ok(text, MAX_LLM_JSON_DEPTH):\n        return None', 'if False:\n        return None'),
 ("LLM response size bound removed", 'MAX_LLM_RESPONSE_BYTES = 4096', 'MAX_LLM_RESPONSE_BYTES = 10_000_000'),
 ("code fences not stripped", 'text = raw.replace("```json", "").replace("```", "").strip()', 'text = raw.strip()'),
 ("json response_format restored", 'raw = gl.nondet.exec_prompt(prompt)\n    except gl.nondet.NondetException:\n        # Classified', 'raw = gl.nondet.exec_prompt(prompt, response_format="json")\n    except gl.nondet.NondetException:\n        # Classified'),
 ("malformed classified as unavailable", 'return (None, FAIL_LLM_MALFORMED)', 'return (None, FAIL_LLM_UNAVAILABLE)'),
 ("unsandboxed run_nondet used", 'gl.vm.run_nondet_default(leader_fn, validator_fn)', 'gl.vm.run_nondet(leader_fn, validator_fn)'),
 ("schema bool accepted", 'if type(schema) is not int or schema != SCHEMA_VERSION:', 'if schema != SCHEMA_VERSION:'),
 ("comment glued under the runner header", '" }\n\n# IMPORTANT: the two lines above', '" }\n# IMPORTANT: the two lines above'),
]


def run(i):
    name, old, new = M[i]
    d = tempfile.mkdtemp(prefix="mut_")
    shutil.copytree(SRC, d, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "artifacts"))
    p = os.path.join(d, "contracts/proofmarket.py")
    s = open(p).read()
    if old not in s:
        return name, "PATTERN-NOT-FOUND"
    open(p, "w").write(s.replace(old, new, 1))
    r = subprocess.run(["pytest", "tests/direct", "-q", "-x", "-p", "no:cacheprovider"], cwd=d, capture_output=True, text=True, timeout=200)
    shutil.rmtree(d, ignore_errors=True)
    return name, ("KILLED" if r.returncode != 0 else "SURVIVED")

if __name__ == "__main__":
    lo, hi = int(sys.argv[1]), int(sys.argv[2])
    for i in range(lo, min(hi, len(M))):
        print(i, *run(i), flush=True)
