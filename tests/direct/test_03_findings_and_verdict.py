"""Strict findings validation, deterministic normalization, contract-derived verdict."""

import copy
import json

import pytest

from tests.direct.helpers import CRITERIA_IN, all_pass, canon, finding, set_llm

SEGS = 4  # number of segments of the default CONTENT


@pytest.fixture
def criteria(env):
    wid = env.create()
    return env.c.get_work(wid)["criteria"]


def valid(env, criteria, raw, segs=SEGS):
    return env.mod._validate_findings(criteria, segs, raw)


# --------------------------------------------------------------- structural rejections
def test_valid_findings_are_accepted(env, criteria):
    assert valid(env, criteria, all_pass()) is not None


def test_missing_required_criterion_rejected(env, criteria):
    assert valid(env, criteria, all_pass()[:1]) is None
    assert valid(env, criteria, []) is None  # empty collection is invalid


def test_duplicate_criterion_finding_rejected(env, criteria):
    dup = [all_pass()[0], all_pass()[0]]
    assert valid(env, criteria, dup) is None
    assert valid(env, criteria, all_pass() + [all_pass()[0]]) is None


def test_unknown_criterion_id_rejected(env, criteria):
    bad = all_pass()
    bad[1]["criterion_id"] = "C9"
    assert valid(env, criteria, bad) is None


@pytest.mark.parametrize("sid", ["S005", "S000", "S99", "S0001", "s001", "1", "", "S00a", "S-01", "S１２３"])
def test_unknown_or_malformed_evidence_ids_rejected(env, criteria, sid):
    bad = all_pass()
    bad[0]["evidence"] = [sid]
    assert valid(env, criteria, bad) is None


def test_evidence_from_another_submission_is_out_of_this_submissions_manifest(env, criteria):
    """Segment ids are LOCAL to a submission's manifest: S005 exists in a 6-segment submission
    but must be rejected for a 4-segment one."""
    bad = all_pass()
    bad[0]["evidence"] = ["S005"]
    assert valid(env, criteria, bad, segs=4) is None
    assert valid(env, criteria, bad, segs=6) is not None


def test_evidence_limits_and_duplicates(env, criteria):
    ok = all_pass()
    ok[0]["evidence"] = ["S001", "S002", "S003"]
    assert valid(env, criteria, ok) is not None
    too_many = all_pass()
    too_many[0]["evidence"] = ["S001", "S002", "S003", "S004"]
    assert valid(env, criteria, too_many) is None
    dup = all_pass()
    dup[0]["evidence"] = ["S001", "S001"]
    assert valid(env, criteria, dup) is None


@pytest.mark.parametrize("status", ["pass", "Pass", "OK", "PASSED", "NOT_APPLICABLE", "MET", "", None, 1, True])
def test_no_synonyms_no_case_folding_no_extra_statuses(env, criteria, status):
    bad = all_pass()
    bad[0]["status"] = status
    assert valid(env, criteria, bad) is None


def test_reason_must_belong_to_status(env, criteria):
    for status, reason in [
        ("PASS", "NOT_SATISFIED"),
        ("PASS", "CONTRADICTED"),
        ("FAIL", "SATISFIED"),
        ("FAIL", "EVIDENCE_MISSING"),
        ("INDETERMINATE", "SATISFIED"),
        ("INDETERMINATE", "CONTRADICTED"),
        ("FAIL", "not_satisfied"),
        ("FAIL", "NO REASON"),
    ]:
        bad = all_pass()
        bad[0]["status"], bad[0]["reason"] = status, reason
        assert valid(env, criteria, bad) is None, (status, reason)


def test_status_dependent_constraints(env, criteria):
    # PASS needs at least one evidence id
    bad = all_pass()
    bad[0]["evidence"] = []
    assert valid(env, criteria, bad) is None
    # CONTRADICTED needs evidence
    bad = all_pass()
    bad[0].update(status="FAIL", reason="CONTRADICTED", evidence=[])
    assert valid(env, criteria, bad) is None
    # FAIL/NOT_SATISFIED may legitimately have no evidence (absence of content)
    ok = all_pass()
    ok[0].update(status="FAIL", reason="NOT_SATISFIED", evidence=[])
    assert valid(env, criteria, ok) is not None
    # PASS with a missing element is contradictory
    bad = all_pass()
    bad[1].update(detected=["E1"], missing=["E2"])
    assert valid(env, criteria, bad) is None


