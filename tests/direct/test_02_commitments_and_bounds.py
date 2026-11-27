"""Exact commitments, resource bounds, hostile inputs, public-data assumptions."""

import json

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


# ------------------------------------------------------------------ commitments
def test_content_commitment_is_plain_keccak_of_exact_utf8_without_normalization(env):
    wid = env.in_progress()
    lf, crlf, spaced = "a\nb", "a\r\nb", "a \nb"
    ids = {}
    # different original bytes MUST give different content commitments even though the
    # derived segmentation is identical (a, b)
    for name, text in (("lf", lf), ("crlf", crlf)):
        pass
    sid = env.submit(wid, crlf)
    s = env.c.get_submission(sid)
    assert s["content_hash"] == keccak_hex(crlf.encode("utf-8"))
    assert s["content_hash"] != keccak_hex(lf.encode("utf-8"))  # no newline normalization
    assert s["content_hash"] != keccak_hex(spaced.encode("utf-8"))
    assert s["content_bytes"] == len(crlf.encode("utf-8"))
    assert s["segment_count"] == 2  # derived view: same two segments for lf/crlf/spaced


def test_manifest_commitment_matches_independent_recomputation(env):
    wid, sid = env.ready_submission()
    s = env.c.get_submission(sid)
    segs = ["Title: Report", "Section A explains the method.", "Section B lists results: 3 items.", "Conclusion present."]
    entries = [[f"S{i + 1:03d}", keccak_hex(t.encode("utf-8"))] for i, t in enumerate(segs)]
    blob = canon({"segmentation": "lines-v1", "content_hash": s["content_hash"], "segments": entries})
    assert s["manifest_hash"] == keccak_hex(b"PROOFMARKET/MANIFEST/v1\x00" + blob.encode("utf-8"))
    assert s["segment_count"] == 4 and s["segmentation"] == "lines-v1"


def test_segmentation_rules(env):
    seg = env.mod._segment
    assert seg("a\r\nb\rc\n\n  d  \n") == ["a", "b", "c", "d"]  # CRLF/CR->LF, strip, drop empty
    long = "x" * 500
    assert seg(long) == ["x" * 240, "x" * 240, "x" * 20]  # chunked by code points
    assert seg("é" * 300) == ["é" * 240, "é" * 60]
    assert seg("\n".join(["l"] * 128)) is not None and len(seg("\n".join(["l"] * 128))) == 128
    assert seg("\n".join(["l"] * 129)) is None


def test_evaluate_rejects_content_that_differs_in_any_byte(env):
    wid, sid = env.ready_submission(content="a\nb")
    set_llm(env.vm, [])  # never reached
    for bad in ("a\r\nb", "a\nb ", "a \nb", "a\nB", "a\nb\n"):
        with env.vm.expect_revert("CONTENT_HASH_MISMATCH"):
            env.evaluate(sid, bad)
    assert env.c.get_submission(sid)["verification_count"] == 0


def test_tampered_manifest_or_criteria_commitment_is_detected(env):
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    sub = env.c.submissions[sid]
    good = sub.manifest_hash
    sub.manifest_hash = "00" * 32
    with env.vm.expect_revert("MANIFEST_HASH_MISMATCH"):
        env.evaluate(sid)
    sub.manifest_hash = good
    sub.criteria_hash = "11" * 32
    with env.vm.expect_revert("CRITERIA_HASH_MISMATCH"):
        env.evaluate(sid)
    sub.criteria_hash = env.c.get_work(wid)["criteria_hash"]
    w = env.c.works[wid]
    ok_hash = w.criteria_hash
    w.criteria_hash = "22" * 32
    with env.vm.expect_revert("CRITERIA_HASH_MISMATCH"):
        env.evaluate(sid)
    w.criteria_hash = ok_hash
    env.evaluate(sid)  # restored => evaluates normally
    assert env.c.get_submission(sid)["state"] == "FINALIZED"


# ------------------------------------------------------------------ content bounds
def test_content_size_boundaries_in_utf8_bytes(env):
    wid = env.in_progress()
    env.submit(wid, "a" * 8192)  # exactly the limit
    env2 = env.in_progress(nonce=2)
    with env.vm.expect_revert("CONTENT_SIZE"), env.vm.prank(env.bob):
        env.c.submit_delivery(env2, "a" * 8193, True)
    env3 = env.in_progress(nonce=3)
    env.submit(env3, "é" * 4096)  # 4096 chars == 8192 bytes: allowed
    env4 = env.in_progress(nonce=4)
    with env.vm.expect_revert("CONTENT_SIZE"), env.vm.prank(env.bob):
        env.c.submit_delivery(env4, "é" * 4097, True)  # 8194 bytes
    with env.vm.expect_revert("CONTENT_SIZE"), env.vm.prank(env.bob):
        env.c.submit_delivery(env4, "", True)


