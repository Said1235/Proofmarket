"""Work lifecycle, authorization matrix, delivery rules (Direct Mode; no LLM involved)."""

import pytest

from tests.direct.helpers import (
    CONTENT,
    CRITERIA_IN,
    all_pass,
    canon,
    crit_json,
    keccak_hex,
    set_llm,
)

BOUNDARY_FIELDS = None


def test_create_work_commits_criteria_with_documented_encoding(env):
    wid = env.create()
    w = env.c.get_work(wid)
    assert w["status"] == "DRAFT"
    assert w["requester"] == env.to_hex(env.alice)
    assert [c["id"] for c in w["criteria"]] == ["C1", "C2"]  # contract-assigned, by position
    assert [e["id"] for e in w["criteria"][1]["elements"]] == ["E1", "E2"]
    # independent recomputation of the documented criteria commitment
    expected = keccak_hex(b"PROOFMARKET/CRITERIA/v1\x00" + canon(w["criteria"]).encode("utf-8"))
    assert w["criteria_hash"] == expected


def test_work_id_is_deterministic_and_bound_to_requester_and_nonce(env):
    a1 = env.wid(env.alice, 1)
    assert a1 == env.wid(env.alice, 1)
    assert a1 != env.wid(env.alice, 2)
    assert a1 != env.wid(env.bob, 1)
    expected = keccak_hex(
        b"PROOFMARKET/WORK/v1\x00" + bytes.fromhex(env.to_hex(env.alice)[2:]) + (1).to_bytes(32, "big")
    )
    assert a1 == expected


def test_duplicate_work_id_rejected_without_overwrite(env):
    wid = env.create(nonce=7)
    before = env.c.get_work(wid)
    with env.vm.expect_revert("WORK_EXISTS"), env.vm.prank(env.alice):
        env.c.create_work(7, "Other title", "Other", crit_json())
    assert env.c.get_work(wid) == before


def test_two_works_same_requester_and_same_nonce_other_requester_coexist(env):
    w1 = env.create(nonce=1)
    w2 = env.create(nonce=2)
    w3 = env.create(nonce=1, who=env.bob)
    assert len({w1, w2, w3}) == 3
    for w in (w1, w2, w3):
        assert env.c.get_work(w)["status"] == "DRAFT"


def test_nonce_range(env):
    with env.vm.expect_revert("NONCE_RANGE"), env.vm.prank(env.alice):
        env.c.create_work(-1, "T", "D", crit_json())
    with env.vm.expect_revert("NONCE_RANGE"), env.vm.prank(env.alice):
        env.c.create_work(2**256, "T", "D", crit_json())
    with env.vm.prank(env.alice):
        env.c.create_work(2**256 - 1, "T", "D", crit_json())  # max valid


def test_update_criteria_only_requester_and_only_in_draft(env):
    wid = env.create()
    new_items = [dict(CRITERIA_IN[0]), dict(CRITERIA_IN[0], description="Another criterion")]
    with env.vm.expect_revert("NOT_REQUESTER"), env.vm.prank(env.bob):
        env.c.update_criteria(wid, crit_json(new_items))
    old_hash = env.c.get_work(wid)["criteria_hash"]
    with env.vm.prank(env.alice):
        env.c.update_criteria(wid, crit_json(new_items))
    w = env.c.get_work(wid)
    assert w["criteria_hash"] != old_hash
    assert w["criteria"][1]["description"] == "Another criterion"
    env.activate(wid)
    frozen = env.c.get_work(wid)
    with env.vm.expect_revert("CRITERIA_FROZEN"), env.vm.prank(env.alice):
        env.c.update_criteria(wid, crit_json())
    assert env.c.get_work(wid) == frozen  # criteria and policy untouched after activation


