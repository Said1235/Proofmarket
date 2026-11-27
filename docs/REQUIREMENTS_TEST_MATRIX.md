# ProofMarket V1 — Requirements → Tests Matrix

Legend — **D** = Direct Mode, LLM **mocked** (logic proof only) · **S** = Studio integration
(*prepared, NOT executed: BLOCKED BY ENVIRONMENT*) · **L** = static (lint/schema) · **—** = not testable here.
Test names are in `tests/direct/` (D) and `tests/integration/test_proofmarket_studio.py` (S).

## A. Final invariants (spec §13)

| Invariant | Evidence (test) | Mode | Status |
|---|---|---|---|
| Criteria committed before work begins | `test_create_work_commits_criteria_with_documented_encoding` | D | ✅ |
| Criteria cannot change after activation | `test_update_criteria_only_requester_and_only_in_draft` | D | ✅ |
| Only the designated executor can submit | `test_submit_only_designated_executor_with_ack` | D | ✅ |
| Deliverables bound to exact work/submission ids | `test_submission_is_bound_to_work_executor_criteria_and_immutable`, `test_work_id_is_deterministic_and_bound_to_requester_and_nonce` | D | ✅ |
| Original content commitment checked before evaluation | `test_evaluate_rejects_content_that_differs_in_any_byte`, `test_content_commitment_is_plain_keccak_of_exact_utf8_without_normalization` | D | ✅ |
| Every criterion evaluated exactly once | `test_missing_required_criterion_rejected`, `test_duplicate_criterion_finding_rejected`, `test_unknown_criterion_id_rejected` | D | ✅ |
| Every leader evidence reference independently inspected | `test_validator_inspects_every_cited_segment_of_every_finding`, `test_unsupported_irrelevant_citation_disagrees` | D (mock) | ✅ / real models **unverified** |
| Different but valid evidence does not break consensus | `test_different_but_valid_evidence_selection_agrees_if_cited_ones_are_supported` | D (mock) | ✅ |
| Every decision-bearing field verified | `test_different_controlled_reason_code_…`, `…criterion_status…`, `…missing_or_detected…`, `…overall_verdict…` + mutation audit | D | ✅ |
| Overall verdict derived deterministically | `test_overall_verdict_precedence`, `test_llm_supplied_overall_verdict_is_ignored` | D | ✅ |
| Recoverable failures persisted only when structured **and** independently confirmed | `test_validator_confirms_failure_only_when_it_independently_hits_the_same_category`, `…never_confirms_uncontrolled_failure_codes`, `…confirms_malformed_category_symmetrically` | D (mock) | ✅ / real consensus **unverified** |
| Reverted transactions never represented as committed | `test_reverted_transaction_does_not_increment_the_committed_counter`, `test_snapshot_revert_restores_all_storage` | D | ✅ |
| Validator disagreement / fatal VM failure not persisted | `test_contract_never_persists_protocol_level_observations`, validator-refusal tests in `test_04` | D | ✅ |
| No `EXECUTING` state stored | `test_contract_never_persists_protocol_level_observations` | D | ✅ |
| Attempt limit not misrepresented as a limit on reverts | documented (DESIGN §6); counter test above | D/doc | ✅ |
| `EXHAUSTED` defined and tested | `test_max_three_committed_attempts_then_exhausted`, `test_exhausted_*` | D | ✅ |
| LLM exposure & prompt injection documented | DESIGN §8–§9; `test_injection_text_stays_inside_json_escaped_segment_lines`, `test_prompts_state_the_security_and_execution_rules` | D/doc | ✅ (structure only) |
| No full deliverable stored unnecessarily | `test_content_is_not_persisted_and_no_getter_returns_it` | D | ✅ |
| No frontend/backend/fetching/payment/escrow/token | source review; `get_limits`/public surface test | D | ✅ |
| No deployment | none performed | — | ✅ |
| No transient failure creates a finalized rejection | `test_no_transient_failure_ever_creates_a_finalized_rejection` | D | ✅ |
| No submission can reference another submission's evidence | `test_evidence_from_another_submission_is_out_of_this_submissions_manifest` | D | ✅ |
| No unverified runtime behaviour presented as proven | `test_claimed_execution_is_not_proof_…`, `test_documented_residual_risk_…` | D (mock) | ✅ / honest limit pinned |

## B. Regression suite required by the corrections (§11)

