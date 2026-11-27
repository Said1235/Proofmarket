"""Operational failures vs business verdicts, bounded committed attempts, EXHAUSTED, revert semantics.

MOCKED: LLM failures are injected by wrapping gl.nondet.exec_prompt so it raises the SDK's real
exception type (gl.nondet.NondetException). Provider message strings are never classified.
"""

import json
import pathlib

import pytest

from tests.direct.helpers import CONTENT, all_pass, finding, resp, set_llm

SECRET = "secret-diagnostic-token-XYZ"


def run_failed_attempt(env, probe, sid, content=CONTENT):
    probe.fail_next = 1
    set_llm(env.vm, all_pass())
    env.evaluate(sid, content)


# ------------------------------------------------------------------ classification
def test_nondet_exception_becomes_committed_retryable_failure_not_a_verdict(env, probe):
    wid, sid = env.ready_submission()
    run_failed_attempt(env, probe, sid)
    rec = env.c.get_verification(f"{sid}#1")
    assert rec["state"] == "RETRYABLE_FAILURE"
    assert rec["failure_code"] == "LLM_UNAVAILABLE"
    assert rec["verdict"] == "" and rec["findings"] == []
    s, w = env.c.get_submission(sid), env.c.get_work(wid)
    assert s["state"] == "PENDING" and s["verification_count"] == 1
    assert w["status"] == "IN_PROGRESS" and w["last_verdict"] == "" and w["awaiting_evaluation"] is True
    assert w["deliveries"] == 1  # a failed attempt does not consume a delivery


def test_provider_diagnostic_strings_are_never_stored_or_returned(env, probe):
    wid, sid = env.ready_submission()
    run_failed_attempt(env, probe, sid)
    blob = json.dumps([env.c.get_work(wid), env.c.get_submission(sid), env.c.get_verification(f"{sid}#1")])
    assert SECRET not in blob


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        '{"findings": "x"}',
        '{"findings": []}',
        '{"nope": 1}',
        '{"findings": [], "verdict": "ACCEPTED"}',
        "[]",
    ],
)
def test_malformed_llm_output_is_an_operational_failure_not_a_rejection(env, bad):
    wid, sid = env.ready_submission()
    env.vm.clear_mocks()
    env.vm.mock_llm(r"PROOFMARKET-EVALUATION", bad)
    env.evaluate(sid)
    rec = env.c.get_verification(f"{sid}#1")
    assert rec["state"] == "RETRYABLE_FAILURE" and rec["failure_code"] == "LLM_MALFORMED_OUTPUT"
    assert rec["verdict"] == "" and rec["findings"] == []
    assert env.c.get_work(wid)["last_verdict"] == ""
    assert env.c.get_submission(sid)["state"] == "PENDING"


def test_oversized_llm_response_is_malformed(env):
    wid, sid = env.ready_submission()
    big = all_pass()
    big[0]["explanation"] = "x" * 5000  # tolerated key, but the whole response is bounded (4096 bytes)
    set_llm(env.vm, big)
    env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#1")["failure_code"] == "LLM_MALFORMED_OUTPUT"


# ------------------------------------------------------------------ validator confirmation of failures
def test_validator_confirms_failure_only_when_it_independently_hits_the_same_category(env, probe):
    wid, sid = env.ready_submission()
    run_failed_attempt(env, probe, sid)  # leader result: OPERATIONAL_FAILURE / LLM_UNAVAILABLE
    leader_result = {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "LLM_UNAVAILABLE", "retryable": True}

    # 1) validator also cannot reach the LLM => same category => confirmed
    probe.fail_next = 1
    set_llm(env.vm, all_pass())
    assert env.vm.run_validator(leader_result=leader_result) is True

    # 2) validator SUCCEEDS while the leader claims failure => disagree (leader cannot force a retry)
    probe.fail_next = 0
    set_llm(env.vm, all_pass())
    assert env.vm.run_validator(leader_result=leader_result) is False

    # 3) validator observes a DIFFERENT category (malformed output) => disagree
    env.vm.clear_mocks()
    env.vm.mock_llm(r"PROOFMARKET-EVALUATION", "garbage")
    assert env.vm.run_validator(leader_result=leader_result) is False