def test_activate_requires_requester_ack_and_is_one_way(env):
    wid = env.create()
    with env.vm.expect_revert("NOT_REQUESTER"), env.vm.prank(env.bob):
        env.c.activate_work(wid, True)
    with env.vm.expect_revert("ACK_REQUIRED"), env.vm.prank(env.alice):
        env.c.activate_work(wid, False)
    assert env.c.get_work(wid)["status"] == "DRAFT"
    env.activate(wid)
    w = env.c.get_work(wid)
    assert w["status"] == "OPEN" and w["requester_ack"] is True
    with env.vm.expect_revert("NOT_DRAFT"), env.vm.prank(env.alice):
        env.c.activate_work(wid, True)  # cannot return to DRAFT / re-activate


def test_accept_only_when_open_first_acceptor_wins(env):
    wid = env.create()
    with env.vm.expect_revert("NOT_OPEN"), env.vm.prank(env.bob):
        env.c.accept_work(wid)  # still DRAFT
    env.activate(wid)
    env.accept(wid, env.bob)
    w = env.c.get_work(wid)
    assert w["status"] == "IN_PROGRESS" and w["executor"] == env.to_hex(env.bob) and w["has_executor"]
    with env.vm.expect_revert("NOT_OPEN"), env.vm.prank(env.charlie):
        env.c.accept_work(wid)
    assert env.c.get_work(wid)["executor"] == env.to_hex(env.bob)


def test_submit_only_designated_executor_with_ack(env):
    wid = env.open_work()
    with env.vm.expect_revert("NOT_IN_PROGRESS"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, CONTENT, True)  # nobody accepted yet
    env.accept(wid)
    with env.vm.expect_revert("NOT_EXECUTOR"), env.vm.prank(env.charlie):
        env.c.submit_delivery(wid, CONTENT, True)
    with env.vm.expect_revert("NOT_EXECUTOR"), env.vm.prank(env.alice):
        env.c.submit_delivery(wid, CONTENT, True)  # requester is not the executor
    with env.vm.expect_revert("ACK_REQUIRED"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, CONTENT, False)
    sid = env.submit(wid)
    s = env.c.get_submission(sid)
    assert s["seq"] == 1 and s["state"] == "PENDING" and s["executor_ack"] is True
    assert s["executor"] == env.to_hex(env.bob) and s["work_id"] == wid
    assert s["encoding"] == "utf-8/v1" and s["verification_count"] == 0


def test_submission_is_bound_to_work_executor_criteria_and_immutable(env):
    wid, sid = env.ready_submission()
    first = env.c.get_submission(sid)
    assert first["criteria_hash"] == env.c.get_work(wid)["criteria_hash"]
    assert first["content_bytes"] == len(CONTENT.encode())
    # a second delivery while the first is pending is refused; the first record is unchanged
    with env.vm.expect_revert("PREVIOUS_DELIVERY_PENDING"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, "something else", True)
    assert env.c.get_submission(sid) == first


def test_close_rules(env):
    wid = env.create()
    with env.vm.expect_revert("NOT_REQUESTER"), env.vm.prank(env.bob):
        env.c.close_work(wid)
    with env.vm.prank(env.alice):
        env.c.close_work(wid)  # DRAFT may be closed by the requester
    w = env.c.get_work(wid)
    assert w["status"] == "CLOSED" and w["close_reason"] == "CLOSED_BY_REQUESTER"
    with env.vm.expect_revert("WORK_CLOSED"), env.vm.prank(env.alice):
        env.c.close_work(wid)
    with env.vm.expect_revert("WORK_CLOSED"), env.vm.prank(env.bob):
        env.c.accept_work(wid)
    with env.vm.expect_revert("WORK_CLOSED"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, CONTENT, True)


def test_requester_cannot_close_while_evaluation_pending(env):
    wid, sid = env.ready_submission()
    with env.vm.expect_revert("EVALUATION_PENDING"), env.vm.prank(env.alice):
        env.c.close_work(wid)
    assert env.c.get_work(wid)["status"] == "IN_PROGRESS"


