# ProofMarket V1 — API & Tooling Compatibility Report (GenVM v0.4 / Studio v0.123)

## 0. What went wrong in the earlier deliveries

Two successive deliveries failed on Studio with `Could not load contract schema`. There were **three separate defects**;
the first one is the root cause of the latest failure.

### 0.1 Root cause: the runner header was malformed (both deliveries)

GenVM does not read the header with Python: its loader (`executor/src/runners/parse.rs`, `code_to_archive_from_text`) takes **every
consecutive leading line that starts with `#`**, treats the first as the version if it starts with `v`, **concatenates all the others
without a separator** and parses that text as the runner JSON. Only a non-`#` line (e.g. a blank line) ends the block.
Both of my deliveries put explanatory `#` comments directly under the `Depends` line, so the runner text was
`{ "Depends": "…" } GenVM v0.4 SDK generation (…` — **invalid JSON**, which the manager reports as a malformed runner.
The official Studio example has a blank line right after the two header lines, which is why "Always put above lines as first" works.

| File | Runner text produced by the GenVM header algorithm | Result |
|---|---|---|
| Official Studio v0.4 example | `{ "Depends": "py-genlayer:kzybg95x…" }` | valid JSON |
| My v0.4 delivery | `{ "Depends": "…" } GenVM v0.4 SDK generation (the only one accepted…` (345 chars) | `Extra data` — invalid |
| My v0.2 delivery | `{ "Depends": "…1jb45aa8…" } GenVM v0.2.16 SDK generation ("generation A"): …` (264 chars) | `Extra data` — invalid |

Fix: the header is exactly two lines **followed by a blank line**; commentary comes after it. Regression tests
(`tests/direct/test_08_runner_header.py`) port the loader's algorithm, require the runner JSON to be exactly `{"Depends": "py-genlayer:kzybg95x…"}`,
include negative controls, and a mutation that re-glues a comment under the header is killed.

**Why nothing caught it:** `genvm-lint`'s `validate` stage and Direct Mode run the Python SDK on the desktop with a mocked WASI
module; neither runs GenVM's header loader, so "schema valid" never proved that Studio could load the file.

**Evidence level: verified on the real GenVM v0.4 executor** (see §8). The same contract with a single comment glued under the header
is rejected by the real executor with `invalid_contract … runner malformed`, whose own hint reads: *"the header is all 8 leading comment line(s),
joined into …, which fails with: trailing characters at line 1 column 84 … leave a blank line between it and ordinary comments"*. The corrected
file deploys and returns its schema. The loader algorithm was also ported into a regression test.

### 0.2 The v0.4 port was still required, but the first diagnosis was incomplete

Studio **v0.123 went live on 2026-11-23**: all **new** deployments must use GenVM **v0.4**, runner
`py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0` (multi-file: `py-genlayer-multi:ys9w7shpvsdswe2fhrxh7agke954catkqb28cngq5924zw9bzx80`);
every deploy/write needs fees; new SDKs (`genlayer-test 0.30.0`, `genlayer-py 0.19.0`, CLI `0.40.0`); chain id `61999`.
I attributed the first failure to the v0.2 runner alone. Because that delivery *also* had the malformed header (§0.1), I cannot say how much of its failure was
generation vs header. The port to v0.4 is correct either way, because new deployments must use it.

### 0.3 Validation gaps in the earlier deliveries

I relied on expired evidence about the target Studio and could not re-verify it live, and the first integration suite used the wrong
`gltest` API (never executed). Both are fixed/disclosed in `AUDIT_REPORT.md`.

## 1. Selected target and evidence

| Item | Value |
|---|---|
| Network | GenLayer Studionet (Studio v0.123+) |
| Runner | `py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0` (single-file) |
| Header | `# v0.4.0` / `# { "Depends": "py-genlayer:kzybg95x…" }` (same layout as the official Studio v0.4 example) |
| Evidence the runner is the real one | The `genvm-universal.tar.xz` bundle of `genlayerlabs/genvm-manager` release `v0.6.0-rc17` contains `runners/py-genlayer/kz/ybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0.zip`, whose `runner.json` depends on `py-lib-genlayer-std:0v3kztgq…`. Runners are content-addressed, so this is exactly what Studio executes. |
| Schema validation | `genvm-lint` stage `validate` **ok** against that runner: contract `ProofMarket`, 13 methods (7 write / 6 view), 0 constructor params — the step that failed on Studio before. |