@pytest.mark.parametrize("bad", ["a\x00b", "a\x07b", "a\x1bb", "a\x7fb", "a\u0085b"])
def test_control_characters_rejected(env, bad):
    wid = env.in_progress()
    with env.vm.expect_revert("CONTENT_CONTROL_CHARS"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, bad, True)


def test_tab_and_newlines_allowed_but_whitespace_only_rejected(env):
    wid = env.in_progress()
    with env.vm.expect_revert("CONTENT_EMPTY"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, " \n\t\r\n  ", True)
    env.submit(wid, "ok\twith tab\r\nand crlf")


def test_segment_count_boundary(env):
    w1 = env.in_progress(nonce=1)
    env.submit(w1, "\n".join(f"line {i}" for i in range(128)))  # 128 segments: ok
    w2 = env.in_progress(nonce=2)
    with env.vm.expect_revert("CONTENT_TOO_MANY_SEGMENTS"), env.vm.prank(env.bob):
        env.c.submit_delivery(w2, "\n".join(f"line {i}" for i in range(129)), True)


def test_hostile_300kb_html_rejected_before_any_hashing_or_segmentation(env, monkeypatch):
    """V1 does NOT parse or strip HTML: oversized input is rejected before expensive work."""
    wid = env.in_progress()
    html = "<div>" * 60000 + "x" + "</div>" * 60000  # ~ 660 KB of nested tags
    assert len(html) > 300_000

    def boom(*a, **k):
        raise AssertionError("hashing/segmentation must not run on oversized content")

    monkeypatch.setattr(env.mod, "Keccak256", boom)
    monkeypatch.setattr(env.mod, "_segment", boom)
    with env.vm.expect_revert("CONTENT_SIZE"), env.vm.prank(env.bob):
        env.c.submit_delivery(wid, html, True)
    assert env.c.get_work(wid)["deliveries"] == 0