def test_element_partition_is_enforced(env, criteria):
    # C2 has E1,E2: every element must be exactly one of detected/missing
    for det, mis in [(["E1"], []), ([], []), (["E1", "E2"], ["E2"]), (["E3"], ["E1", "E2"]), (["E1", "E1"], ["E2"])]:
        bad = all_pass()
        bad[1].update(status="FAIL", reason="NOT_SATISFIED", detected=det, missing=mis)
        assert valid(env, criteria, bad) is None, (det, mis)
    ok = all_pass()
    ok[1].update(status="FAIL", reason="NOT_SATISFIED", detected=["E1"], missing=["E2"])
    assert valid(env, criteria, ok) is not None
    # C1 has no elements: lists must be empty
    bad = all_pass()
    bad[0]["detected"] = ["E1"]
    assert valid(env, criteria, bad) is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda f: f[0].pop("evidence"),
        lambda f: f[0].update(extra="x"),
        lambda f: f[0].update(detected="E1"),
        lambda f: f[0].update(evidence=None),
        lambda f: f[0].update(evidence=[1]),
        lambda f: f[0].update(criterion_id=1),
        lambda f: f.__setitem__(0, "not a dict"),
        lambda f: f[0].update(explanation=5),  # explanation must be a string if present
    ],
)
def test_malformed_findings_rejected(env, criteria, mutate):
    bad = all_pass()
    mutate(bad)
    assert valid(env, criteria, bad) is None
    assert valid(env, criteria, "not a list") is None
    assert valid(env, criteria, {"findings": all_pass()}) is None


# --------------------------------------------------------------- normalization
def test_reordered_criteria_and_evidence_normalize_identically(env, criteria):
    a = all_pass()
    a[0]["evidence"] = ["S004", "S001", "S002"]
    a[1].update(detected=["E2", "E1"], evidence=["S003", "S002"])
    b = copy.deepcopy(all_pass())
    b[0]["evidence"] = ["S001", "S002", "S004"]
    b[1].update(detected=["E1", "E2"], evidence=["S002", "S003"])
    b = list(reversed(b))  # criteria listed in the opposite order
    na, nb = valid(env, criteria, a), valid(env, criteria, b)
    assert na is not None and na == nb
    assert [f["criterion_id"] for f in na] == ["C1", "C2"]  # committed position order
    assert canon(na) == canon(nb)  # byte-identical stored form


def test_free_text_explanations_are_tolerated_but_discarded(env, criteria):
    a = all_pass()
    b = all_pass()
    a[0]["explanation"] = "It clearly ends with a conclusion, wonderful."
    b[0]["explanation"] = "Conclusion exists."
    na, nb = valid(env, criteria, a), valid(env, criteria, b)
    assert na == nb and all("explanation" not in f for f in na)


# --------------------------------------------------------------- verdict derivation
@pytest.mark.parametrize(
    "statuses,verdict",
    [
        (["PASS", "PASS"], "ACCEPTED"),
        (["PASS", "FAIL"], "REJECTED"),
        (["FAIL", "PASS"], "REJECTED"),
        (["FAIL", "FAIL"], "REJECTED"),
        (["PASS", "INDETERMINATE"], "INDETERMINATE"),
        (["INDETERMINATE", "PASS"], "INDETERMINATE"),
        (["INDETERMINATE", "INDETERMINATE"], "INDETERMINATE"),
        (["FAIL", "INDETERMINATE"], "REJECTED"),  # FAIL has precedence over INDETERMINATE
        (["INDETERMINATE", "FAIL"], "REJECTED"),
    ],
)
def test_overall_verdict_precedence(env, statuses, verdict):
    findings = [{"status": s} for s in statuses]
    assert env.mod._derive_verdict(findings) == verdict


def test_verdict_of_empty_findings_is_invalid(env):
    with env.vm.expect_revert("EMPTY_FINDINGS"):
        env.mod._derive_verdict([])


def test_llm_supplied_overall_verdict_is_ignored(env):
    """The LLM response schema has no verdict key; a smuggled one invalidates the response."""
    wid, sid = env.ready_submission()
    forced = json.dumps({"findings": [finding("C1", "FAIL", evidence=[]), finding("C2", "FAIL", detected=["E1"], missing=["E2"], evidence=[])],
                         "verdict": "ACCEPTED"})
    env.vm.clear_mocks()
    env.vm.mock_llm(r"PROOFMARKET-EVALUATION", forced)
    env.evaluate(sid)
    rec = env.c.get_verification(f"{sid}#1")
    assert rec["state"] == "RETRYABLE_FAILURE" and rec["failure_code"] == "LLM_MALFORMED_OUTPUT"
    assert rec["verdict"] == ""  # never a business verdict
    # and the same statuses without the smuggled key give the contract-derived verdict
    f = [finding("C1", "FAIL", evidence=[]), finding("C2", "FAIL", detected=["E1"], missing=["E2"], evidence=[])]
    set_llm(env.vm, f)
    env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#2")["verdict"] == "REJECTED"
