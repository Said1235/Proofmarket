"""Run ProofMarket's real flow on the REAL GenVM v0.4 executor (sync mode, no LLM modules)."""
import os, asyncio, json, pickle, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gvm_harness as h
from origin import calldata as gc, host_fns
from origin.calldata import Address

A = Address("0x" + "11" * 20)   # requester
B = Address("0x" + "22" * 20)   # executor
C = Address("0x" + "33" * 20)   # third party
A_HEX, B_HEX = "0x" + "11" * 20, "0x" + "22" * 20

CRIT = json.dumps([
    {"description": "The report has a conclusion", "guidance": "Look for a Conclusion line", "observable": ""},
    {"description": "The report lists results", "guidance": "Results must be listed", "observable": "", "elements": ["a list", "a count"]},
], ensure_ascii=False)
CONTENT = "Title: Report\nSection A explains the method.\nSection B lists results: 3 items.\nConclusion present."

async def main():
    code = Path(sys.argv[1]).read_bytes()
    work = Path(tempfile.mkdtemp(prefix="gvmf_")); sp = work / "storage.pickle"
    sp.write_bytes(pickle.dumps(h.MockStorage()))
    log = []
    async def step(label, method, args, sender, *, code_=None, write=True, expect_ok=True, is_sync=True):
        cd = gc.encode({"": method, "args": list(args)}) if method else gc.encode({})
        res = await h._execute(sp, code=code_, calldata=cd, sender=sender, apply_changes=write, is_sync=is_sync)
        kind = res.result_kind.name
        data = res.result_data
        shown = data if isinstance(data, (int, float, bool)) or data is None else str(data)
        status = "OK " if (kind == "RETURN") == expect_ok else "BAD"
        print(f"[{status}] {label:<46} -> {kind}: {str(shown)[:230]}")
        if res.stderr: print("       stderr:", res.stderr[-300:])
        log.append((label, kind, data)); return res
    await step("deploy (zero args)", None, [], A, code_=code)
    await step("create_work", "create_work", [1, "Real engine", "Flow", CRIT], A)
    wid = (await step("compute_work_id (view)", "compute_work_id", [A_HEX, 1], C, write=False)).result_data
    wid = wid if isinstance(wid, str) else str(wid)
    await step("activate_work without ack  (must fail)", "activate_work", [wid, False], A, expect_ok=False)
    await step("activate_work by non-requester (must fail)", "activate_work", [wid, True], B, expect_ok=False)
    await step("activate_work", "activate_work", [wid, True], A)
    await step("accept_work", "accept_work", [wid], B)
    await step("submit by non-executor (must fail)", "submit_delivery", [wid, CONTENT, True], C, expect_ok=False)
    await step("submit_delivery", "submit_delivery", [wid, CONTENT, True], B)
    sid = f"{wid}:1"
    await step("get_submission (view)", "get_submission", [sid], C, write=False)
    await step("evaluate with WRONG content (must fail)", "evaluate_delivery", [sid, CONTENT + " "], C, expect_ok=False)
    await step("evaluate_delivery (leader mode, no LLM module)", "evaluate_delivery", [sid, CONTENT], C, is_sync=False)
    await step("get_verification #1 (view)", "get_verification", [f"{sid}#1"], C, write=False)
    await step("get_work (view)", "get_work", [wid], C, write=False)
    await step("get_limits (view)", "get_limits", [], C, write=False)

asyncio.run(main())