| Required test | Evidence |
|---|---|
| Different free text, equivalent structured findings | `test_different_free_text_same_structured_findings_agree`, `test_free_text_explanations_are_tolerated_but_discarded` |
| Different reason codes, same overall status | `test_different_controlled_reason_code_same_overall_verdict_disagrees` |
| Missing required criteria | `test_missing_required_criterion_rejected` |
| Duplicate criterion findings | `test_duplicate_criterion_finding_rejected` |
| Unknown evidence ids | `test_unknown_or_malformed_evidence_ids_rejected` |
| Evidence from another submission | `test_evidence_from_another_submission_…` |
| Content / criteria / manifest hash mismatch | `test_evaluate_rejects_content_…`, `test_tampered_manifest_or_criteria_commitment_is_detected`, `test_tampered_stored_criteria_text_with_untouched_hashes_is_detected` |
| Reordered criteria and evidence references | `test_reordered_criteria_and_evidence_normalize_identically` |
| Repeated verification attempts | `test_max_three_committed_attempts_then_exhausted`, `test_finalized_verification_cannot_be_changed_or_repeated` |
| Retry after transient failure | `test_retry_after_transient_failure_succeeds_and_never_overwrites_history` |
| Permanent failure after max attempts | `test_max_three_committed_attempts_then_exhausted`, `test_exhausted_second_delivery_closes_work_without_any_business_verdict` |
| Two concurrent submissions, same requester | `test_two_works_same_requester_and_same_nonce_other_requester_coexist`, `test_concurrent_creation_and_acceptance_races_have_a_single_winner`, `test_duplicate_work_id_rejected_without_overwrite` |
| Resource-boundary inputs | `test_content_size_boundaries_in_utf8_bytes`, `test_segment_count_boundary`, `test_criteria_count_boundaries`, `test_criterion_field_boundaries`, `test_element_boundaries`, `test_title_description_boundaries_and_required`, `test_worst_case_prompt_is_accepted_and_evaluable` |
| Public-data / privacy assumptions | `test_content_is_not_persisted_and_no_getter_returns_it` (+ DESIGN §8) |
| LLM claims code was executed | `test_claimed_execution_is_not_proof_and_cannot_be_encoded_as_pass_by_reason_code` |
| Hostile 300 KB HTML | `test_hostile_300kb_html_rejected_before_any_hashing_or_segmentation`, `test_in_bound_pathological_markup_is_treated_as_opaque_text`. V1 does **not** parse/strip HTML; oversized input is rejected before any hashing or segmentation, so the HTML-parser attack surface is excluded by design. |

## C. Technical-compatibility checks (§1, §9, §10, §11)

| Check | Evidence | Status |
|---|---|---|
| Lint + schema | `genvm-lint check … --json` → ok, 0 warnings, 13 methods, 0 ctor params | L ✅ |
| Zero-argument deployment | `direct_deploy` in every fixture; S test `test_deploys_with_zero_arguments…` | D ✅ / S not run |
| Closure serialization | `test_full_cloudpickle_roundtrip…`, `test_roundtrip_also_works_when_the_module_is_pickled_by_value`, `test_closures_capture_only_plain_snapshots…` | D ✅ |
| Calldata round trip of leader result | `test_leader_result_survives_calldata_roundtrip_for_both_kinds` | D ✅ |
| Persistent type round trip | `test_every_persistent_record_type_roundtrips_through_storage_and_getters` | D ✅ |
| Real sandbox / real node errors / consensus | `tests/integration/…` (5 tests collected) | S **BLOCKED BY ENVIRONMENT** |

## D. GenVM v0.4 port and text-mode parsing (added after the Studio v0.123 change)

| Check | Evidence | Mode | Status |
|---|---|---|---|
| Schema loads on the real v0.4 runner (the failure seen on Studio) | `genvm-lint` stage `validate` ok, 13 methods | L | ✅ (live Studio **unverified**) |
| Only the sandboxed `run_nondet_default` is used | `test_only_the_sandboxed_run_nondet_default_is_used` (source guard) | D | ✅ |
| `exec_prompt` called in text mode | `test_exec_prompt_is_called_in_text_mode` | D | ✅ |
| Fences/whitespace tolerated | `test_code_fences_and_whitespace_are_tolerated`, `test_validator_accepts_a_fenced_citation_check` | D | ✅ |
| Hostile model text (prose, duplicate keys, nesting bomb, oversize, empty, `null`) is a malformed failure, not a crash | `test_unparseable_or_hostile_text_is_a_malformed_failure_not_a_crash`, `test_duplicate_*_cannot_smuggle_a_valid_last_value` | D | ✅ |
| Malformed vs unavailable stay distinct | `test_non_json_text_is_malformed_while_a_provider_error_is_unavailable` | D | ✅ |
| Strict schema version (bool rejected) | `test_validator_refuses_malformed_or_non_normalized_leader_result[schema=True/"1"]` | D | ✅ |
| Integration with mandatory fees (genlayer-test 0.30.0) | `tests/integration/test_proofmarket_studio.py` | S | **BLOCKED BY ENVIRONMENT** |
| Runner header parses (GenVM loader algorithm) to exactly `{"Depends": "py-genlayer:kzybg95x…"}`; blank line after the 2 header lines; no BOM/CRLF; one contract class | `test_08_runner_header.py` (10 tests, incl. negative controls) | D (port of loader) | ✅ (live Studio **unverified**) |

## E. Real-engine verification (`tools/real_engine`, GenVM v0.4 executor + manager + LLM module; provider scripted)

| Check | Evidence | Status |
|---|---|---|
| Contract deploys with zero args and `#get-schema` returns the schema on the real executor | `dump_schema.py` → `docs/real_engine_schema.json` | ✅ |
| Header defect is the cause (control experiment) | glued-header variant → `invalid_contract runner malformed` | ✅ |
| Leader/validator agreement and disagreement (status, citation, failure confirmation) | scenarios S1–S4, S7 | ✅ (provider scripted) |
| Failure records, bounded attempts, EXHAUSTED persisted in real storage | scenarios S6, S8, S8b | ✅ |
| Hostile content, worst-case sizes and timings in the real WASM runtime | scenarios S10, S11 | ✅ |
| Live Studio network, fees, real models, multi-validator rotation | — | **UNVERIFIED** |
