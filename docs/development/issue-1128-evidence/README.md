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

## Release-check follow-up: reference recovery / Release 检查后续：引用恢复

PR #1461 also exposed an unrelated canvas recovery defect in
`home_creation.mjs`: a new image reference was committed, but reloading before
its acknowledgement compared a local preview fingerprint and omitted default
binding with the server projection and raised a false conflict.

PR #1461 的 `home_creation.mjs` 同时暴露了画布恢复缺陷：新图片引用已提交，
但在回执到达前刷新，预览指纹和默认绑定的表示差异被误判为内容冲突。

The updated browser journey withholds an **applied** reference-batch receipt
inside application fetch, reloads, and checks the original text asset, active
follow-current reference, prompt token and persisted edge. The recording runs
that same text-write recovery helper, from home through retry and reload, with
the real isolated creation API and synthetic model catalog. No model generation
is requested. Chromium 156 and the bundled CJK font were used for capture.

更新后的浏览器旅程在应用 fetch 中暂停已应用的引用批次回执，刷新后核对原文字资产、
有效的跟随引用、提示词标记和持久化连线。录屏运行相同的文字写入恢复辅助流程，
包含首页、重试和刷新；使用真实隔离创建 API 和测试模型目录，不调用生成服务。
截图及录屏使用 Chromium 156，并加载仓库内的中文字体。

![Reference retained after reload without a false conflict](reference-recovery.png)

[Silent recovery recording / 无声恢复录屏](reference-recovery.mp4)

The draft-recovery regression fails against the previous `canvasRebase.ts` and
passes with the fix. Negative controls retain conflicts for changed source or
reference IDs, subject source roles, prompts, locks, pinned fingerprints and edge bindings. The Python
save/delete regression separately pauses the actual write boundary and rejects
a removed save lock; it changes test coordination, not production behavior.

草稿恢复回归用例在旧 `canvasRebase.ts` 上失败，在修复后通过。反例仍保护来源、
引用 ID、主体来源槽位、提示词、锁、固定指纹和连线绑定变化。Python 保存/删除测试另行暂停真实
写入边界，并验证移除保存锁时失败；该部分只修改测试协调，不改变产品行为。

## Drag-reference follow-up / 拖线引用补充

The latest review reproduced a second representation difference: a dragged
reference omits `intent` and keeps `sourceHandle: "out"` / `targetHandle: "in"`,
while the server returns explicit `generation_input` without those handles.
Recovery now compares the default intent and excludes presentation handles for
generation references only. Endpoint, binding, assembly-slot and other-intent
changes still conflict. This canvas fix remains an explicitly scoped Release
follow-up outside the original Codex capacity issue.

最新评审复现了拖线入口的另一种表示差异：本地省略 `intent` 并保存 in/out 连接点，
服务端明确返回 `generation_input`，不带连接点。恢复比较现在统一默认用途，
并仅忽略生成引用的展示连接点。来源、目标、绑定、装配槽位和其他用途的变化仍会冲突。
画布修复属于已明确说明的 Release 后续范围，不属于最初的 Codex 容量问题。

The new capture uses the same isolated real API, Chromium 156 and synthetic
model catalog. Starting from Home, it recovers a lost text-write response,
creates an image node, separates the nodes through `canvas.move` for a clear
drag target, drags from the text reference port, withholds the applied
reference receipt and reloads. The regression checks the serialized local
edge shape before reload, the original text bytes and persisted reference
after reload, one visible edge, saved status and no conflict dialog. It does
not generate an image or call a model. The screenshot shows the connected text
reference card below the empty image node after reload.

新增录屏使用相同的隔离真实 API、Chromium 156 和测试模型目录。从首页恢复文字写入回执
丢失后，创建图片节点，通过 `canvas.move` 分开放置节点，再从文本连接点拖线，
暂停已应用的引用回执并刷新。回归用例核对
刷新前的草稿连线结构，以及刷新后的原文字内容、持久化引用、单条可见连线、已保存状态
和无冲突弹窗。未生成图片或调用模型；截图展示刷新后空图片节点下方保留的文本引用卡。

![Dragged reference retained after reload](drag-reference-recovery.png)

[Silent drag recovery recording / 无声拖线恢复录屏](drag-reference-recovery.mp4)

The direct dragged-edge regression fails before this follow-up, with a
`video_references` conflict, and passes afterward. Draft serialization coverage
also exercises both picker and drag shapes. The earlier picker recording is
retained separately. Initial capture and full-journey attempts hit overlapping
nodes or a moving magnetic port; the fixture now separates the nodes before
the gesture. Those failed attempts are not passing evidence.

直接拖线回归在补充修复前产生 `video_references` 冲突，修复后通过。草稿序列化测试
同时覆盖选择器和拖线结构，原选择器录屏另行保留。初始录制和完整流程尝试受到节点
重叠或磁吸连接点移动影响，夹具现已在拖线前分开放置节点；失败尝试不作为通过证据。
