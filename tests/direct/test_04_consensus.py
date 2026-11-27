"""Leader/validator behaviour. The leader result is explicitly handed to the validator
(direct_vm.run_validator) and the validator independently re-evaluates the immutable snapshot.

All LLM behaviour here is MOCKED. These tests prove the validator LOGIC (what it accepts and
what it refuses), not how real models behave.
"""

import copy

import pytest

from tests.direct.helpers import all_pass, cite_all_true, finding, resp, set_llm


@pytest.fixture
def evaluated(env, probe):
    """A submission evaluated by the leader with all-PASS mocks; returns (wid, sid, leader_result)."""
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    leader_result = {"kind": "EVALUATION", "schema": 1, "findings": env.mod._validate_findings(
        env.c.get_work(wid)["criteria"], 4, all_pass())}
    probe.reset()
    return wid, sid, leader_result


def validate(env, leader_result=None, **kw):
    if leader_result is None:
        return env.vm.run_validator(**kw)
    return env.vm.run_validator(leader_result=leader_result, **kw)


# ----------------------------------------------------------------- agreement
def test_validator_accepts_identical_independent_result(env, evaluated):
    wid, sid, lr = evaluated
    set_llm(env.vm, all_pass())
    assert validate(env, lr) is True


def test_validator_accepts_stored_leader_result_without_override(env):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    assert env.vm.run_validator() is True  # leader result captured from the real run


def test_different_free_text_same_structured_findings_agree(env, evaluated):
    wid, sid, lr = evaluated
    mine = all_pass()
    mine[0]["explanation"] = "Totally different wording than the leader used."
    mine[1]["explanation"] = "Another explanation altogether."
    set_llm(env.vm, mine, cite=cite_all_true(all_pass()))
    assert validate(env, lr) is True


def test_different_but_valid_evidence_selection_agrees_if_cited_ones_are_supported(env, evaluated):
    wid, sid, lr = evaluated
    mine = all_pass()
    mine[0]["evidence"] = ["S001", "S002"]  # validator would have picked other segments
    mine[1]["evidence"] = ["S002"]
    set_llm(env.vm, mine, cite=cite_all_true(all_pass()))  # but confirms the LEADER's citations
    assert validate(env, lr) is True


# ----------------------------------------------------------------- disagreement: material fields
def _disagree_with(env, lr, mine):
    set_llm(env.vm, mine, cite=cite_all_true(lr["findings"]))
    return validate(env, lr)


def test_different_controlled_reason_code_same_overall_verdict_disagrees(env, evaluated):
    wid, sid, _ = evaluated
    crit = env.c.get_work(wid)["criteria"]
    leader = [finding("C1", "FAIL", "NOT_SATISFIED", evidence=[]), finding("C2", detected=["E1", "E2"], evidence=["S003"])]
    lr = {"kind": "EVALUATION", "schema": 1, "findings": env.mod._validate_findings(crit, 4, leader)}
    # both say REJECTED overall, but the criterion reason differs => NOT equivalent
    other = [finding("C1", "FAIL", "CONTRADICTED", evidence=["S004"]), finding("C2", detected=["E1", "E2"], evidence=["S003"])]
    assert _disagree_with(env, lr, other) is False
    # sanity: the same reason agrees
    assert _disagree_with(env, lr, copy.deepcopy(leader)) is True


def test_different_criterion_status_disagrees(env, evaluated):
    wid, sid, lr = evaluated
    mine = all_pass()
    mine[0] = finding("C1", "INDETERMINATE", "EVIDENCE_AMBIGUOUS", evidence=[])
    assert _disagree_with(env, lr, mine) is False


def test_different_overall_verdict_disagrees(env, evaluated):
    wid, sid, lr = evaluated
    mine = [finding("C1", "FAIL", evidence=[]), finding("C2", "FAIL", detected=["E1"], missing=["E2"], evidence=[])]
    assert _disagree_with(env, lr, mine) is False


def test_different_missing_or_detected_elements_disagree(env, evaluated):
    wid, sid, _ = evaluated
    crit = env.c.get_work(wid)["criteria"]
    leader = [finding("C1", evidence=["S004"]), finding("C2", "FAIL", detected=["E1"], missing=["E2"], evidence=[])]
    lr = {"kind": "EVALUATION", "schema": 1, "findings": env.mod._validate_findings(crit, 4, leader)}
    other = [finding("C1", evidence=["S004"]), finding("C2", "FAIL", detected=["E2"], missing=["E1"], evidence=[])]
    assert _disagree_with(env, lr, other) is False
    assert _disagree_with(env, lr, copy.deepcopy(leader)) is True


# ----------------------------------------------------------------- disagreement: evidence
def test_unsupported_irrelevant_citation_disagrees(env, evaluated):
    wid, sid, lr = evaluated
    bad = '{"checks":[{"criterion_id":"C1","segment_id":"S004","supports":false},' \
          '{"criterion_id":"C2","segment_id":"S003","supports":true}]}'
    set_llm(env.vm, all_pass(), cite=bad)
    assert validate(env, lr) is False


