"""Shared helpers for direct mode tests."""


def to_hex(addr_bytes):
    """Convert address bytes to checksummed hex matching contract output.

    The contract's get_bets()/get_points() return keys via Address.as_hex,
    which produces EIP-55 checksummed hex. Call after direct_deploy so the
    SDK is on sys.path.
    """
    if hasattr(addr_bytes, "as_hex"):
        return addr_bytes.as_hex
    from genlayer.types import Address

    return Address(addr_bytes).as_hex


import pytest

from tests.direct.helpers import Env


@pytest.fixture
def env(direct_vm, direct_deploy, direct_alice, direct_bob, direct_charlie):
    """Deployed ProofMarket + role addresses. Uses ZERO-argument deployment."""
    contract = direct_deploy("contracts/proofmarket.py")
    direct_vm.check_pickling = True  # leader_fn / validator_fn must be cloudpickle-able
    return Env(direct_vm, contract, direct_alice, direct_bob, direct_charlie, to_hex)


@pytest.fixture
def probe(env, monkeypatch):
    import genlayer.nondet as nd  # importable once the SDK is on sys.path (after direct_deploy)

    from tests.direct.helpers import LLMProbe

    return LLMProbe(monkeypatch, nd)


@pytest.fixture(autouse=True)
def faithful_llm_mock(monkeypatch):
    """Restore the real node protocol for mocked LLM answers (TEST-TOOL WORKAROUND).

    genlayer-test 0.30.0 auto-parses JSON-looking mock strings into dicts, but the GenVM v0.4 SDK
    (`_decode_nondet_text` / `_decode_nondet_json`) requires the node's answer to be TEXT: with
    the stock mock every JSON-valued answer fails with 'text result is not a string' /
    'JSON result is not text'. Here the mocked string is delivered unparsed, exactly like the node.
    Unmatched prompts still go through the tool's original handler (strict mode, live handler...).
    """
    import gltest.direct.wasi_mock as wm

    original = wm._handle_llm_request

    def faithful(vm, data):
        response = vm._match_llm_mock(data.get("prompt", ""))
        if response is not None:
            return {"ok": response}
        return original(vm, data)

    monkeypatch.setattr(wm, "_handle_llm_request", faithful)