Note: GenVM releases moved from `genlayerlabs/genvm` (tags end at `v0.3.0-rc7`) to **`genlayerlabs/genvm-manager`**
(`v0.6.0-rc*`). The `genvm` `main` branch is *behind* the v0.4 documentation (e.g. `run_nondet_default` lacks
`catch_vm_error`/`custom_runners`), so it was **not** used as an authority; the extracted v0.4 runner and the official
migration guide were.

## 2. Changes applied (official v0.2 → v0.4 migration guide)

| v0.2.16 (old) | v0.4 (now) |
|---|---|
| `from genlayer import *` | `import genlayer as gl` + `from genlayer.types import *` |
| `class X(gl.Contract)` | `class X(gl.contract.Contract)` |
| `@allow_storage` | `@gl.storage.allow` |
| `TreeMap[str, T]` | `gl.storage.TreeMap[str, T]` |
| `u32(n)` (callable) | plain `int` assigned to a `u32`-annotated field (sized ints are `Annotated`, not callable) |
| `Address(b"\x00"*20)` | `Address.ZERO` |
| `gl.vm.run_nondet` (sandboxed) | **`gl.vm.run_nondet_default`** (sandboxed). In v0.4 plain `run_nondet` is the **unsandboxed** variant and is never used (source-level test). |
| `exec_prompt(..., response_format="json")` | `exec_prompt(prompt)` (text) + own parse — see §4 |
| `NondetException("msg")` | `NondetException(causes=[...], ctx={})` (test tooling) |
| `genlayer.py.*`, `genlayer.gl.*` imports in tests | `genlayer.*` |

Unchanged and verified: `gl.message.sender_address`, `gl.vm.UserError(data)`, `gl.vm.Return`/`gl.vm.Result`,
`gl.nondet.exec_prompt`, `gl.nondet.NondetException`, `Address.as_bytes`/`as_hex`, `Keccak256` (`genlayer.types`),
`__init__` without decorator (special methods must not carry `gl.public`).

## 3. `run_nondet_default` semantics in the real v0.4 SDK

Read from the extracted runner (`genlayer/vm/__init__.py`):

* The validator runs `validator_fn(leaders_result)` inside `spawn_sandbox`; `leaders_result` is `Return | UserError | VMError`.
* **Behavioural difference from v0.2:** if the validator's result type differs from the leader's (e.g. leader raised
  `UserError`, validator returned `bool`), v0.4 **raises `TypeError`** instead of returning `False`. In ProofMarket the
  leader never raises for recoverable failures and the validator never agrees with a non-`Return` leader, so the effect is
  the same (disagreement) but it is reached through an error. Direct Mode does not reproduce this.
* `NondetException` is `NondetException(causes: list[str], ctx: dict)`; messages are node-specific, so the contract
  classifies by **exception type only** and never stores or compares the text.

## 4. Why the contract uses TEXT mode and parses JSON itself

Evidence from the real SDK: `exec_prompt(response_format="json")` expects the node to return JSON **as text** and
raises `NondetException("…invalid JSON…")` for non-JSON model output. With JSON mode a malformed answer would be
indistinguishable from a provider outage, so the two failure categories the spec requires could not be told apart.
In text mode the contract parses deterministically (`_parse_llm_json`): code fences stripped (as in the official Studio
example), size ≤ 4096 B, nesting ≤ 5, **duplicate keys rejected**, then strict schema validation.
`NondetException` ⇒ `LLM_UNAVAILABLE`; anything the contract cannot parse/validate ⇒ `LLM_MALFORMED_OUTPUT`.

## 5. Storage

`@gl.storage.allow` dataclasses of `str/bool/Address/u32` fields in `gl.storage.TreeMap[str, Record]`. No `dict`/`list`/
bare `int` persisted. Verified by real-SDK schema generation, zero-arg deployment in Direct Mode, and read-back of every
record type. `copy_to_memory` is not used: closures capture only plain `list`/`str` snapshots (tested), full
`cloudpickle` dumps+loads round trip (also by-value module) tested, `RuntimeWarning` promoted to errors.

