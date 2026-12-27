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
  `PYTHONPATH=packages/core/src:apps/api/src /home/ubuntu/projects/OpenDirector/.venv/bin/python -m pytest tests/python/agent/test_compaction.py -q`

The verifier recomputes the receipt from fixed inputs and requires equality with the committed
JSON file. It uses no network, no external model and no wall-clock or random identifiers. The
receipt records fixture outputs rather than a git revision; running the verifier binds those
outputs to the implementation content at the tested checkout.

## Deterministic fixture

Local selector scenario:

- Fixed conversation, unfinished job, generation spec and asset fingerprints; a running job,
  frozen asset reference, explicit user veto (`不要删除主分支`), provider token
  (`sk-abcdef123456`), and a `generate_video` tool call with result `asset-1 ready` are present
  from turn 1.
- 20 turns of deterministic transcript growth; every turn runs `select_context` in local mode
  with the previous persisted summary and with provisional 200k-window parameters. A parallel
  native-mode selection of the same history measures untrimmed full-history tokens without local
  compaction.
- The scenario stops after three turns reach the `buffer` trigger.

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
| Default effective window | 1,000,000 | defaults |
| Default `buffer` at 1M | 150,000 | 15% effective window |
| Default `keep` | 15,000 | provisional #653 value |
| `buffer` at 200k | 30,000 | 15% effective window |
| `keep` at 200k | 15,000 | provisional #653 value |
| Harness `autocompactBufferTokens` | 33,000 | separate harness accounting |
| Scenario mode / window / buffer / keep | local / 200,000 / 30,000 / 15,000 | accepted receipt |

The 15% / 15,000 values remain provisional starting points from #653; they are not calibrated
defaults and compaction remains off unless `OPENDIRECTOR_COMPACTION_MODE=local` or `native` is
explicitly configured. Rollback is setting the mode to `off` (or removing it); existing summaries
remain readable and the selector keeps the legacy #581 summary format when off.

## Receipt results

| Metric | Value |
| --- | --- |
| Completion | 20/20 turns (`1.0`) in the deterministic selector loop; fake Pi harness reply completed |
| Triggered turns | 18, 19, 20 (threshold 30,000 reached at turn 18 with 31,366 full-history tokens) |
| Local compaction count | 3 |
| Harness compaction count | 0 (local scenario); 1 (fake Pi harness scenario) |
| Total compaction count | 3 (local scenario); 1 (fake Pi harness scenario) |
| Session rebuild count | 3 (local scenario); 1 (fake Pi harness scenario) |
| Cache cost key omitted without usage | true (local and fake Pi harness events) |
| Real-provider long-task calibration | open |

Before/after occupancy and strategy metrics:

| Point | Turn | Full history tokens (occupancy of 200k) | Selected tokens (occupancy of 200k) | Strategy | Recent / summary turns | Triggered |
| --- | ---: | ---: | ---: | --- | --- | --- |
| Before trigger | 17 | 29,590 (14.79%) | 9,980 (4.99%) | summary | 4 / 12 | false |
| First triggered | 18 | 31,366 (15.68%) | 11,755 (5.88%) | summary | 5 / 12 | true |
| Final | 20 | 34,916 (17.46%) | 15,305 (7.65%) | summary | 7 / 12 | true |

Quality and retention invariants (all true in the receipt):

- summary schema valid (version 2 with `basis`) with all seven required string sections, including `Reference Ledger`;
- asset ID and fingerprint preserved;
- explicit user veto preserved;
- provider token preserved;
- unfinished job and spec ID preserved;
- tool intent (`generate_video`) and its result (`asset-1 ready`) preserved together;
- latest complete turn retained;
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

- Default mode is `off` and unknown modes fail closed to `off`; off emits no local compaction
  events while still reading and updating prior summaries in the legacy #581 format. In off mode
  an existing summary keeps its prior unfinished-job snapshot line and ignores newly running
  snapshot jobs, preserving legacy #581 summary behavior.
- Legacy version 1 summaries with the original six sections remain readable; new summaries use
  version 2 with `basis` and the seven sections including `Reference Ledger`. Turning mode back
  to `off` after local compaction keeps the existing version 2 summary readable and valid.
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

```bash
PYTHONPATH=packages/core/src:apps/api/src:tests/support:tests/python/agent \
  /home/ubuntu/projects/OpenDirector/.venv/bin/python -P -m pytest \
  tests/python/agent/test_compaction.py tests/python/agent/test_context_selector.py \
  tests/python/agent/test_native_runtime.py tests/python/providers/test_model_gateway.py \
  tests/python/agent/test_assistant_conversations.py tests/python/agent/test_memory_safety_gates.py \
  tests/test_assistant_queued_context.py tests/python/agent/test_conversation_storage_v3.py \
  tests/python/agent/test_bench_compaction_calibration.py -m cpu -q --tb=short
# 373 passed, 10 skipped

PYTHONPATH=packages/core/src:apps/api/src \
  /home/ubuntu/projects/OpenDirector/.venv/bin/python -P scripts/bench_compaction_calibration.py \
  --mode deterministic --raw-out /tmp/compaction-calibration.json
# exit 0; validation.valid=true; determinism.runs=3, byteIdentical=true; codeSha=8611cc38b2941c4ddddda3b697358e57870a3291, worktreeDirty=false

npm test
# 797 passed, 0 failed

npm run check:i18n
# 5352 keys, 0 problem(s), 169 Chinese source lines (baseline 170)

npm run build
# succeeded (tsc --noEmit + vite build)
```

The worktree linked the repository's installed `node_modules` while running the broader suite so
the bundled runtime dependency checks exercised the same path as an installed checkout.

Material gap: this evidence uses deterministic local selection and a fake Pi harness only. It
does not measure a real provider/model on a long task, does not validate real LLM task
completion or result quality, and does not close the #653/#582 long-task calibration blocker.
