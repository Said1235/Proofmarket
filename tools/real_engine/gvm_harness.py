"""Run a method of a contract on the REAL GenVM v0.4 executor via the real genvm-manager.

Usage: python gvm_harness.py <contract.py> [--method '#get-schema'] [--init]
Uses the host protocol implementation from genlayerlabs/genvm-manager tests (origin/, gvm_extra/).
"""
import asyncio
import json
import os
import pickle
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.environ.get("GVM_TESTS_RUNNER", "/home/claude/work/genvm-manager-src/tests/runner"))

from gvm_extra.mock_host import MockHost, MockStorage  # noqa: E402
from origin import base_host, calldata as gvm_calldata, host_fns  # noqa: E402
from origin.calldata import Address  # noqa: E402
from origin.logger import Logger  # noqa: E402

MANAGER = os.environ.get("GVM_MANAGER", "http://127.0.0.1:3999")

FAKE_MESSAGE = {
    "contract_address": Address("0x" + "00" * 20),
    "sender_address": Address("0x" + "01" * 20),
    "origin_address": Address("0x" + "01" * 20),
    "signer_address": Address("0x" + "01" * 20),
    "chain_id": 0,
    "value": 0,
}


class _Log(Logger):
    def log(self, level, msg, **kw):
        if os.environ.get("GVM_VERBOSE") or level in ("error", "warning"):
            print(f"  [{level}] {msg} {json.dumps({k: str(v)[:400] for k, v in kw.items()})}", file=sys.stderr)


class _Ctx:
    def __init__(self):
        self.logger = _Log()
        self.stats = {}

    def on_genvm_success(self): ...
    def on_genvm_failure(self): ...
    def add_stat(self, key, value, /):
        self.stats[key] = value

    def get_manager_connect_timeout(self):
        return 10.0


CONTRACT_ADDR = Address("0x" + "ab" * 20)
SENDER = Address("0x" + "01" * 20)


def _message(address: Address, sender: Address = SENDER, is_init: bool = False) -> dict:
    extra = {"is_init": is_init} if os.environ.get("GVM_IS_INIT_FIELD") else {}  # rc14-era protocol: the host states is_init
    return {**extra,
        "contract_address": address,
        "sender_address": sender,
        "origin_address": sender,
        "signer_address": sender,
        "chain_id": 61999,
        "value": 0,
        "transaction_timestamp": "2026-11-25T00:00:00Z",
    }


async def _execute(storage_path: Path, *, code, calldata: bytes, address=CONTRACT_ADDR, timeout=900.0, apply_changes=True, sender=SENDER, is_sync=True, leader_public_data=None, is_init=None):
    ctx = _Ctx()
    host_path = Path("/tmp") / f"gvmh-{os.getpid()}-{os.urandom(4).hex()}.sock"
    host = MockHost(
        path=str(host_path),
        storage_path_pre=storage_path,
        storage_path_post=storage_path,
        balances={},
        running_address=address,
        ctx=ctx,
    )
    with host as mock_host:
        try:
            async with base_host.ManagerClient(MANAGER, connect_timeout=ctx.get_manager_connect_timeout()) as client:
                res = await base_host.run_genvm(
                    mock_host,
                    timeout=timeout,
                    manager_uri=MANAGER,
                    manager_client=client,
                    ctx=ctx,
                    is_sync=is_sync,
                    leader_public_data=leader_public_data,
                    debug_mode="unsafe",
                    message=_message(address, sender, is_init=(code is not None) if is_init is None else is_init),
                    host_data='{"node_address":"test","tx_id":"test"}',
                    host="unix://" + str(host_path),
                    bucket_totals=base_host.default_bucket_totals(4),
                    code=code,
                    calldata=calldata,
                    request_extra={"no_modules": True, "hook_cross_contract_calls": True},
                )
            res.disagreed = getattr(mock_host, 'nondet_disagreement_call_no', None)
            if apply_changes and res.result_kind == host_fns.ResultCode.RETURN:
                for key, value in res.result_storage_deltas:
                    assert len(key) == 36
                    mock_host.storage.write(address, key[:32], int.from_bytes(key[32:], "big") * 32, value)
        finally:
            await host.stop_connections()
    return res


async def deploy_then_call(code: bytes, ctor_args=None, method="#get-schema", args=None):
    """Step 1: deployment (code supplied => is_init). Step 2: call `method` on the deployed contract."""
    work = Path(tempfile.mkdtemp(prefix="gvmh_"))
    storage_path = work / "storage.pickle"
    storage_path.write_bytes(pickle.dumps(MockStorage()))
    deploy_cd = gvm_calldata.encode({"args": list(ctor_args)} if ctor_args else {})
    dep = await _execute(storage_path, code=code, calldata=deploy_cd)
    call = None
    if dep.result_kind == host_fns.ResultCode.RETURN:
        call_cd = gvm_calldata.encode({"": method, **({"args": list(args)} if args else {})})
        call = await _execute(storage_path, code=None, calldata=call_cd, apply_changes=False)
    return dep, call


def describe(res) -> dict:
    return {
        "result_kind": getattr(res.result_kind, "name", res.result_kind),
        "result_data": res.result_data,
        "vm_error": res.vm_error_description,
        "stderr": (res.stderr or "")[-2500:],
        "stdout": (res.stdout or "")[-1200:],
    }


def _dump(label, res):
    d = describe(res)
    print(f"=== {label}")
    print(json.dumps(d, indent=1, default=lambda o: o.hex() if isinstance(o, (bytes, bytearray)) else str(o))[:5000])
    for rec in (res.genvm_log or [])[-60:]:
        if str(rec.get("level")) in ("error", "warn", "warning"):
            print("GENVM_LOG:", json.dumps(rec, default=str)[:700])


def main():
    path = Path(sys.argv[1])
    ctor = None
    if "--ctor" in sys.argv:
        ctor = json.loads(sys.argv[sys.argv.index("--ctor") + 1])
    dep, call = asyncio.run(deploy_then_call(path.read_bytes(), ctor_args=ctor))
    _dump("DEPLOY (is_init, runs __init__)", dep)
    if call is not None:
        _dump("#get-schema (what Studio runs to load the schema)", call)
    else:
        print("=== #get-schema NOT RUN because the deployment did not return")


if __name__ == "__main__":
    main()
