# ProofMarket V1 — Design

ProofMarket verifies a **bounded UTF-8 text deliverable** against **2–5 acceptance criteria that
were committed before work started**. It is not a payment system, escrow, prediction market or
generic auditor. It fetches nothing, executes nothing, and stores no deliverable text.

## 1. Authorization matrix

Identity is always `gl.message.sender_address`. There is no owner, admin, privileged evaluator or
override anywhere in the contract (asserted by `test_no_admin_owner_or_override_surface`).

| Operation | Who | Allowed when | Effect |
|---|---|---|---|
| `create_work(nonce, title, description, criteria_json)` | anyone → becomes requester | `work_id` unused | Work in `DRAFT` with committed criteria |
| `update_criteria(work_id, criteria_json)` | requester only | `DRAFT` | Replaces criteria + commitment |
| `activate_work(work_id, acknowledged)` | requester only | `DRAFT`, `acknowledged == true` | `OPEN`; criteria frozen for good |
| `accept_work(work_id)` | anyone (first wins) | `OPEN` | Binds executor; `IN_PROGRESS` |
| `submit_delivery(work_id, content, acknowledged)` | designated executor only | `IN_PROGRESS`, `acknowledged`, `deliveries < 2`, no delivery awaiting evaluation | Registers an immutable submission |
| `evaluate_delivery(submission_id, content)` | **anyone** | work `IN_PROGRESS`, submission `PENDING`, content matches commitments | One committed verification record |
| `close_work(work_id)` | requester only | not `CLOSED`, no delivery awaiting evaluation | `CLOSED` (`CLOSED_BY_REQUESTER`) |
| getters | anyone | — | read-only |

Deliberate non-restriction: the spec says "do not add arbitrary authorization exceptions", so the
requester may also accept their own work. No value moves in V1, so self-dealing has no financial
effect, but a self-accepted work proves nothing about an independent party.

## 2. State machines (independent)

**Work**: `DRAFT → OPEN → IN_PROGRESS → CLOSED`. Never backwards. Closure reasons:
`ACCEPTED`, `DELIVERY_LIMIT_REACHED`, `EVALUATION_EXHAUSTED`, `CLOSED_BY_REQUESTER`.
The requester cannot close while a delivery awaits evaluation (prevents closing just before an
unfavourable-to-them `ACCEPTED`).

**Submission**: `PENDING → FINALIZED | EXHAUSTED` (terminal). Immutable fields: work id, seq,
executor, content hash, byte length, encoding, segmentation, segment count, manifest hash,
criteria hash.

**Verification record** (one per *committed* attempt, id `<submission_id>#<n>`, n ≤ 3), only these
states are ever persisted:

* `FINALIZED` — business result stored (`ACCEPTED` / `REJECTED` / `INDETERMINATE`) with findings.
* `RETRYABLE_FAILURE` — a controlled operational failure, independently confirmed and committed.
* `EXHAUSTED` — the 3rd committed failure; the submission becomes `EXHAUSTED`, evaluation prohibited.

Never persisted (protocol observations, visible only in receipts): `EXECUTING`,
`VALIDATOR_DISAGREEMENT`, `VM_FAILURE`, `INTERNAL_ERROR`, `ROTATION`. A source scan test enforces it.

**Delivery rules** (separate from attempts): max 2 deliveries. `ACCEPTED` closes the work. First
delivery `REJECTED`/`INDETERMINATE` or `EXHAUSTED` → one corrected delivery allowed. The second
delivery finalized (any verdict) or exhausted → work closes. A second delivery is impossible while
the first is still `PENDING`. A failed/disagreed transaction consumes nothing.

## 3. Data model

* `Work`: id, requester, title, description, `criteria_json` (canonical), `criteria_hash`,
  `criteria_count`, status, `requester_ack`, executor (+`has_executor`), `deliveries`,
  `awaiting_evaluation`, `last_verdict`, `close_reason`.
* `Submission`: id (`<work_id>:<seq>`), work id, seq, executor, `content_hash`, `content_bytes`,
  `encoding` (`utf-8/v1`), `segmentation` (`lines-v1`), `segment_count`, `manifest_hash`,
  `criteria_hash`, `executor_ack`, state, `verification_count`, `final_verification_id`.
* `Verification`: id, submission id, work id, attempt, state, verdict, `failure_code`,
  `findings_json` (canonical, normalized), evaluator, the three hashes, `schema_version`.
* All three live in `TreeMap[str, Record]` keyed by **deterministic ids** (never list positions):
  `work_id = keccak256(b"PROOFMARKET/WORK/v1\0" ‖ requester ‖ nonce₃₂)`.

## 4. Commitments (byte-exact)