def test_closed_work_blocks_evaluation(env):
    wid = env.in_progress()
    with env.vm.prank(env.alice):
        env.c.close_work(wid)  # allowed: no delivery pending
    with env.vm.expect_revert("SUBMISSION_NOT_FOUND"):
        env.evaluate(f"{wid}:1")


def test_no_admin_owner_or_override_surface(env):
    cls = env.mod.ProofMarket
    public = {n for n in dir(cls) if not n.startswith("_") and callable(getattr(cls, n))}
    assert public == {
        "accept_work",
        "activate_work",
        "close_work",
        "compute_work_id",
        "create_work",
        "evaluate_delivery",
        "get_limits",
        "get_submission",
        "get_verification",
        "get_work",
        "list_verification_ids",
        "submit_delivery",
        "update_criteria",
    }


def test_unknown_ids_are_rejected(env):
    with env.vm.expect_revert("WORK_NOT_FOUND"):
        env.c.get_work("nope")
    with env.vm.expect_revert("SUBMISSION_NOT_FOUND"):
        env.c.get_submission("nope")
    with env.vm.expect_revert("VERIFICATION_NOT_FOUND"):
        env.c.get_verification("nope")
    with env.vm.expect_revert("WORK_NOT_FOUND"), env.vm.prank(env.bob):
        env.c.accept_work("nope")


# ------------------------------------------------------------ delivery / attempt interplay
def test_accepted_closes_work_and_blocks_everything(env):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    w = env.c.get_work(wid)
    assert w["status"] == "CLOSED" and w["close_reason"] == "ACCEPTED" and w["last_verdict"] == "ACCEPTED"
    with env.vm.expect_revert("WORK_CLOSED"):
        env.evaluate(sid)
    with env.vm.expect_revert("WORK_CLOSED"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, CONTENT, True)


def test_rejected_first_delivery_allows_exactly_one_corrected_delivery(env):
    wid, sid1 = env.ready_submission()
    fails = [
        {"criterion_id": "C1", "status": "FAIL", "reason": "NOT_SATISFIED", "detected": [], "missing": [], "evidence": []},
        {"criterion_id": "C2", "status": "PASS", "reason": "SATISFIED", "detected": ["E1", "E2"], "missing": [], "evidence": ["S003"]},
    ]
    set_llm(env.vm, fails)
    env.evaluate(sid1)
    w = env.c.get_work(wid)
    assert w["status"] == "IN_PROGRESS" and w["last_verdict"] == "REJECTED" and not w["awaiting_evaluation"]
    sid2 = env.submit(wid, CONTENT + "\nExtra line")
    assert sid2 == f"{wid}:2"
    env.evaluate(sid2, CONTENT + "\nExtra line")
    w = env.c.get_work(wid)
    # after the second delivery is finalized the work closes REGARDLESS of the verdict
    assert w["status"] == "CLOSED" and w["close_reason"] == "DELIVERY_LIMIT_REACHED"
    with env.vm.expect_revert("WORK_CLOSED"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, "third", True)
    # the first submission and its verification are untouched
    assert env.c.get_submission(sid1)["state"] == "FINALIZED"
    assert env.c.get_verification(f"{sid1}#1")["verdict"] == "REJECTED"


def test_delivery_limit_is_separate_from_attempt_counter(env):
    wid, sid1 = env.ready_submission()
    set_llm(env.vm, [
        {"criterion_id": "C1", "status": "INDETERMINATE", "reason": "EVIDENCE_MISSING", "detected": [], "missing": [], "evidence": []},
        {"criterion_id": "C2", "status": "PASS", "reason": "SATISFIED", "detected": ["E1", "E2"], "missing": [], "evidence": ["S003"]},
    ])
    env.evaluate(sid1)
    assert env.c.get_work(wid)["deliveries"] == 1 and env.c.get_submission(sid1)["verification_count"] == 1
    assert env.c.get_work(wid)["last_verdict"] == "INDETERMINATE"
    sid2 = env.submit(wid, CONTENT + "\nfix")
    assert env.c.get_submission(sid2)["verification_count"] == 0  # attempts are per submission
