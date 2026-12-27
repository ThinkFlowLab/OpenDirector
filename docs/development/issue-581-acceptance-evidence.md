# Issue #581 deterministic context-selector acceptance evidence

This document records deterministic, locally reproducible acceptance evidence for the
[#581](https://github.com/ThinkFlowLab/OpenDirector/issues/581) context selector and the
[#579](https://github.com/ThinkFlowLab/OpenDirector/issues/579) P1-2 queued/cancelled context
behavior. It is not a real-provider model-quality evaluation.

- Machine-readable receipt: [issue-581-acceptance.json](issue-581-acceptance.json)
- Receipt verifier: `test_issue_581_context_selector_acceptance_receipt` in
  [test_context_selector.py](../../tests/python/agent/test_context_selector.py)
- Receipt producer: [check_context_selector_acceptance.py](../../scripts/check_context_selector_acceptance.py)
- Reproduce:
  `PYTHONPATH=packages/core/src:apps/api/src python scripts/check_context_selector_acceptance.py --receipt /tmp/issue-581-acceptance.json`

The verifier recomputes every scenario from fixed inputs through `select_context` and requires
equality with the committed JSON. No network, model or wall-clock identifier is used.

## Deterministic fixture

- Fixed conversation ID `00000000-0000-4000-8000-000000000581`.
- 200 completed user turns plus one complete assistant reply each, followed by the current
  user request `what did the last call return?`.
- Fixed tool receipts on turns 197, 198 and 199 with 2,000-character results; turns 197 and 198
  are failed calls, turn 199 is complete.
- Empty project state with `eventCursor=7`, empty assets, `runtime=deepseek`, preferences
  `agent=model-a`.
- Budgets 15,000, 3,500, 3,400 and 2,800 bytes, each with zero memory reserve.

## Receipt results

| Budget | Strategy | Degradation | Bytes / limit | Retained turns | Summary / omitted turns | Retained user IDs |
| ---: | --- | --- | ---: | ---: | ---: | --- |
| 15,000 | `summary` | none | 5,428 / 15,000 | 4 | 196 / 196 | `user-196`..`user-199` |
| 3,500 | `folded_tools` | `folded_tools` | 3,480 / 3,500 | 4 | 196 / 196 | `user-196`..`user-199` |
| 3,400 | `shrunk_recent` | `folded_tools`, `shrunk_recent` | 3,369 / 3,400 | 3 | 197 / 197 | `user-197`..`user-199` |
| 2,800 | `compressed_summary` | `folded_tools`, `shrunk_recent`, `compressed_summary` | 1,926 / 2,800 | 0 | 200 / 200 | none |

All scenarios remain within budget (`bytes + reserve <= limit`), preserve the current request,
keep the summary reference on the covered turn boundary, and produce stable message digests.
The fixed history digest is
`sha256:f377616dc175a139be775bc8ae72e7d9e140747f9716d88ac14ed25b13c4a42c`.

The selector tests also cover `queued`, `cancelled` and `streaming` messages staying out of the
window, `interrupted`/`stopped` status rendering, frozen asset references and tombstones,
summary persistence and revalidation, and task-input tombstones. API-level queued/cancelled
request assertions live in [test_assistant_queued_context.py](../../tests/test_assistant_queued_context.py).

## Browser evidence

The library deletion flow is user-visible for assets referenced by a chat conversation: the
conversation reference is reported in delete-preview usage but does not block permanent deletion,
and the chat reference becomes a tombstone on the next turn.

Recorded flow (isolated `creation_server.py --assistant-fixture` and Vite, en-US):

1. Open a project in the agent workspace and create `chat-only-reference.md`.
2. Attach that asset as a conversation reference and send a message.
3. Switch to the canvas workspace, open **Asset list**, select the asset, choose **Delete
   selected (1)**, confirm permanent deletion, close the list, and reload.
4. The asset is absent after reload, while the persisted chat message still carries its frozen
   reference; selector tests cover next-turn tombstone rendering.

Video: [asset-reference-delete.webm](issue-581-evidence/asset-reference-delete.webm)

Input states: [01-chat-reference.png](issue-581-evidence/01-chat-reference.png) and
[03-delete-confirm.png](issue-581-evidence/03-delete-confirm.png).

The browser script asserts the isolated fixture health, the chat reference, absence of a
blocking dependency list, successful permanent deletion, asset absence after reload, and the
persisted frozen chat reference after reload.

## Validation commands and results

```bash
PYTHONPATH=packages/core/src:apps/api/src /home/ubuntu/projects/OpenDirector/.venv/bin/python -m pytest \
  tests/python/agent/test_context_selector.py \
  tests/test_assistant_queued_context.py \
  tests/python/agent/test_assistant_conversations.py \
  tests/python/agent/test_conversation_storage_v3.py \
  tests/python/agent/test_memory_safety_gates.py -m cpu -q
npm test
npm run check:i18n
npm run build
```

Results are recorded in the PR validation section after the final head run.

Material gap: deterministic selector scenarios do not call a real model provider and do not
measure real-model answer quality or tokenizer usage. Real-provider calibration remains in
Phase 4/#579 D3 scope and is not claimed here.
