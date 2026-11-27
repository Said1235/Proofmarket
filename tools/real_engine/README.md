# Real-engine verification (GenVM v0.4 executor + manager + LLM module)

Direct Mode and `genvm-lint validate` run the Python SDK on desktop Python with a mocked WASI module. They do **not** run GenVM's
header loader, the WASM CPython runtime, real storage, or the real `run_nondet_default` machinery, which is why they once reported
"schema valid" for a file Studio could not load. These scripts run the contract on the **real** executor.

What runs for real: `genvm` v0.4 (from `genlayerlabs/genvm-manager` `v0.6.0-rc17`), `genvm-modules manager`, `genvm-modules llm`,
runner `py-genlayer:kzybg95x…`, the real header loader and WASM CPython. What is fake: only the OpenAI-compatible **provider**
(`fake_openai.py`), so model answers are scripted. Not covered: a live Studio, real models, multi-validator consensus, fees.

## Setup (what was done by hand in the authoring environment; Linux x86-64; ~0.5 GB of downloads)
1. Download `genvm-universal.tar.xz` and `genvm-amd64-linux.tar.xz` from the `v0.6.0-rc17` release of `genlayerlabs/genvm-manager`,
   extract the amd64 one to `$GVM_INSTALL` (it contains `bin/` and `executor/v0.4.0-rc1/`), and link the universal bundle's
   `runners/` to `$GVM_INSTALL/runners`.
2. The binary is linked against musl: `ln -s $GVM_INSTALL/lib/libc.so /lib/ld-musl-x86_64.so.1` (needs root).
3. Clone `genlayerlabs/genvm-manager` (it holds the host protocol in `tests/runner/{origin,gvm_extra}`); set `GVM_TESTS_RUNNER`
   to its `tests/runner`.
4. `pip install aiohttp pyyaml` (venv in `$GVM_VENV`).
5. `$GVM_CFG/genvm-manager.yaml` (keys: `manifest_path`, `chainforks_path` under `$GVM_INSTALL/data`, `default_network: "dev"`, …) and
   `$GVM_CFG/llm.yaml` (the shipped `genvm-module-llm.yaml` with every backend disabled except one `openai-compatible` backend whose
   `host` is `http://127.0.0.1:8099`).

## Use
```bash
python dump_schema.py ../../contracts/proofmarket.py out.json   # deploy + #get-schema (what Studio runs to load the schema)
./run_full.sh ../../contracts/proofmarket.py                    # 14 consensus scenarios (leader / validator / failures / limits)
python stop_all.py                                              # stop manager, llm module and fake provider
```
Request rules learned from the executor: a request that supplies `code` is a **deployment** (its entry payload must not carry the `""`
method key); `#get-schema` is therefore a second call on the deployed contract with `{"": "#get-schema"}`. Validator disagreement is
not a result code: the host is notified (`notify_nondet_disagreement`), which the harness exposes as `res.disagreed`.

## Matching the release used by Studio v0.123
The `genlayer-dev` skill places the v0.4 executor of Studio v0.123 in `genvm-manager` `v0.6.0-rc14`. Use that release's amd64 bundle and the
**host from the same tag** (`git clone --branch v0.6.0-rc14 …`): its protocol needs `is_init` inside the message, so set `GVM_IS_INIT_FIELD=1`.
Newer hosts (`main`, rc17) derive `is_init` from whether code is supplied and must not receive that field.