@pytest.mark.parametrize(
    "cite",
    [
        '{"checks":[]}',  # fewer checks than claims
        '{"checks":[{"criterion_id":"C1","segment_id":"S004","supports":true}]}',  # missing one
        '{"checks":[{"criterion_id":"C2","segment_id":"S003","supports":true},'
        '{"criterion_id":"C1","segment_id":"S004","supports":true}]}',  # wrong order
        '{"checks":[{"criterion_id":"C1","segment_id":"S001","supports":true},'
        '{"criterion_id":"C2","segment_id":"S003","supports":true}]}',  # wrong segment id
        '{"checks":[{"criterion_id":"C1","segment_id":"S004","supports":"true"},'
        '{"criterion_id":"C2","segment_id":"S003","supports":true}]}',  # non-bool
        '{"checks":[{"criterion_id":"C1","segment_id":"S004","supports":1},'
        '{"criterion_id":"C2","segment_id":"S003","supports":true}]}',  # truthy int is not True
        '{"checks":[{"criterion_id":"C1","segment_id":"S004","supports":true,"x":1},'
        '{"criterion_id":"C2","segment_id":"S003","supports":true}]}',  # extra key
        '{"other":[]}',
        "not json at all",
    ],
)
def test_malformed_citation_check_cannot_be_treated_as_agreement(env, evaluated, cite):
    wid, sid, lr = evaluated
    set_llm(env.vm, all_pass(), cite=cite)
    assert validate(env, lr) is False


def test_validator_inspects_every_cited_segment_of_every_finding(env, evaluated, probe):
    wid, sid, _ = evaluated
    crit = env.c.get_work(wid)["criteria"]
    many = [finding("C1", evidence=["S001", "S002", "S004"]), finding("C2", detected=["E1", "E2"], evidence=["S003"])]
    lr = {"kind": "EVALUATION", "schema": 1, "findings": env.mod._validate_findings(crit, 4, many)}
    set_llm(env.vm, many)
    assert validate(env, lr) is True
    prompt = probe.cite_prompts[-1]
    for sid_ in ("S001", "S002", "S003", "S004"):
        assert f'"segment_id":"{sid_}"' in prompt  # every cited reference is a claim to verify
    assert prompt.count('"criterion_id":"C1","detected"') + prompt.count('"criterion_id":"C1"') >= 3
    # third citation unsupported => disagreement, even though the first two are fine
    cite = ('{"checks":[{"criterion_id":"C1","segment_id":"S001","supports":true},'
            '{"criterion_id":"C1","segment_id":"S002","supports":true},'
            '{"criterion_id":"C1","segment_id":"S004","supports":false},'
            '{"criterion_id":"C2","segment_id":"S003","supports":true}]}')
    set_llm(env.vm, many, cite=cite)
    assert validate(env, lr) is False


def test_validator_cannot_confirm_when_its_own_llm_calls_fail(env, evaluated, probe):
    wid, sid, lr = evaluated
    set_llm(env.vm, all_pass())
    probe.fail_next = 1  # its independent evaluation fails => cannot confirm => disagree
    assert validate(env, lr) is False
    probe.fail_next = 0
    # evaluation fine, citation-check call fails => cannot confirm evidence => disagree
    calls = {"n": 0}
    orig = probe.nd.exec_prompt

    def flaky(prompt, **kw):
        if prompt.startswith("PROOFMARKET-CITATION-CHECK"):
            raise probe.nd.NondetException(causes=["down"], ctx={})
        return orig(prompt, **kw)

    import pytest as _p
    mp = _p.MonkeyPatch()
    try:
        mp.setattr(probe.nd, "exec_prompt", flaky)
        assert validate(env, lr) is False
    finally:
        mp.undo()


def test_validator_whose_own_output_is_malformed_disagrees(env, evaluated):
    wid, sid, lr = evaluated
    set_llm(env.vm, "this is not json")
    assert validate(env, lr) is False
    set_llm(env.vm, resp(all_pass()[:1]))  # missing a criterion
    assert validate(env, lr) is False


# ----------------------------------------------------------------- hostile leader results
@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r["findings"][0].update(evidence=["S099"]),  # fabricated / out-of-range evidence
        lambda r: r["findings"][0].update(evidence=["S004", "S004"]),
        lambda r: r["findings"][0].update(criterion_id="C7"),  # unknown criterion
        lambda r: r["findings"].pop(),  # missing required criterion
        lambda r: r["findings"].append(copy.deepcopy(r["findings"][0])),  # duplicate finding
        lambda r: r["findings"][0].update(status="pass"),
        lambda r: r["findings"][0].update(reason="SOMETHING_ELSE"),
        lambda r: r["findings"][0].update(explanation="smuggled free text"),  # unnormalized leader output
        lambda r: r["findings"].reverse(),  # not in committed order => not normalized
        lambda r: r["findings"][1].update(detected=["E2", "E1"]),  # not sorted => not normalized
        lambda r: r.update(schema=2),
        lambda r: r.update(schema=True),  # True == 1 in Python; must still be rejected
        lambda r: r.update(schema="1"),
        lambda r: r.update(kind="SOMETHING"),
        lambda r: r.update(verdict="ACCEPTED"),  # an authoritative verdict supplied by the leader
        lambda r: r.pop("kind"),
    ],
)
def test_validator_refuses_malformed_or_non_normalized_leader_result(env, evaluated, probe, mutate):
    wid, sid, lr = evaluated
    bad = copy.deepcopy(lr)
    mutate(bad)
    set_llm(env.vm, all_pass())
    assert validate(env, bad) is False


def test_validator_rejects_bad_leader_result_before_spending_llm_calls(env, evaluated, probe):
    wid, sid, lr = evaluated
    bad = copy.deepcopy(lr)
    bad["findings"][0]["evidence"] = ["S099"]
    set_llm(env.vm, all_pass())
    probe.reset()
    assert validate(env, bad) is False
    assert probe.prompts == []  # structural validation is deterministic and precedes LLM use


def test_leader_user_error_is_never_agreed_with(env, evaluated):
    """A leader that raised (non-Return result) must never be confirmed."""
    wid, sid, lr = evaluated
    set_llm(env.vm, all_pass())
    assert env.vm.run_validator(leader_error=Exception("boom")) is False
