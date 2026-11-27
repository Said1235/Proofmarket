"""The contract asks the model for TEXT and parses it itself (bounded, deterministic).

Why: in the GenVM v0.4 SDK, `exec_prompt(response_format="json")` turns non-JSON model output into a
NondetException, indistinguishable from a provider outage. Parsing in the contract keeps the
LLM_UNAVAILABLE vs LLM_MALFORMED_OUTPUT classification under this contract's control.
MOCKED model answers.
"""

import pytest

from tests.direct.helpers import all_pass, cite_all_true, resp, set_llm


def evaluate_with(env, text):
    wid, sid = env.ready_submission()
    env.vm.clear_mocks()
    env.vm.mock_llm(r"PROOFMARKET-EVALUATION", text)
    env.evaluate(sid)
    return env.c.get_verification(f"{sid}#1")


def test_exec_prompt_is_called_in_text_mode(env, probe):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    env.vm.run_validator()
    assert probe.kwargs and all(kw == {} for kw in probe.kwargs)  # no response_format anywhere


@pytest.mark.parametrize(
    "wrap",
    [
        lambda t: "```json\n" + t + "\n```",
        lambda t: "```\n" + t + "\n```",
        lambda t: "  \n" + t + "\n\n  ",
    ],
)
def test_code_fences_and_whitespace_are_tolerated(env, wrap):
    rec = evaluate_with(env, wrap(resp(all_pass())))
    assert rec["state"] == "FINALIZED" and rec["verdict"] == "ACCEPTED"


@pytest.mark.parametrize(
    "bad",
    [
        "Sure! Here is the JSON: " + "{}",  # prose around JSON is NOT extracted
        '{"findings": [], "findings": []}',  # duplicate keys
        "[" * 1000 + "]" * 1000,  # nesting bomb: rejected before json.loads (no RecursionError)
        "x" * 4097,  # oversize
        "{" + '"a":' * 10 + "1}",  # not valid JSON
        "",
        "   ",
        "null",
        "42",
    ],
)
def test_unparseable_or_hostile_text_is_a_malformed_failure_not_a_crash(env, bad):
    rec = evaluate_with(env, bad)
    assert rec["state"] == "RETRYABLE_FAILURE" and rec["failure_code"] == "LLM_MALFORMED_OUTPUT"
    assert rec["verdict"] == "" and rec["findings"] == []


def test_duplicate_keys_inside_a_finding_are_rejected(env):
    good = resp(all_pass())
    dup = good.replace('"status": "PASS"', '"status": "PASS", "status": "FAIL"', 1)
    assert dup != good
    rec = evaluate_with(env, dup)
    assert rec["failure_code"] == "LLM_MALFORMED_OUTPUT"


def test_non_json_text_is_malformed_while_a_provider_error_is_unavailable(env, probe):
    """The two failure categories stay distinct (a validator must observe the SAME one)."""
    wid, sid = env.ready_submission()
    env.vm.clear_mocks()
    env.vm.mock_llm(r"PROOFMARKET-EVALUATION", "I cannot comply")
    env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#1")["failure_code"] == "LLM_MALFORMED_OUTPUT"
    probe.fail_next = 1
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#2")["failure_code"] == "LLM_UNAVAILABLE"


def test_validator_accepts_a_fenced_citation_check(env):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    set_llm(env.vm, all_pass(), cite="```json\n" + cite_all_true(all_pass()) + "\n```")
    assert env.vm.run_validator() is True


def test_citation_check_with_duplicate_or_hostile_text_cannot_agree(env):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    for bad in ('{"checks": [], "checks": []}', "[" * 1000 + "]" * 1000, "yes, all of them", "x" * 5000):
        set_llm(env.vm, all_pass(), cite=bad)
        assert env.vm.run_validator() is False


def test_duplicate_top_level_key_cannot_smuggle_a_valid_last_value(env):
    """'Last key wins' would turn this into a VALID response; duplicates must be rejected outright."""
    valid_list = resp(all_pass())[len('{"findings": '):-1]
    smuggled = '{"findings": "garbage", "findings": ' + valid_list + "}"
    rec = evaluate_with(env, smuggled)
    assert rec["state"] == "RETRYABLE_FAILURE" and rec["failure_code"] == "LLM_MALFORMED_OUTPUT"
    # sanity: the very same findings without the duplicate key are accepted
    wid, sid = env.ready_submission(nonce=2)
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    assert env.c.get_verification(f"{sid}#1")["state"] == "FINALIZED"


def test_duplicate_key_in_citation_check_cannot_smuggle_a_valid_last_value(env):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    import json as _j
    good_list = _j.dumps(_j.loads(cite_all_true(all_pass()))["checks"])
    smuggled = '{"checks": "garbage", "checks": ' + good_list + "}"
    set_llm(env.vm, all_pass(), cite=smuggled)
    assert env.vm.run_validator() is False
