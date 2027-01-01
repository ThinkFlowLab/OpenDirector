# Issue #582 deterministic acceptance evidence

This document records deterministic, locally reproducible acceptance evidence for
[#582](https://github.com/ThinkFlowLab/OpenDirector/issues/582) and the
[#653](https://github.com/ThinkFlowLab/OpenDirector/issues/653) calibration definitions.
It is not a real-provider long-task calibration: real-provider long-task completion,
occupancy, compaction, quality and cache before/after measurements remain an open blocker for
closing #582's long-task calibration criterion and for promoting the provisional `buffer` /
`keep` values.

- Machine-readable receipt:
  [issue-582-deterministic-acceptance.json](issue-653-evidence/issue-582-deterministic-acceptance.json)
- Receipt verifier:
  `test_issue_582_deterministic_acceptance_receipt` in
  [test_compaction.py](../../tests/python/agent/test_compaction.py)
- Reproduce:
  `PYTHONPATH=packages/core/src:apps/api/src python -m pytest tests/python/agent/test_compaction.py -q`

The verifier recomputes the receipt from fixed inputs and requires equality with the committed
JSON file. It uses no network, no external model and no wall-clock or random identifiers. The
receipt records fixture outputs rather than a git revision; running the verifier binds those
outputs to the implementation content at the tested checkout.

## Deterministic fixture

Local selector scenario:

- Fixed conversation, unfinished job, generation spec and asset fingerprints; a running job,
  frozen asset reference, explicit user veto (`不要删除主分支`), synthetic provider credential
  (`token: sk-calibration-123456`), typed provider checkpoint
  (`pi` / `m1` / `model-a` / `checkpoint-0`), and a `generate_video` tool call with result
  `asset-1 ready` are present from turn 1.
- 8,000-character deterministic transcript growth per turn; every turn runs `select_context` in
  local mode with the previous persisted summary and with the provisional 200,000-token window
  parameters (`buffer=30,000`, `keep=15,000`). A parallel native-mode selection of the same
  history measures untrimmed full-history tokens without local compaction.
- The scenario stops after three turns advance a compaction checkpoint at turns 8, 12 and 16.

Fake harness scenario:

- The actual `AgentRuntimes.stream` runtime path runs the fake Pi CLI from the test suite
  (`PI_COMPACTION_CLI`) with a saved native session and fixed fingerprints.
- The fake CLI emits a Pi `compaction_start` / `compaction_end` pair and a successful reply.
- The verifier records normalized events, raw and normalized trace retention, session
  invalidation, and next-turn resume behavior.

## Parameter selection

| Parameter | Value | Source |
| --- | ---: | --- |
| Default compaction mode | off | default; local/native require explicit opt-in |
| Default effective window | 0 (unknown; fail closed) | no built-in 1M window default |
| Default requested window-known | false | requires env or selected model config window |
| Default requested `keep` / effective `keep` | 15,000 / 0 | provisional #653 value; effective 0 when window unknown |
| Default `buffer` / effective `buffer` | 15% / 0 | provisional #653 ratio; effective 0 when window unknown |
| `buffer` at 200k | 30,000 | 15% effective window |
| `keep` at 200k | 15,000 | provisional #653 value |
| Harness `autocompactBufferTokens` | 33,000 | separate harness accounting |
| Scenario mode / window / buffer / keep | local / 200,000 / 30,000 / 15,000 | accepted receipt |

The 15% / 15,000 values remain provisional starting points from #653; they are not calibrated
defaults and compaction remains off unless `OPENDIRECTOR_COMPACTION_MODE=local` or `native` is
explicitly configured. A local/native request without a known window (env or selected model
config `contextWindowTokens`) fails closed to `off` with
`failClosedReason=context_window_unknown`, reporting the requested mode separately. Rollback is
setting the mode to `off` (or removing it); existing v2/v3 summaries remain readable and off
mode keeps the legacy #581 summary format when building new summaries.

## Receipt results

| Metric | Value |
| --- | --- |
| Completion | 16/16 turns (`1.0`) in the deterministic selector loop; fake Pi harness reply completed |
| Triggered turns | 8, 12, 16 (`buffer=30,000` reached at turn 8 with 30,488 full-history tokens) |
| Local compaction count | 3 (distinct summary IDs and through-turn checkpoints) |
| Harness compaction count | 0 (local scenario); 1 (fake Pi harness scenario) |
| Total compaction count | 3 (local scenario); 1 (fake Pi harness scenario) |
| Session rebuild count | 3 (local scenario); 1 (fake Pi harness scenario) |
| Cache cost key omitted without usage | true (local and fake Pi harness events) |
| Real-provider long-task calibration | open |

Before/after occupancy and strategy metrics:

| Point | Turn | Full history tokens (occupancy of 200k) | Selected tokens (occupancy of 200k) | Strategy | Recent / summary turns | Triggered |
| --- | ---: | ---: | ---: | --- | --- | --- |
| Before trigger | 7 | 26,463 (13.23%) | 26,463 (13.23%) | full | 6 / 0 | false |
| First triggered | 8 | 30,488 (15.24%) | 15,042 (7.52%) | summary | 3 / 4 | true |
| Final | 16 | 62,689 (31.34%) | 16,042 (8.02%) | summary | 3 / 12 | true |

Quality and retention invariants (all true in the receipt):

- summary schema valid (version 3 with `basis` and mandatory ledger) with all seven required
  string sections, including `Reference Ledger`;
- asset ID and fingerprint preserved;
- explicit user veto preserved in the uncapped mandatory ledger;
- synthetic provider credential absent from summary and rendered context and substituted with
  `[REDACTED]`;
- typed provider checkpoint preserved verbatim and scoped to provider/model configuration;
- unfinished job and spec ID preserved in the mandatory ledger;
- tool intent (`generate_video`) and its result (`asset-1 ready`) preserved together;
- latest complete turn retained;
- distinct summary IDs and through-turn checkpoints across the three triggered turns;
- no empty reply placeholder rendered.

Fake Pi harness receipt:

| Check | Value |
| --- | --- |
| Reply completed | true |
| Normalized event types | `compaction`, `session.rebuild`, `compaction` |
| Normalized / local / total compactions | 1 / 0 / 1 |
| Session rebuild count | 1 |
| Raw trace compaction records | 2 |
| Normalized trace compaction records | 2 |
| Normalized trace rebuild records | 1 |
| Cache cost omitted without usage | true |
| Native session invalidated | true |
| Next-turn resume returns no session | true |

## Review-fix regressions in the same suite

- Threshold and counting semantics use the retained post-compaction input; a compaction is
  counted only when the checkpoint boundary advances. Incremental continuation tests verify
  below-threshold pending turns remain verbatim with no events, and each trigger produces a
  distinct advancing checkpoint.
- Credentials in user, assistant, tool, decision, reference, checkpoint and failure-error input
  are redacted before summaries, events, rendered retained/current context, persisted summaries
  and provider requests, including legacy off-mode tombstone lines and mandatory reference
  ledger entries; only typed provider checkpoints with safe scoped identifiers are preserved.
  Normalized harness `compaction`/`session.rebuild` event reason, error and evidence fields are
  recursively redacted before timing/trace output. Negative tests verify synthetic credentials
  never reach summaries, normalized traces or provider requests.
- Mandatory facts live in a separate uncapped ledger (`references`, `referenceLines`, `vetoes`,
  `unfinishedJobs`, `tombstones`, `providerCheckpoints`) and are never truncated mid-entry.
  Tight summary budgets fail before counting with `SummaryBudgetError` and no successful
  compaction event; compressed summaries retain every mandatory line, and a budget that cannot
  fit the mandatory ledger raises `ContextBudgetError` before dispatch instead of dropping the
  summary and dispatches nothing without those facts. High-cardinality veto/reference/job tests
  cover whole-line preservation and the fail-closed tight-budget path.
- A summary build or validation failure, API summary write failure, or rejected summary
  preserves the mandatory ledger for prior turns and for omitted turns not yet covered by a
  prior checkpoint; an older user veto outside retained turns remains in rendered context as a
  mandatory summary ledger with no rolling summary checkpoint. A first-compaction build failure
  without a prior checkpoint keeps the omitted-turn mandatory ledger, including turns dropped
  later while shrinking recent context, and raises `ContextBudgetError` before dispatch when the
  fit budget cannot hold it. Tight-budget failure stats preserve distinct summary-ledger and
  current layers and include fallback ledger tombstones. Regression tests cover the selector
  build-failure/validation-failure paths (including a first build with no prior and shrinking
  drops) and the API write-failure/rejection paths, including no persisted summary write and no
  local compaction count on rollback.
- Native sessions below the local threshold are reused without rebuild; local mode recomputes
  effective window, output reserve, buffer and keep from the selected model configuration and
  switches behavior when the model changes.
- A failed summary write preserves non-summary rebuild causes (for example asset deletion and
  change tombstones) while removing only the summary rebuild cause.
- Calibration provider mode requires a dependent 12-step long task with objective completion,
  audit-line and word-count checks plus three paired no-compaction baseline runs; marker-only
  replies, missing baseline runs, baseline compaction, variable drift and quality failures are
  rejected. Unknown context windows and missing output reserves fail closed in preflight
  (`context_window_unknown`, `output_reserve_unknown`). Validation recomputes objective
  per-turn evidence (completion, marker, exact audit line, word/character counts and quality
  checks) from each turn's recorded `replyText`, recomputes usage totals and compaction counts
  from recorded turns/events, and recomputes each run's cost from verified per-turn usage and
  frozen pricing; contradictory self-reported flags, tampered or all-zero costs, and alternate
  raw-trace payload keys (for example `raw_trace`) are rejected. Provider receipts include the
  synthetic calibration reply text for this independent recomputation and remain local evidence
  rather than committed raw-trace artifacts. Provider mode requires an explicit `--raw-out`
  local file for the full receipt; stdout emits only a sanitized summary with every `replyText`
  removed, the raw receipt's validation moved to `rawValidation`, plus `export.kind=sanitized`
  and the raw receipt's `rawReceiptSha256`. The sanitized summary is deliberately rejected by
  `--validate`; validate the local raw receipt instead.
- Default mode is `off` and unknown modes fail closed to `off`; off emits no local compaction
  events while still reading and updating prior summaries in the legacy #581 format. In off mode
  an existing summary keeps its prior unfinished-job snapshot line and ignores newly running
  snapshot jobs, preserving legacy #581 summary behavior.
- Legacy version 1 and version 2 summaries remain readable; new local/native summaries use
  version 3 with `basis`, the seven sections and the mandatory ledger. Turning mode back to
  `off` keeps existing summaries readable and valid.
- Local compaction summaries exclude cancelled message content and cancelled jobs; an API
  integration test deletes an injected memory record and verifies local compaction does not
  reintroduce the deleted memory text into summary, replayed context, or persisted conversation.
- Off-mode summary failure, API summary write failure or rejection, and budget-dropped summaries
  emit no local compaction or failure events; API write failures keep the legacy #581 rebuild
  flag and context, and budget-dropped summaries keep the legacy `rebuild` value.
- Local summaries exclude cancelled message content and cancelled/non-active snapshot jobs while
  preserving running/queued jobs and their spec IDs.
- Provider, model, and model-config changes invalidate native session reuse and trigger local
  fallback behavior without losing conversation; the native selection surface includes runtime
  configuration and model-selection digests, changes when the runtime model/thinking selection
  changes, and an API runtime model switch does not resume a prior native session.
- `cacheCost` is omitted from `compaction` and `session.rebuild` events when no usage exists;
  verified directly and through the fake Pi runtime trace.
- Initial local summary failure rolls back `rebuild`, `summaryRef`, strategy to
  `shrunk_recent` / `current_only` fallback, and `compaction.triggered=false`, while keeping the
  omitted-turn note.
- Pi stray or duplicate `compaction_end` records without an open start are not counted.
- Deepseek updates dedupe repeated identical events but count distinct compactions using event
  identity or time/counter fields, retaining evidence fields.
- API summary rejection (`phase='rejected'`) does not persist a summary or write to storage,
  records the readable failure event (`counted: false`), rolls back timing/trace compaction
  claims, preserves the native session, and leaves saved conversation messages intact.
- When summary persistence fails and rolls back, the recorded context fingerprint and the saved
  native session fingerprint match the post-rollback messages, `context_summary` and the saved
  `summaryDigest` use only the post-rollback omitted-turn note, resuming a prior native session
  does not dispatch the rejected summary, `totalBytes` reflects rolled-back bytes, the failed
  compaction event is recorded with `counted: false`, `localCompactionCount` remains `0`,
  `sessionRebuildCount` remains `0`, and the run reports no native rebuild. The existing
  synchronous summary rollback also restores `shrunk_recent` / `current_only` selection with the
  omitted-turn note and `compaction.triggered=false`.
- Antigravity `compact` / `compaction` events are accepted by the native event filter and follow
  the runtime path into normalized compaction/session-rebuild records, trace output, dedupe and
  session invalidation.

## Validation commands and results

Provenance: the 443-test Python run, full `npm test`, `check:i18n`, `lint-imports` and
`npm run build` below were recorded on an earlier branch commit (`1d1447dfa`, which is not an
ancestor of the final head; subsequent review-fix commits changed default-window handling and
added coverage, so the final-head validation is the focused run recorded in the PR body).
The 124-test focused run was recorded on review-fix head `9b6aad4a7f0ecd59f2505ef98e81347b6f117a55`.
Contract-regeneration commit `cbab2200813e17c04b95ca200771ad04133ad275` was verified with
`scripts/generate_contracts.py --check` (`Creation contracts verified`) and
`tests/python/core/test_creation_contracts.py::test_generated_schemas_are_current_and_distinguish_defaults`
(`1 passed`). This documentation-only follow-up does not change code or contracts.

```bash
PYTHONPATH=packages/core/src:apps/api/src:tests/support:tests/python/agent \
  python -P -m pytest \
  tests/python/agent/test_compaction.py tests/python/agent/test_context_selector.py \
  tests/python/agent/test_native_runtime.py tests/python/providers/test_model_gateway.py \
  tests/python/agent/test_assistant_conversations.py tests/python/agent/test_memory_safety_gates.py \
  tests/test_assistant_queued_context.py tests/python/agent/test_conversation_storage_v3.py \
  tests/python/agent/test_bench_compaction_calibration.py \
  tests/python/providers/test_model_configs.py -m cpu -q --tb=short
# on 1d1447dfa: 443 passed, 10 skipped in 598.14s
# on 9b6aad4a7 focused suite: 124 passed in 93.31s

PYTHONPATH=packages/core/src:apps/api/src \
  python -P scripts/bench_compaction_calibration.py \
  --mode deterministic --raw-out /tmp/compaction-calibration.json
# exit 0; validation.valid=true; determinism.runs=3, byteIdentical=true; worktreeDirty=false

npm test
# on 1d1447dfa: 797 passed, 0 failed

npm run check:i18n
# on 1d1447dfa: 5352 keys, 0 problem(s), 169 Chinese source lines (baseline 170)

PYTHONPATH=packages/core/src:apps/api/src lint-imports
# on 1d1447dfa: Contracts: 5 kept, 0 broken.

npm run build
# on 1d1447dfa: succeeded (tsc --noEmit + vite build)

python scripts/generate_contracts.py --check
# on cbab22008: Creation contracts verified

PYTHONPATH=packages/core/src:apps/api/src:tests/support:tests/python/agent \
  python -m pytest \
  tests/python/core/test_creation_contracts.py::test_generated_schemas_are_current_and_distinguish_defaults -q
# on cbab22008: 1 passed in 5.58s
```

The worktree linked the repository's installed `node_modules` while running the broader suite so
the bundled runtime dependency checks exercised the same path as an installed checkout.
Material gap: this evidence uses deterministic local selection and a fake Pi harness only. It
does not measure a real provider/model on a long task, does not validate real LLM task
completion or result quality, and does not close the #653/#582 long-task calibration blocker.