def test_validator_confirms_malformed_category_symmetrically(env):
    wid, sid = env.ready_submission()
    env.vm.clear_mocks()
    env.vm.mock_llm(r"PROOFMARKET-EVALUATION", "garbage")
    env.evaluate(sid)
    lr = {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "LLM_MALFORMED_OUTPUT", "retryable": True}
    assert env.vm.run_validator() is True  # captured leader result, validator also gets garbage
    set_llm(env.vm, all_pass())
    assert env.vm.run_validator(leader_result=lr) is False


@pytest.mark.parametrize(
    "bad_leader",
    [
        {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "SOMETHING_ELSE", "retryable": True},
        {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "LLM_UNAVAILABLE", "retryable": False},
        {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "LLM_UNAVAILABLE"},
        {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "VM_FAILURE", "retryable": True},
        {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "LLM_UNAVAILABLE", "retryable": True, "detail": "x"},
        {"kind": "OPERATIONAL_FAILURE", "schema": 1, "failure_code": "VALIDATOR_DISAGREEMENT", "retryable": True},
    ],
)
def test_validator_never_confirms_uncontrolled_failure_codes(env, probe, bad_leader):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)  # one real run_nondet so a validator is captured
    # even if the validator ALSO cannot reach the LLM, an uncontrolled leader claim is never confirmed
    probe.fail_next = 5
    set_llm(env.vm, all_pass())
    assert env.vm.run_validator(leader_result=bad_leader) is False


# ------------------------------------------------------------------ retry / bounded attempts / EXHAUSTED
def test_retry_after_transient_failure_succeeds_and_never_overwrites_history(env, probe):
    wid, sid = env.ready_submission()
    run_failed_attempt(env, probe, sid)
    first = env.c.get_verification(f"{sid}#1")
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#1") == first  # untouched
    second = env.c.get_verification(f"{sid}#2")
    assert second["state"] == "FINALIZED" and second["verdict"] == "ACCEPTED" and second["attempt"] == 2
    assert env.c.list_verification_ids(sid) == [f"{sid}#1", f"{sid}#2"]
    assert env.c.get_submission(sid)["final_verification_id"] == f"{sid}#2"


def test_max_three_committed_attempts_then_exhausted(env, probe):
    wid, sid = env.ready_submission()
    run_failed_attempt(env, probe, sid)
    run_failed_attempt(env, probe, sid)
    assert env.c.get_verification(f"{sid}#2")["state"] == "RETRYABLE_FAILURE"
    run_failed_attempt(env, probe, sid)
    third = env.c.get_verification(f"{sid}#3")
    assert third["state"] == "EXHAUSTED" and third["failure_code"] == "LLM_UNAVAILABLE" and third["verdict"] == ""
    s = env.c.get_submission(sid)
    assert s["state"] == "EXHAUSTED" and s["verification_count"] == 3 and s["final_verification_id"] == ""
    # evaluation is now prohibited, and no fourth record can ever exist
    set_llm(env.vm, all_pass())
    with env.vm.expect_revert("EVALUATION_EXHAUSTED"):
        env.evaluate(sid)
    assert env.c.list_verification_ids(sid) == [f"{sid}#1", f"{sid}#2", f"{sid}#3"]
    with env.vm.expect_revert("VERIFICATION_NOT_FOUND"):
        env.c.get_verification(f"{sid}#4")


def test_exhausted_first_delivery_does_not_block_the_second_delivery(env, probe):
    wid, sid1 = env.ready_submission()
    for _ in range(3):
        run_failed_attempt(env, probe, sid1)
    w = env.c.get_work(wid)
    assert w["status"] == "IN_PROGRESS" and w["awaiting_evaluation"] is False and w["last_verdict"] == ""
    sid2 = env.submit(wid, CONTENT + "\nnew")
    assert env.c.get_submission(sid2)["verification_count"] == 0  # fresh attempt budget
    set_llm(env.vm, all_pass())
    env.evaluate(sid2, CONTENT + "\nnew")
    assert env.c.get_work(wid)["last_verdict"] == "ACCEPTED"


def test_exhausted_second_delivery_closes_work_without_any_business_verdict(env, probe):
    wid, sid1 = env.ready_submission()
    for _ in range(3):
        run_failed_attempt(env, probe, sid1)
    sid2 = env.submit(wid, CONTENT + "\nnew")
    for _ in range(3):
        run_failed_attempt(env, probe, sid2, CONTENT + "\nnew")
    w = env.c.get_work(wid)
    assert w["status"] == "CLOSED" and w["close_reason"] == "EVALUATION_EXHAUSTED"
    assert w["last_verdict"] == ""  # operational exhaustion is NOT a rejection
    with env.vm.expect_revert("WORK_CLOSED"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, "x", True)