| Commitment | Definition |
|---|---|
| Content | `keccak256(content.encode("utf-8"))` — **no normalization of any kind** (CRLF vs LF changes it). Plain hash so anyone can recompute it. |
| Criteria | `keccak256(b"PROOFMARKET/CRITERIA/v1\0" ‖ canonical_json(criteria))` |
| Manifest | `keccak256(b"PROOFMARKET/MANIFEST/v1\0" ‖ canonical_json({segmentation, content_hash, segments:[[id, keccak256(segment)]…]}))` |
| canonical_json | `json.dumps(x, sort_keys=True, separators=(",",":"), ensure_ascii=False)`, UTF-8, no BOM; hex digests lowercase, no `0x` |

**Derived segmentation `lines-v1`** (a separate representation from the exact content): CRLF/CR→LF,
split on LF, strip surrounding whitespace, drop empty lines, cut lines into chunks of 240 code points;
ids `S001…`; ≤128 segments, else the submission is refused. At evaluation the re-supplied content is
re-hashed and re-segmented and **must match the content and manifest commitments before any LLM call**.
Criteria are re-hashed from stored text and must match both stored hashes.

A hash does **not** establish authenticity, correctness or availability; a submitter-supplied URL (not
used in V1) would not establish independent retrieval.

## 5. Consensus design

Leader (`_leader_evaluate`): one LLM call → strict parse → normalized findings, **or** a structured
`OPERATIONAL_FAILURE`. The leader never raises for recoverable failures.

Validator (`_validator_check`), for a leader `EVALUATION`:

1. Strictly re-validate the leader's findings (structure, vocabulary, element partition, evidence ids
   inside *this submission's* manifest, status-dependent rules) **and** require them to already be in
   normalized form (what is verified is exactly what will be stored). No LLM is spent if this fails.
2. Independently run the evaluation on its own copy of the snapshot.
3. Require exact equality of every decision-bearing field: criterion id, **status, reason code,
   detected-element ids, missing-element ids**. Derived overall verdict is implied.
4. Verify **every cited segment** with a second independent LLM call: each (criterion, segment, claimed
   finding) must be confirmed as supported. Any `false`, malformed, missing, reordered or extra check, or
   an LLM failure → disagree.
5. Evidence **ids are not compared** between leader and validator: different but valid evidence for the
   same findings does not break consensus; unsupported/fabricated/out-of-range evidence does.

Validator for a leader `OPERATIONAL_FAILURE` (spec §3.2): the code must be in the closed set and
`retryable` must be `true`; the validator **independently performs the same operation** and agrees only
if it observes the **same failure category**. Validator success, different category, or an uncontrolled
code → disagree. A leader can therefore not force a retry by declaring failure.
A leader `UserError`/`VMError` (non-`Return`) is never agreed with.

Post-consensus (deterministic): re-validate, derive the verdict **in the contract**
(`any FAIL → REJECTED`; else `any INDETERMINATE → INDETERMINATE`; else `ACCEPTED`), write one immutable
record, update submission/work. The LLM has no verdict field (a smuggled one makes the response malformed).

Normalization: findings ordered by committed criterion position; `detected`/`missing`/`evidence` sorted;
duplicates are invalid (not de-duplicated); no case folding, synonyms or fuzzy matching; free-text
`explanation` is tolerated, **discarded**, never stored or compared.

### Where two LLMs can legitimately differ (and what the contract does)

| Situation | Behaviour | Cost |
|---|---|---|
| Borderline criterion (PASS vs INDETERMINATE) | validators disagree → rotation / no commit | liveness |
| Same status, different reason code (e.g. `EVIDENCE_MISSING` vs `EVIDENCE_AMBIGUOUS`) | disagree (reason is decision-bearing, spec §4) | liveness |
| Same findings, different evidence ids / wording | agree | none |
| One model cites a segment another finds irrelevant | disagree (cited evidence must be independently supported) | liveness |
| One model's output is malformed | leader: `LLM_MALFORMED_OUTPUT`; validator: cannot confirm → disagree | retry |

The contract never weakens equivalence to improve liveness. Mitigation is on the requester side:
write observable criteria and use `elements` (≤3, stable ids `E1…`) so presence/absence is checkable.

## 6. Failure handling and the on-chain counter (spec §3)

* Recoverable failures: `LLM_UNAVAILABLE` (the SDK raised `NondetException`: provider/node error) and `LLM_MALFORMED_OUTPUT`
  (the text answer could not be parsed or failed strict validation). The contract asks the model for **text** and parses it
  itself (bounded, duplicate keys rejected, code fences tolerated) so the two categories stay distinguishable. Provider text is
  never stored. Everything else reverts.
* On the real v0.4 runtime a total provider outage (HTTP 5xx/429 from every backend) is a **fatal** module error: the transaction aborts and nothing is committed (`API_COMPATIBILITY.md` §8). `LLM_UNAVAILABLE` is reserved for non-fatal `NondetException`s, which were not reproducible on the real engine.
* The counter counts **committed** failure records only. A reverted transaction cannot increment it, and
  **is not free for the caller**; the contract cannot cap reverted executions globally. No indexer or
  rate limiter was added.