## 6. Tooling

| Tool | Version | Notes |
|---|---|---|
| `genvm-linter` | 0.11.1rc2 | Needs `GENVM_VERSION=v0.6.0-rc17` (otherwise it queries the GitHub API and may fall back to v0.2.16). |
| `genlayer-test` | **0.30.0** (stable; required by Studio v0.123) | Direct Mode also honours `GENVM_VERSION`. |
| `genlayer-py` | 0.19.0 | |
| `cloudpickle`, `pytest` | 3.1.3, 9.2.0 | |

**Linter false positives (evidence, not assumption).** `genvm-lint` reports `E014` (class needs `@allow_storage`) and
`E010` (`gl.nondet.*` not reachable from an equivalence block). Its source (also on `main`, 2026-09-03) only recognises
`allow_storage` and `gl.vm.run_nondet`/`run_nondet_unsafe`; it has **no** knowledge of `gl.storage.allow` or
`run_nondet_default`, the names the official v0.4 guide mandates. The real-SDK `validate` stage passes. Using the old
names would break the contract, so the warnings are left and documented (`ok:false` in the lint section is expected).

**`genlayer-test 0.30.0` mock defect + workaround.** Its `mock_llm` auto-parses JSON-looking strings into `dict`s, but the
v0.4 SDK requires the node's answer to be text: every JSON-valued mock fails with `text result is not a string` /
`JSON result is not text` in both modes (observed). The suite's autouse fixture `faithful_llm_mock` delivers the mocked string
unparsed, as the node does. This should be reported upstream.

**Integration API.** `contract.method(args=[…])` only builds a `ContractFunction`; reads are `.call()`, writes are
`.transact(fees=…)`; fees come from `client.estimate_transaction_fees()` (generic) or
`client.estimate_transaction_fees_for_write(…)` (simulation-based, Studio chains only). The previous integration suite
misused this API and had never run; it was rewritten (still not executed, §7).

## 7. Not verified

| Item | Status | What is needed |
|---|---|---|
| Deployment/schema load on the **live** Studio v0.123 | **UNVERIFIED** (the real v0.4 executor loads it — see §8 — but the live Studio network was not reachable) | Run `tests/integration` / `genlayer deploy` with CLI 0.40.0 where Studio is reachable (here: no DNS for `studio.genlayer.com`, no local Studio, no Docker). |
| Real validator consensus, real `NondetException`s, the `TypeError` path of §3 | **UNVERIFIED** | Same. |
| Fee estimation for `evaluate_delivery` (up to 3 LLM calls per validator) | **UNVERIFIED** | Use the simulation-based estimate; budget accordingly. |
| Real gas / calldata / memory limits | **UNVERIFIED** | Contract bounds are *project* limits. |
| Linter gate `ok:true` | not achievable until the linter learns the v0.4 names | Upstream linter update. |

### Dry-run against the real Studio (no transaction, no fees)

Official method from the `genlayer-dev` skill (`write-contract`): it loads the contract in that network's GenVM; a `result` with the
schema means header and API are right, and an `execution failed` error embeds `stderr` and `genvm_log` in its `message`.

```bash
curl -s https://studio.genlayer.com/api -H 'content-type: application/json' \
  -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"gen_getContractSchemaForCode\",\"params\":[\"0x$(xxd -p contract.py | tr -d '\n')\"]}"
```
(`contract.py` = `proofmarket.py`.) It imports the contract but does not run `__init__`; the constructor is `pass` and takes no arguments.

### How the real engine was run (§8)

`genvm` v0.4 (from the `genvm-manager` `v0.6.0-rc17` bundle) runs locally once musl's loader is linked. The manager, the host protocol
(`genvm-manager` repo, `tests/runner`) and the real LLM module were assembled into the harness in `tools/real_engine/`.

## 8. Real-engine verification (GenVM v0.4 executor, real manager, real LLM module)

Harness: `tools/real_engine/` (README there). Only the LLM **provider** is fake (scripted answers); everything else is the real v0.4 stack.

