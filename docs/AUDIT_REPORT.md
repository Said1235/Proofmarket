# ProofMarket V1 — Independent Adversarial Audit (GenVM v0.4)

Scope: `contracts/proofmarket.py` (single file, runner `py-genlayer:kzybg95x…`, GenVM v0.4), Direct Mode suite
(203 tests, LLM mocked), mutation audit, **14 scenarios on the real GenVM v0.4 executor** (real manager and LLM module, scripted provider), manual review. **The live Studio network was not reached.**

## Verdict

**READY FOR STUDIO INTEGRATION TESTING — NOT PRODUCTION-READY.** The previous deliveries did not load (F0). This one **deploys and returns its schema on the real GenVM v0.4 executor**, and a control experiment shows the header defect was the cause. It has **not** been run on the live Studio network.

## 1. Gates

| Gate | Result |
|---|---|
| **Real GenVM v0.4 executor** (`tools/real_engine`): deploy + `#get-schema` | **RETURN / RETURN** · 13 methods, ctor with no params (`docs/real_engine_schema.json`). Control: header with a glued comment → `invalid_contract runner malformed` |
| **Real executor of the release matched to Studio v0.123** (`v0.6.0-rc14`), both flows | official `Storage` example, **`proofmarket.py`** and the glued-header control behave as expected (`API_COMPATIBILITY.md` §8.1); `#get-schema` ≈1 s |
| **Real executor**: 14 consensus/limit scenarios (leader, validator, failures, attempts, injection, worst case) | **14/14** as designed (provider scripted; see `API_COMPATIBILITY.md` §8) |
| `genvm-lint` `validate` (desktop Python with mocked WASI — **not** GenVM's header loader; superseded by the two rows above) | **ok** · `ProofMarket` · 13 methods (7 write / 6 view) · 0 ctor params |
| `genvm-lint` `lint` | `ok:false` only because of `E010` ×2 and `E014` ×3 — **false positives**: the linter (0.11.1rc2 and its `main`) does not know `gl.storage.allow` / `run_nondet_default` (evidence in `API_COMPATIBILITY.md` §6) |
| Direct Mode (`pytest tests/direct`, genlayer-test 0.30.0, real v0.4 SDK) | **203 passed** (LLM mocked; pickling warnings are errors) |
| Studio integration (`tests/integration`) | 5 tests collected, **NOT EXECUTED — BLOCKED BY ENVIRONMENT** (no DNS for `studio.genlayer.com`, no local Studio, no Docker, no CLI) |
| Mutation audit | 46 defects injected; **43 killed**, 3 equivalent (§2.1) |

## 2. Findings

| # | Sev. | Finding | Resolution |
|---|---|---|---|
| F0 | **Critical** | **Malformed runner header (root cause of `Could not load contract schema`, in both earlier deliveries).** GenVM concatenates every consecutive leading `#` line into the runner JSON; my explanatory comments glued under the `Depends` line made it invalid (`Extra data`). The linter's `validate` and Direct Mode never run that loader, so they reported success. | Header is exactly two lines + a blank line. `test_08_runner_header.py` ports the loader's algorithm (with negative controls); the "comment glued under the header" mutant is killed. Evidence level: **demonstrated on the real v0.4 executor** with a control experiment (glued header → `invalid_contract runner malformed`; fixed file loads). |
| F1 | **High** | The first delivery was pinned to the v0.2.16 runner although Studio v0.123 requires v0.4 for new deployments; I relied on expired evidence about the target Studio and attributed its failure to the generation alone — it **also** had the header defect (F0), so the two causes cannot be separated. | Ported to v0.4 using the official migration guide and the extracted real v0.4 runner (`genvm-manager` `v0.6.0-rc17`). Runner hash must still be re-verified on the live Studio before any deployment. |
| F2 | **High** | The previous **integration suite used the wrong `gltest` API** (`contract.method(args=…)` does not send a transaction) and ignored the mandatory fees; it had never run, so nothing flagged it. | Rewritten against genlayer-test 0.30.0 (`.call()` / `.transact(fees=…)`, fee estimation). Still unexecuted. |
| F3 | **High** | In JSON response mode, the v0.4 SDK turns non-JSON model output into a `NondetException`, which a type-based classifier would report as a provider outage — the two failure categories the spec requires would be indistinguishable. | Text mode + deterministic bounded parser in the contract (`_parse_llm_json`); 19 tests (fences, duplicate keys, nesting bombs, oversize, categories). |
| F4 | **High (tooling)** | `genlayer-test 0.30.0`'s `mock_llm` breaks every JSON-valued mock against the v0.4 SDK (observed). | Documented defect; autouse `faithful_llm_mock` delivers text like the node. Report upstream. |
| F11 | Medium | **`LLM_UNAVAILABLE` is not reachable by provider outages on the real runtime.** With the only provider answering HTTP 500/429 the real module raises a *fatal* `NO_PROVIDER_FOR_PROMPT` and the transaction aborts (`INTERNAL_ERROR`); no `NondetException` reaches the contract. Direct Mode had assumed it would. | Nothing unsafe happens (no commit, no verdict). Documented in `API_COMPATIBILITY.md` §8 and `DESIGN.md` §6: a total outage is a reverted transaction outside the on-chain counter; `LLM_UNAVAILABLE` stays for non-fatal errors and is Direct-Mode-only evidence. |
| F12 | Info | The verification harness itself had defects while being built (wrong calldata selector key, `is_sync` mode, a fake provider that mangled content parts, a stale server on the port). Each was found by checking against the official `Storage` example and the control experiment rather than assumed. | Fixed; harness validated on the official example before judging the contract. |
| F5 | High (design) | Worst-case evaluation prompt (5 max criteria + 8192 `"`) is **26 348 B**; the original 24 576 B limit would leave a registered delivery un-evaluable. | Limit 32 768 B and `submit_delivery` refuses any content whose evaluation *or* worst-case citation prompt would not fit. |
| F6 | Medium | Mutant "skip stored-criteria integrity check" survived (no test altered the stored criteria text with hashes intact). | Test added; killed. |
| F7 | Medium | Mutant "LLM duplicate JSON keys accepted" survived (my first test failed for another reason). | Tests where "last key wins" would yield a valid answer; killed. |
| F8 | Low | `schema: true` equals `1` in Python. | Strict `type is int` check + tests. |
| F9 | Info | v0.4 `run_nondet_default` raises `TypeError` on leader/validator result-type mismatch (v0.2 returned `False`); Direct Mode doesn't emulate it. | Documented; behaviour is still "never agree with a non-`Return` leader". |
| F10 | Info | Direct-Mode pickling check only warns and only `dumps`. | `cloudpickle` installed, warnings promoted to errors, explicit dumps+loads and by-value round trips. |

### 2.1 Equivalent survivors (analysed, not ignored)

* *Ignore `criterion_id` in the decision comparison* — both lists are validated against the same committed criteria and ordered by
  position, so ids at equal index are equal by construction.
* *`code if code else "LLM_UNAVAILABLE"`* — `code` is always one of two non-empty constants.
* *LLM JSON depth check removed* — any deeper structure already fails the strict schema, and `RecursionError` is also caught. Kept as
  defence in depth for the WASM runtime, which Direct Mode cannot emulate.

## 3. Method

Spec→test traceability (`REQUIREMENTS_TEST_MATRIX.md`); 45-mutant audit (`tools/mutate.py`, run with `GENVM_VERSION=v0.6.0-rc17`);
measurement of worst-case sizes; manual review of every write path and of the leader/validator code against the **extracted v0.4 runner source**.

## 4. Residual risks and unverified items

**Unverified (needs the live Studio network):** the schema load **on Studio itself** (it is verified on the real v0.4 executor; run the `gen_getContractSchemaForCode` dry-run to confirm end to end);  acceptance of the contract on Studionet v0.123; real validator consensus; real `NondetException`
and `TypeError` paths; sandbox pickling in WASM; real gas/calldata/memory limits (contract bounds are *project* limits); **fee estimates**
for `evaluate_delivery` (leader 1 LLM call, each validator up to 2); real model behaviour (injection, execution claims, borderline criteria).

**Accepted design risks (`DESIGN.md` §11):** permissionless evaluation can burn bounded attempts during provider instability; content
crafted to induce malformed output can reach `EXHAUSTED` without a verdict; liveness under borderline criteria; a `PENDING` submission blocks
`close_work` and the corrected delivery until evaluated/exhausted; reverted transactions are outside the on-chain counter; no economic layer;
requester may accept their own work; prompt-injection mitigations reduce but do not eliminate risk, and vocabulary checks cannot detect a model
that wrongly outputs `PASS` for an execution claim.

## 5. Before any production claim

1. Run `tests/integration` on Studionet v0.123 with CLI 0.40.0 / genlayer-test 0.30.0 and report Direct and Studio results separately.
2. Re-verify the runner hash on the live target immediately before deployment.
3. Measure real fees and consensus behaviour; tune bounds from real limits.
4. Obtain explicit authorization before deploying (none was performed).