def test_no_transient_failure_ever_creates_a_finalized_rejection(env, probe):
    wid, sid = env.ready_submission()
    for _ in range(2):
        run_failed_attempt(env, probe, sid)
    for n in (1, 2):
        rec = env.c.get_verification(f"{sid}#{n}")
        assert rec["state"] != "FINALIZED" and rec["verdict"] != "REJECTED"
    assert env.c.get_submission(sid)["state"] == "PENDING"


# ------------------------------------------------------------------ finalized records are immutable
def test_finalized_verification_cannot_be_changed_or_repeated(env):
    wid, sid = env.ready_submission()
    rejected = [finding("C1", "FAIL", evidence=[]), finding("C2", detected=["E1", "E2"], evidence=["S003"])]
    set_llm(env.vm, rejected)
    env.evaluate(sid)
    before = env.c.get_verification(f"{sid}#1")
    assert before["verdict"] == "REJECTED" and before["state"] == "FINALIZED"
    set_llm(env.vm, all_pass())  # a different (accepting) model answer later must not matter
    with env.vm.expect_revert("ALREADY_FINALIZED"):
        env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#1") == before
    assert env.c.list_verification_ids(sid) == [f"{sid}#1"]


# ------------------------------------------------------------------ revert semantics
def test_reverted_transaction_does_not_increment_the_committed_counter(env, probe):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    with env.vm.expect_revert("CONTENT_HASH_MISMATCH"):
        env.evaluate(sid, CONTENT + " ")
    assert env.c.get_submission(sid)["verification_count"] == 0
    # a fatal / non-classified error is NOT converted into a persisted failure record
    orig = probe.nd.exec_prompt

    def fatal(prompt, **kw):
        raise RuntimeError("unclassified internal failure")

    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(probe.nd, "exec_prompt", fatal)
        with env.vm.expect_revert("unclassified internal failure"):
            env.evaluate(sid)
    finally:
        mp.undo()
    s = env.c.get_submission(sid)
    assert s["verification_count"] == 0 and s["state"] == "PENDING"
    assert env.c.list_verification_ids(sid) == []


def test_snapshot_revert_restores_all_storage(env, probe):
    """direct_vm.snapshot/revert (test tooling) shows nothing leaks from a discarded run."""
    wid, sid = env.ready_submission()
    snap = env.vm.snapshot()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    assert env.c.get_submission(sid)["state"] == "FINALIZED"
    env.vm.revert(snap)
    assert env.c.get_submission(sid)["state"] == "PENDING"
    assert env.c.list_verification_ids(sid) == []


def test_contract_never_persists_protocol_level_observations(env):
    src = pathlib.Path("contracts/proofmarket.py").read_text()
    for forbidden in ("EXECUTING", "VALIDATOR_DISAGREEMENT", "VM_FAILURE", "INTERNAL_ERROR", "ROTATION"):
        assert forbidden not in src, forbidden
    states = {env.mod.VER_FINALIZED, env.mod.VER_RETRYABLE_FAILURE, env.mod.VER_EXHAUSTED}
    assert states == {"FINALIZED", "RETRYABLE_FAILURE", "EXHAUSTED"}
    assert set(env.mod.RECOVERABLE_FAILURE_CODES) == {"LLM_UNAVAILABLE", "LLM_MALFORMED_OUTPUT"}


def test_only_the_sandboxed_run_nondet_default_is_used(env):
    """In GenVM v0.4 plain `gl.vm.run_nondet` is the UNSANDBOXED variant. Direct Mode cannot tell the
    two apart at run time, so this is a source-level guard."""
    import re

    src = pathlib.Path("contracts/proofmarket.py").read_text()
    code = "\n".join(line for line in src.splitlines() if not line.strip().startswith("#"))
    assert re.search(r"gl\.vm\.run_nondet_default\(", code)
    assert not re.search(r"gl\.vm\.run_nondet\(", code)
    assert "run_nondet_unsafe" not in code
    assert "eq_principle" not in code