def test_in_bound_pathological_markup_is_treated_as_opaque_text(env):
    wid = env.in_progress()
    nested = "<a>" * 2700  # 8100 bytes, one line => bounded number of segments
    sid = env.submit(wid, nested)
    s = env.c.get_submission(sid)
    assert s["segment_count"] == -(-len(nested) // 240)  # ceil, bounded by MAX_SEGMENTS
    assert s["segment_count"] <= 128


# ------------------------------------------------------------------ criteria / text bounds
def _items(**over):
    base = [dict(CRITERIA_IN[0]), dict(CRITERIA_IN[0], description="Second one")]
    base[0].update(over)
    return base


def test_criteria_count_boundaries(env):
    one = [dict(CRITERIA_IN[0])]
    six = [dict(CRITERIA_IN[0], description=f"c{i}") for i in range(6)]
    five = six[:5]
    with env.vm.expect_revert("CRITERIA_COUNT"), env.vm.prank(env.alice):
        env.c.create_work(1, "T", "D", json.dumps(one))
    with env.vm.expect_revert("CRITERIA_COUNT"), env.vm.prank(env.alice):
        env.c.create_work(1, "T", "D", json.dumps(six))
    with env.vm.prank(env.alice):
        env.c.create_work(1, "T", "D", json.dumps(five))  # 5 ok
        env.c.create_work(2, "T", "D", json.dumps(six[:2]))  # 2 ok


@pytest.mark.parametrize(
    "field,limit,code",
    [
        ("description", 300, "CRITERION_DESCRIPTION"),
        ("guidance", 400, "CRITERION_GUIDANCE"),
        ("observable", 300, "CRITERION_OBSERVABLE"),
    ],
)
def test_criterion_field_boundaries(env, field, limit, code):
    ok = _items(**{field: "x" * limit})
    bad = _items(**{field: "x" * (limit + 1)})
    with env.vm.prank(env.alice):
        env.c.create_work(1, "T", "D", json.dumps(ok))
    with env.vm.expect_revert(code), env.vm.prank(env.alice):
        env.c.create_work(2, "T", "D", json.dumps(bad))


def test_title_description_boundaries_and_required(env):
    with env.vm.prank(env.alice):
        env.c.create_work(1, "t" * 120, "d" * 1000, crit_json())
    with env.vm.expect_revert("TITLE"), env.vm.prank(env.alice):
        env.c.create_work(2, "t" * 121, "d", crit_json())
    with env.vm.expect_revert("DESCRIPTION"), env.vm.prank(env.alice):
        env.c.create_work(3, "t", "d" * 1001, crit_json())
    with env.vm.expect_revert("TITLE"), env.vm.prank(env.alice):
        env.c.create_work(4, "", "d", crit_json())
    with env.vm.expect_revert("TITLE"), env.vm.prank(env.alice):
        env.c.create_work(5, "line\nbreak", "d", crit_json())  # single-line text only


def test_element_boundaries(env):
    ok = _items(elements=["e1", "e2", "e3"])
    with env.vm.prank(env.alice):
        env.c.create_work(1, "T", "D", json.dumps(ok))
    for i, (bad, code) in enumerate(
        [
            (_items(elements=["a", "b", "c", "d"]), "CRITERION_ELEMENTS"),  # 4 elements
            (_items(elements=["x" * 121]), "CRITERION_ELEMENTS"),
            (_items(elements=["dup", "dup"]), "CRITERION_ELEMENTS"),
            (_items(elements=[""]), "CRITERION_ELEMENTS"),
            (_items(elements="not a list"), "CRITERION_ELEMENTS"),
        ]
    ):
        with env.vm.expect_revert(code), env.vm.prank(env.alice):
            env.c.create_work(10 + i, "T", "D", json.dumps(bad))


def test_hostile_criteria_json(env):
    def rejects(text, code="CRITERIA_JSON_INVALID", nonce=[100]):
        nonce[0] += 1
        with env.vm.expect_revert(code), env.vm.prank(env.alice):
            env.c.create_work(nonce[0], "T", "D", text)

    rejects("not json")
    rejects("{}")
    rejects('{"a": 1}')
    rejects("[" * 1000 + "]" * 1000)  # nesting bomb rejected BEFORE json.loads
    rejects('[{"description":"a","description":"b","guidance":"g","observable":""},'
            '{"description":"c","guidance":"g","observable":""}]')  # duplicate JSON keys
    rejects("x" * 9217, "CRITERIA_TOO_LARGE")
    rejects(json.dumps([{"description": "a", "guidance": "g", "observable": "", "extra": 1}] * 2), "CRITERION_INVALID")
    rejects(json.dumps([{"description": "a", "guidance": "g"}] * 2), "CRITERION_INVALID")
    rejects(json.dumps([{"description": 5, "guidance": "g", "observable": ""}] * 2), "CRITERION_INVALID")
    rejects(json.dumps([{"description": "a\nb", "guidance": "g", "observable": ""}] * 2), "CRITERION_DESCRIPTION")
    rejects(json.dumps([{"description": "", "guidance": "g", "observable": ""}] * 2), "CRITERION_DESCRIPTION")
    rejects(json.dumps(["a", "b"]), "CRITERION_INVALID")


def test_llm_cannot_change_criteria_they_come_from_committed_storage(env):
    wid, sid = env.ready_submission()
    committed = env.c.get_work(wid)["criteria"]
    set_llm(env.vm, all_pass())
    env.evaluate(sid)
    assert env.c.get_work(wid)["criteria"] == committed
    # an LLM finding for an invented criterion id is rejected by the strict validator
    bad = all_pass() + [{"criterion_id": "C3", "status": "PASS", "reason": "SATISFIED", "detected": [], "missing": [], "evidence": ["S001"]}]
    assert env.mod._validate_findings(committed, 4, bad) is None


# ------------------------------------------------------------------ public-data assumptions
def test_content_is_not_persisted_and_no_getter_returns_it(env):
    secret = "UNIQUE-SECRET-MARKER-12345 do not store me"
    wid, sid = env.ready_submission(content=secret + "\nsecond line")
    set_llm(env.vm, all_pass())
    env.evaluate(sid, secret + "\nsecond line")
    blobs = []
    for getter, key in (
        (env.c.get_work, wid),
        (env.c.get_submission, sid),
        (env.c.get_verification, f"{sid}#1"),
    ):
        blobs.append(json.dumps(getter(key)))
    for blob in blobs:
        assert "UNIQUE-SECRET-MARKER" not in blob
    # raw storage records likewise hold only hashes/metadata
    for rec in (env.c.works[wid], env.c.submissions[sid], env.c.verifications[f"{sid}#1"]):
        for name in rec.__dataclass_fields__ if hasattr(rec, "__dataclass_fields__") else []:
            assert "UNIQUE-SECRET-MARKER" not in str(getattr(rec, name))


def test_tampered_stored_criteria_text_with_untouched_hashes_is_detected(env):
    """The commitment is RECOMPUTED from the stored criteria at evaluation time, so a changed
    criteria text is caught even when both stored hashes are left as they were."""
    wid, sid = env.ready_submission()
    set_llm(env.vm, all_pass())
    w = env.c.works[wid]
    original = w.criteria_json
    w.criteria_json = original.replace("The report has a conclusion", "The report has ANYTHING")
    assert w.criteria_json != original
    with env.vm.expect_revert("CRITERIA_HASH_MISMATCH"):
        env.evaluate(sid)
    assert env.c.get_submission(sid)["verification_count"] == 0
    w.criteria_json = original
    env.evaluate(sid)
    assert env.c.get_submission(sid)["state"] == "FINALIZED"
