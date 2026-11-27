# ProofMarket V1 (GenLayer Intelligent Contract) — GenVM v0.4

Verifies a bounded UTF-8 text deliverable against 2–5 acceptance criteria committed before work starts.
Single file: `contracts/proofmarket.py`. Runner: `py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0`
(GenVM v0.4, required for new deployments on Studio v0.123+). Target: Studionet. **Not deployed. Not production-ready.**

> Privacy: calldata and contract data are potentially public and content is processed by third-party LLM
> providers. Never submit passwords, private keys, confidential documents or sensitive personal data.

## Status
* **Verified on the real GenVM v0.4 executor** (`tools/real_engine`): deploys with zero args, `#get-schema` returns 13 methods, 14/14 consensus scenarios behave as designed (LLM provider scripted). Control experiment: a comment glued under the header makes the real executor reject the contract.
* Direct Mode: 203 passed (LLM **mocked**). Mutation audit: 43/46 killed, 3 equivalent.
* Lint reports E010/E014: known false positives of the linter (it does not know the v0.4 names) — see `docs/API_COMPATIBILITY.md` §6.
* Studio integration: prepared (5 tests), **NOT EXECUTED — BLOCKED BY ENVIRONMENT**.

## Header rule (cause of `Could not load contract schema`)
The first two lines must be `# v0.4.0` and `# { "Depends": "py-genlayer:kzybg95x…" }`, **followed by a blank line**. GenVM concatenates every consecutive leading `#` line into the runner JSON, so a comment glued under the header breaks the contract. Tested in `tests/direct/test_08_runner_header.py`.

Dry-run on Studio before deploying (no transaction, no fees): see `docs/API_COMPATIBILITY.md` §7 (`gen_getContractSchemaForCode`).

## Commands
```bash
python -m venv venv && . venv/bin/activate
pip install "genlayer-test==0.30.0" cloudpickle pycryptodome
pip install --pre "genvm-linter==0.11.1rc2"
export GENVM_VERSION=v0.6.0-rc17            # pins the v0.4 runner bundle (genlayerlabs/genvm-manager)
genvm-lint check contracts/proofmarket.py --json   # `validate.ok` must be true; E010/E014 are known false positives
pytest tests/direct -v                             # Direct Mode (mocked LLM)
python tools/mutate.py 0 45                        # mutation audit (optional)
# Studio (needs Studionet access, genlayer-test 0.30.0 and test GEN for fees; every deploy/write needs fees):
gltest tests/integration/ -v -s --network studionet
```
Deploy with zero constructor arguments and with fees (`estimate-fees` / `estimate_transaction_fees`).

## Real-engine check
`tools/real_engine/README.md` explains how to run the contract on the real executor (deploy + `#get-schema` + consensus scenarios). The live Studio network, fees and real models remain unverified.

## Docs
`docs/API_COMPATIBILITY.md` · `docs/DESIGN.md` · `docs/REQUIREMENTS_TEST_MATRIX.md` · `docs/AUDIT_REPORT.md`
