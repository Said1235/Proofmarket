"""Shared helpers for ProofMarket Direct Mode tests.

ALL nondeterministic behaviour in these tests is MOCKED (LLM responses via direct_vm.mock_llm
or a wrapper around gl.nondet.exec_prompt). They prove contract logic, not real model behaviour.
Independent commitment recomputation uses pycryptodome's keccak, NOT the SDK's Keccak256.
"""

import json
import sys

from Crypto.Hash import keccak


def keccak_hex(data: bytes) -> str:
    k = keccak.new(digest_bits=256)
    k.update(data)
    return k.hexdigest()


def canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# ------------------------------------------------------------------ fixtures data
CONTENT = (
    "Title: Report\n"
    "Section A explains the method.\n"
    "Section B lists results: 3 items.\n"
    "Conclusion present."
)  # 4 segments: S001..S004

CRITERIA_IN = [
    {
        "description": "The report has a conclusion",
        "guidance": "Look for an explicit conclusion section",
        "observable": "A line that starts with Conclusion",
    },
    {
        "description": "The report lists results",
        "guidance": "Results must be listed, not just mentioned",
        "observable": "",
        "elements": ["a list of items", "a count of items"],
    },
]


def crit_json(items=None) -> str:
    return json.dumps(CRITERIA_IN if items is None else items)


def finding(cid, status="PASS", reason=None, detected=(), missing=(), evidence=("S001",), **extra):
    if reason is None:
        reason = {"PASS": "SATISFIED", "FAIL": "NOT_SATISFIED", "INDETERMINATE": "EVIDENCE_MISSING"}[status]
    f = {
        "criterion_id": cid,
        "status": status,
        "reason": reason,
        "detected": list(detected),
        "missing": list(missing),
        "evidence": list(evidence),
    }
    f.update(extra)
    return f


def all_pass():
    return [
        finding("C1", evidence=["S004"]),
        finding("C2", detected=["E1", "E2"], evidence=["S003"]),
    ]


def resp(findings) -> str:
    return json.dumps({"findings": findings})


def cite_all_true(findings) -> str:
    checks = []
    for f in findings:
        for sid in sorted(f["evidence"]):
            checks.append({"criterion_id": f["criterion_id"], "segment_id": sid, "supports": True})
    return json.dumps({"checks": checks})


def set_llm(vm, findings, cite=None):
    """Replace mocks: one evaluation response + a citation-check response."""
    vm.clear_mocks()
    vm.mock_llm(r"PROOFMARKET-EVALUATION", resp(findings) if not isinstance(findings, str) else findings)
    vm.mock_llm(
        r"PROOFMARKET-CITATION-CHECK",
        cite if cite is not None else cite_all_true(findings if not isinstance(findings, str) else []),
    )


def contract_module(contract):
    return sys.modules[type(contract).__module__]


class Env:
    """A deployed ProofMarket with alice=requester, bob=executor, charlie=third party."""

    def __init__(self, vm, contract, alice, bob, charlie, to_hex):
        self.vm = vm
        self.c = contract
        self.alice, self.bob, self.charlie = alice, bob, charlie
        self.to_hex = to_hex
        self.mod = contract_module(contract)

    def wid(self, who, nonce):
        return self.c.compute_work_id(self.to_hex(who), nonce)

    def create(self, nonce=1, items=None, who=None):
        who = who or self.alice
        with self.vm.prank(who):
            self.c.create_work(nonce, "Report work", "Write a short report", crit_json(items))
        return self.wid(who, nonce)

    def activate(self, wid, who=None, ack=True):
        with self.vm.prank(who or self.alice):
            self.c.activate_work(wid, ack)

    def accept(self, wid, who=None):
        with self.vm.prank(who or self.bob):
            self.c.accept_work(wid)

    def open_work(self, nonce=1, items=None):
        wid = self.create(nonce, items)
        self.activate(wid)
        return wid

    def in_progress(self, nonce=1, items=None):
        wid = self.open_work(nonce, items)
        self.accept(wid)
        return wid

    def submit(self, wid, content=CONTENT, who=None, ack=True):
        with self.vm.prank(who or self.bob):
            self.c.submit_delivery(wid, content, ack)
        n = self.c.get_work(wid)["deliveries"]
        return f"{wid}:{n}"

    def evaluate(self, sid, content=CONTENT, who=None):
        with self.vm.prank(who or self.charlie):
            self.c.evaluate_delivery(sid, content)

    def ready_submission(self, nonce=1, content=CONTENT):
        wid = self.in_progress(nonce)
        return wid, self.submit(wid, content)


class LLMProbe:
    """Wraps gl.nondet.exec_prompt: records every prompt and can inject NondetException failures.
    Everything else still goes through direct_vm.mock_llm. MOCKED, not a real model."""

    def __init__(self, monkeypatch, nd):
        self.nd = nd
        self.prompts = []
        self.kwargs = []
        self.fail_next = 0
        self._orig = nd.exec_prompt

        def wrapper(prompt, **kw):
            self.prompts.append(prompt)
            self.kwargs.append(dict(kw))
            if self.fail_next > 0:
                self.fail_next -= 1
                raise nd.NondetException(causes=["provider 503 secret-diagnostic-token-XYZ"], ctx={})
            return self._orig(prompt, **kw)

        monkeypatch.setattr(nd, "exec_prompt", wrapper)

    @property
    def eval_prompts(self):
        return [p for p in self.prompts if p.startswith("PROOFMARKET-EVALUATION")]

    @property
    def cite_prompts(self):
        return [p for p in self.prompts if p.startswith("PROOFMARKET-CITATION-CHECK")]

    def reset(self):
        self.prompts.clear()
