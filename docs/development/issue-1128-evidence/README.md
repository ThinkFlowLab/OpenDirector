# Codex capacity failure regression

These artifacts exercise issue #1128 after merging main
`def6a9000da88ecd41d081ab12c54ad08672e73f` into PR #1461.
They use an isolated temporary project and a Python subprocess standing in
for Codex. No provider request or paid generation was made. The displayed
CLI-default model name is metadata, not evidence of a model call.

## Reproduction

1. Start the normal API with `create_app(LocalProjects(temporary_root))`.
   In the isolated test process, replace `native.executable` with the
   Python executable and `native.command` with that executable plus the
   fixture script below. Start Vite against this API.
2. Create a unique project, open its canvas, open the assistant and select
   Codex. The browser fixture supplies a ready Codex status and a local
   model list; it does not replace assistant requests or responses.
3. Send a request. For the English case, emit both events below. For the
   Chinese case, emit only the first event. Both subprocesses exit with
   code 1 after writing `HTTP 503 private-fixture-diagnostic` to stderr.
4. Wait for the interrupted reply, reload the page, and read the persisted
   conversation. Check `agent_cli_model_busy`, `exitCode=1`, and the
   absence of an active turn. Capture the full application after reload.

```python
import json
import sys

prompt = sys.stdin.read()
message = 'Selected model is at capacity. Please try a different model.'
print(json.dumps({'type': 'error', 'message': message}), flush=True)
if 'error-only' not in prompt:
    print(json.dumps({'type': 'turn.failed', 'error': {'message': message}}), flush=True)
print('HTTP 503 private-fixture-diagnostic', file=sys.stderr, flush=True)
sys.exit(1)
```

The browser uses the bundled Noto CJK font because the Linux runner has no
system CJK font. This affects the capture only. See `receipts.json` for the
two actual API replies read after reload.

![Terminal failure in the English assistant after reload](terminal-en-US.png)

![Error-only abnormal exit in the Chinese assistant after reload](error-only-zh-CN.png)

## Previous failure and checks

Running the two capacity regressions with main's `native.py` and
`codex_failures.py` fails: terminal failure reports
`agent_cli_turn_failed`; error-only exit reports `agent_cli_exit`.
The same cases pass with the resolved implementation. Subprocess regressions
also cover terminal failures with inherited stdout or stderr pipes and
propagation of a process-cleanup error. Both exit waiting and stderr
draining are bounded; the test explicitly cleans the inherited child
after verifying completion because shared process-tree termination is
outside this change. Main's credential,
configuration and model classification, trace redaction, process cleanup,
and translated reload behavior are retained.

Local checks on the resolved source:

- Focused native-runtime and localization tests: 87 passed; one Windows
  media-launcher test skipped on Linux; 51 tests deselected.
- `tests/web/agent/assistantActivity.test.ts`: 34 passed.
- Production build, i18n, browser locale and browser manifest checks passed.
- The full application reproduction above passed for both paths/locales.
- The existing assistant-activity reply-rendering section passed,
  including capacity and Pi compaction failures in both languages.
- The full assistant-activity script fails at its unchanged keyboard
  option assertion: `duration3` instead of `duration1` at line 82. Main's
  original script reproduces this failure against the same unchanged
  question components. The full suite is not reported as passing; no
  assertion or CI selection was weakened.

Release checks on the outgoing commit and native Windows behavior remain
for CI. Real provider overload was not exercised.