* Max committed attempts per submission: 3 (`EXHAUSTED` on the third failure).

## 7. Limits (all constants live in one section of the contract; PROJECT limits, not protocol limits)

| Constant | Value | Rationale |
|---|---|---|
| Criteria | 2–5 | spec |
| Title / description | 120 / 1000 bytes | UI-scale text; single-line |
| Criterion description / guidance / observable | 300 / 400 / 300 bytes | bounded prompt share |
| Elements per criterion / bytes | 3 / 120 | closed per-criterion vocabulary |
| Criteria input (JSON) | 9216 bytes, depth ≤4 | worst legit ASCII input ≈7.7 KB; nesting checked before `json.loads` |
| Content | 1–8192 UTF-8 bytes | keccak is pure Python (~29 ms per 8 KiB on CPython) and is run ~2× per evaluation (content + per-segment manifest); fits ≈3–7k tokens |
| Segment / count | 240 chars / 128 | stable ids `S001–S128`; bounds manifest cost |
| Evidence per criterion | 3 | bounds citation-check work |
| Prompt | ≤32768 bytes | measured worst case (5 max criteria + 8192 `"`) = 26 348; checked **at submission** for both prompts so a registered delivery is always evaluable |
| LLM response / JSON nesting | ≤4096 bytes / ≤5 levels | worst legit ≈1.3 KB; bounds parsing |
| Deliveries / committed attempts | 2 / 3 | spec / conservative |
| Works per transaction | 1 | no batch API |

Criteria JSON must be sent as raw UTF-8 (`ensure_ascii=False`); `\uXXXX` escaping inflates the input.

## 8. Privacy and third-party exposure (spec §6)

Two separate exposure surfaces, **neither is confidentiality**:

1. **Public chain data**: all calldata (criteria, deliverable text on `submit_delivery` *and again* on
   `evaluate_delivery`) and all contract data are potentially public. Storing only a hash does **not**
   make the original calldata private.
2. **Third-party LLM providers**: validators send criteria and content to external model providers.

The requester acknowledges at `activate_work`, the executor at `submit_delivery` (`acknowledged=true`
required). The acknowledgement is not a privacy guarantee and does not prove understanding of any
provider's retention. **Never submit passwords, private keys, confidential documents or sensitive
personal data.** Publicly visible: title, description, criteria, hashes, metadata, findings, addresses,
and the deliverable text in calldata. Only committed by hash in storage: the deliverable.

## 9. Prompt-injection threat model (spec §7)

All submitted text is untrusted: fake system prompts, delimiter forgery, "force PASS", "change the
criteria", malformed JSON, schema-like content. Mitigations implemented:

* Fixed trusted instructions first; data after.
* Each segment is a **JSON-string literal on its own line** (`S003: "…"`), so quotes/newlines cannot
  break structure; data is fenced by markers containing the first 16 hex of the content hash, which an
  attacker cannot embed (self-referential 64-bit fixed point).
* Criteria come from committed storage, never from the LLM; the LLM output schema has no verdict and no
  criteria; closed vocabularies; the validator re-checks everything independently.
* Leader-supplied data fed to the citation prompt is controlled vocabulary only (no free text).

These reduce risk; **they do not eliminate prompt injection**.

## 10. Scope of verification (spec §7 of the corrections)

V1 inspects **submitted text only**. It does not execute code, run tests, verify production behaviour or
inspect repositories. A submitted test report is an assertion. The prompt instructs models that claims of
execution are INDETERMINATE (`REQUIRES_EXECUTION_EVIDENCE`), and `PASS` cannot carry that reason. **Honest
limit:** if a model wrongly outputs `PASS` for an execution claim the vocabulary cannot detect it; only
independent validator disagreement can (pinned by a test).

## 11. Residual risks (not mitigated in V1)

1. **Permissionless evaluation can burn bounded attempts** during real LLM instability (anyone may trigger).
2. **Content crafted to induce malformed output** can lead to `EXHAUSTED` without a verdict, letting an
   executor avoid a negative verdict (never obtain `ACCEPTED`). Validators must independently confirm the
   malformed outcome, which limits but does not remove this.
3. **Liveness** under borderline criteria (see §5).
4. **Reverted-transaction cost** is outside the on-chain counter.
5. **No economic layer**: nothing stops spam `create_work`/`submit_delivery` except per-call chain costs.
6. Self-dealing (requester = executor) is permitted by spec.
7. Real consensus, sandbox pickling and provider error behaviour are **unverified** until Studio runs.

## 12. Fees and cost (Studio v0.123)

Every deploy and write needs fees. `evaluate_delivery` is the expensive call: the leader makes 1 LLM call; each validator makes 1
evaluation call plus 1 citation-check call when any evidence is cited. Use the simulation-based estimate for it
(`estimate_transaction_fees_for_write`) rather than the generic one. Failed/reverted transactions still cost the caller.