| Check | Result |
|---|---|
| Deploy with zero args (`is_init`) | `RETURN` |
| `#get-schema` (what Studio runs) | `RETURN`; 13 methods (7 write / 6 view), constructor with no params — saved as `docs/real_engine_schema.json` |
| **Control:** same file with one comment glued under the header | `invalid_contract runner malformed` (causation shown) |
| Official Studio `Storage` example through the same harness | deploys and returns its schema (harness validated) |
| Authorization / bounds / commitment errors from real storage | `[EXPECTED] ACK_REQUIRED`, `NOT_REQUESTER`, `NOT_EXECUTOR`, `CONTENT_HASH_MISMATCH` |
| S1 leader approves | commits `FINALIZED/ACCEPTED`, work `CLOSED` |
| S2 validator with different but valid evidence | agrees |
| S3 validator sees a FAIL criterion · S4 a citation unsupported · S7b leader claims failure but validator succeeds | **disagree** (`notify_nondet_disagreement`) |
| S6/`empty` model text not JSON / empty | committed `RETRYABLE_FAILURE / LLM_MALFORMED_OUTPUT`, no verdict |
| S7a validator hits the same failure category | agrees |
| S8 three committed failures | `RETRYABLE, RETRYABLE, EXHAUSTED`; a 4th evaluation is refused; S8b retry after failure finalizes attempt 2 |
| S10 hostile prompt-injection content | evaluates; criteria untouched; verdict contract-derived |
| S11 worst case (5 max criteria + 8192 chars) | create 1.3 s, submit 1.4 s, leader eval 2.7 s, validator 2.7 s wall-clock (pure-Python `Keccak256` in WASM is not a problem at these sizes) |

**Observed behaviour that changes an earlier assumption.** When the only LLM provider answers HTTP 500/429, the real module raises a
**fatal** error (`NO_PROVIDER_FOR_PROMPT`) and the transaction aborts with `INTERNAL_ERROR`: nothing is committed, and `NondetException` is **not**
raised. So `LLM_UNAVAILABLE` (a caught `NondetException`) was **not reproduced** on the real engine; it remains defined for non-fatal module errors
and is exercised only in Direct Mode. A total provider outage is therefore a reverted transaction (safe, but not counted by the on-chain attempt counter).

**What this does not prove:** behaviour on the live Studio network (fees, real chain, other validators' real LLMs), real model behaviour, or multi-validator
rotation. It does prove that the file loads on the real v0.4 executor and that the leader/validator logic behaves as designed on it.

### 8.1 Re-run on the executor release matched to Studio v0.123 (`genvm-manager` `v0.6.0-rc14`)

The `genlayer-dev` skill places the v0.4 executor of Studio v0.123 in `v0.6.0-rc14` (the checks above used `rc17`). Same harness, executor and host
protocol taken from the `rc14` tag (that protocol requires `is_init` inside the message; `GVM_IS_INIT_FIELD=1`), in **both** flows —
deploy then `#get-schema`, and `#get-schema` directly on the code with `is_init=false`:

| File | deploy → `#get-schema` | direct `#get-schema` (`is_init=false`) |
|---|---|---|
| Official Studio `Storage` example | `RETURN` / `RETURN` | `RETURN`, 3 methods |
| **`proofmarket.py` (sha256 `b6b009f16cbe23ae…`)** | **`RETURN` / `RETURN`**, constructor without params | **`RETURN`, 13 methods** |
| Control: same file, comment glued under the header | `VM_ERROR invalid_contract runner malformed` | `VM_ERROR invalid_contract runner malformed` |

`#get-schema` wall time (warm): ~1.0 s for the official example and ~1.0–1.2 s for `proofmarket.py`, so file size is not a plausible cause of a timeout.

Consequence: **the delivered file loads on the real v0.4 executor of both releases.** If a deployment of this exact file still reports
`Could not load contract schema`, the cause is outside the file's structure and must be read from Studio's own error (the dry-run in §7,
which returns `stderr` and `genvm_log`). Things that can differ and cannot be checked from here: the file actually uploaded (an older copy
with the glued header, or text altered by copy/paste), the network selected in the client, or Studio-side behaviour.
