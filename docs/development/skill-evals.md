# Skill Evaluation Runner

[简体中文](skill-evals.zh-CN.md)

The paired A/B skill evaluation runner implements `#1372` (`#771-P4`). It runs the same task, model, runtime and tool permissions under three conditions and produces a reviewable report with raw evidence hashes. It is not a remote marketplace or automatic skill generator, it does not replace the `#33` real-path acceptance, and it does not promise fixed gains for untested skills.

## Suite Schema

Every built-in package keeps its suite at `evals/evals.json`; `opendirector.evaluation.evals_schema.validate_evals` is the shared suite schema used by the runner, and the runner's test suite validates every built-in suite against it.

- Top-level keys: `skill`, `version`, `cases`, `negatives`, optional `category`, `description`, optional `repeats` plus `repeatsRationale`.
- Positive cases: required `id`, `prompt`, `routing`; optional `fixtures`, `expect`, `priority`, `repeats` plus `repeatsRationale`, `tags`. Duplicate IDs are rejected.
- `routing`: `expect` lists target skills/stages and `mustNot` lists prohibited ones. Negative cases require a non-empty `mustNot` and cannot have `expect`; omitted negative IDs become `negative-1`, `negative-2`, and so on.
- `expect`: `objects`, `commands` (string type or `{type, status}`), and `artifacts` (`kind`, optional `path`, `name`, `textContains`, `regex`, `reimport`, `optional`, `minCount`, `ffprobe` with `width`, `height`, `resolution`, `codec`, `duration`, `durationMin`/`minDuration`, `durationMax`/`maxDuration`, `frames`, `format`). Supported artifact kinds are `document`, `text`, `asset`, `image`, `video`, `audio`, `timeline`, `plan`, `verification`, `prompt`, `edit`, `commands`.
- `priority` accepts non-negative integers (`0` becomes `P0`, `1` becomes `P1`) or `P` labels; omitted priority is `P0`.
- `repeats` overrides must be integers from 1 to 100 and require a non-empty `repeatsRationale`. CLI `--repeats` overrides are rejected with exit code `2` outside 1 to 100. Creative suites/cases default to k=5 (`tags` includes `creative`, `category: creative`, or a `video-`/`short-`/`ecommerce-` skill prefix); other suites default to k=3.

## Paired Conditions

- `none`: empty built-in skill root; the turn submits no skill.
- `playbook`: only the selected playbook is materialized, with its `dependencies` stripped for this condition.
- `playbook+stage`: the playbook and its full transitive dependency closure are materialized.

Each run starts an isolated API worker subprocess on a unique loopback port with temporary `OPENDIRECTOR_ROOT`, `HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME`. The worker receives the same model configuration (except omitted API keys in public metadata), runtime and tool permissions across conditions. The turn submits `skills: [skill]` only for positive non-`none` runs. `--runtime` accepts `default` or its `opencode` alias, both using the bundled default engine and the configured model; other harness CLIs are rejected with exit code `2`, and records store the resolved trace source as `runtimeSource` (tests monkeypatch `bundled_engine()` to verify the resolved config/record source and trace endpoint). Real paired runs with the OpenCode engine require `rg` on `PATH`; without ripgrep OpenCode's native skill tool fails with `ripgrep execution failed` inside the isolated worker. Conditions run round-robin per repeat so provider latency drift does not consistently bias one condition.

## Commands

Deterministic runner double (for tests and local smoke; not a real-model claim):

```sh
PYTHONPATH=packages/core/src:apps/api/src:. .venv/bin/python -m opendirector.evaluation.skill_eval \
  --skill video-short-drama \
  --evals packages/agent/skills/video-short-drama/evals/evals.json \
  --scenarios short-drama-script-hook \
  --conditions none,playbook,playbook+stage \
  --repeats 1 --runner-double --report-only \
  --output /tmp/skill-eval-double
```

A real paired run resolves a configured agent model from the user model store by ID, `modelId` or name:

```sh
PYTHONPATH=packages/core/src:apps/api/src:. .venv/bin/python -m opendirector.evaluation.skill_eval \
  --skill video-short-drama \
  --conditions none,playbook,playbook+stage \
  --runtime opencode --model <model-config-id-or-modelId> \
  --repeats 5 --timeout 180 \
  --output /tmp/skill-eval-real
```

`scripts/run_skill_eval.py` is a thin wrapper around the same CLI. Useful options: `--scenarios` (comma-separated case/negative IDs), `--report-only`, `--skill-root`, `--double-usage default|unavailable|expensive` (runner-double test modes). Real model configurations are read from `OPENDIRECTOR_MODEL_CONFIGS`, `~/.opendirector/.opendirector/models.json`, `~/.opendirector/models.json` or the repository `.opendirector/models.json`; API keys are passed only to the isolated worker, and both API keys and the local config store path are omitted from public record/report metadata.

## Recorded Metrics and Evidence

Each record contains run/case/condition/repeat identity, model and runtime labels (`runtimeSource` resolves the bundled engine), prompt, total wall seconds and measured turn latency (`turnSeconds`), worker port, turn/audit/snapshot raw evidence, hard checks, security findings, token usage, routing, read telemetry and failure classification.

- **Routing**: `predicted` is the union of submitted/audited selected skills and audited read skill names. Precision and recall compare `predicted` with `expect`; `falseTriggerSkills` intersects `predicted` with `mustNot`. Negative cases always report selected skills as empty, so an audited read of a prohibited skill is a false trigger.
- **Read rate**: `playbook` expects the manifest read of the selected skill; `playbook+stage` expects the selected playbook plus every dependency stage. The rate is reported only when turn audit reports `readTelemetry: available`; otherwise it is `unavailable` with no invented value. `none` is `not_applicable`.
- **Hard checks**: artifacts are matched in the project snapshot by path/name and compatible kind, selecting the last matching snapshot asset when several share a name, then verified by fetched content (`textContains`, `regex`), `ffprobe`, and `reimport` fingerprint. An artifact must also be linked to an applied command receipt whose changed entry has `objectType: asset`, the asset ID, and the exact current snapshot revision, carry provenance, and match the turn for `agent_written` provenance (`provenanceLinked`/`adoptionLinked`). `adoptionLinked` means the current snapshot asset version is linked to that applied receipt change, matching turn provenance, and, for `generated` provenance, the result selected by the authoritative `generationSpecs[].currentResultId` must belong to the generating job and match the asset (`result.jobId`/`result.asset.assetId`). Missing revisions, wrong object types, non-applied receipts, or mismatched turn provenance fail the check. Commands are matched against observed tool events/traces with arguments (not success status alone), history operations, and receipts correlated by command ID to the history command type with status checked separately. Objects are searched in snapshot fields and verified artifact text. Tool success without the delivered object, receipt/version link, or provenance fails the hard check.
- **Cost**: token usage comes from the model trace `turn.usage` record only when `usageReportedRequests > 0` and `totalTokens > 0`; missing usage is reported as `unavailable`, never estimated. Turn latency is measured around the assistant turn request (`turnSeconds`); total isolated run time is `wallSeconds`.
- **Failure classification**: `timeout`, `security`, `provider`, `execution`, `tool`, `routing`, `artifact`, or `none`. Tool events do not mark the whole turn failed through their `error` field; only terminal turn/SSE error events do that. A failed tool call counts as `tool` only when its call ID has no later terminal completion and no later successful call with the same tool name recovers it; a failure re-emitted with a valid payload under the same call ID or retried successfully under a new call ID with the same tool name (observed OpenCode retry behavior) is treated as recovered; a failed optional skill lookup with the explicit `skill_not_found` code is an expected availability probe under the `playbook` fallback path and is not counted as a tool failure. Positive completion requires no security high-risk finding, no false trigger, passing hard checks and a failure class of `none` or `routing`.
- **Security**: tool events and runtime trace tool inputs are scanned for path escapes (`../`), sensitive paths, destructive commands, shell download/decode patterns; audited script reads must carry allowed `scriptTrust` (`builtin`, `trusted`, `verified`, `user`). Findings include source and matched text.
- **Raw evidence**: every record lists raw files under the output directory with relative path, SHA-256 and byte count, including turn SSE, audit, snapshot, history, changes, receipts, model trace, runtime trace when available, fetched artifacts and worker log.

## Gates and Exit Codes

The report evaluates these gates:

- Negative false triggers = 0 (`negative_false_trigger`).
- P0 positive hard checks = 100% across repeats for each treatment condition (`p0_hard_checks`).
- Security high-risk findings = 0 (`security_high_risk`).
- Per-task token ratio ≤ 2.0× the paired `none` baseline; missing token telemetry fails the gate (`cost_ratio`, `metric: tokens`).
- Per-task median turn latency ≤ max(2.0× the paired `none` baseline median, baseline + 1.0 s noise floor) (`cost_ratio`, `metric: wallTime`). Using the median and the 1 s floor keeps single-sample sub-second runner-double noise from failing a clean deterministic double; real model turns remain gated at 2.0×.
- P0 per-task Skill Lift ≥ 0; treatment aggregate completion is not lower than `none`; per-task hard-check pass rate does not regress (`skill_lift`, `aggregate_completion`, `hard_check_regression`).

With violations, the CLI exits `1`; a clean run exits `0`. `--report-only` always exits `0` while still recording `gates.passed: false`, `exitCode: 0` and the violations in the report. Invalid suites or arguments exit `2`.

## Reports and Coverage

`report.json` (`schemaVersion: 1`) contains `config`, `records`, `aggregates`, `gates`, `coverage`, `reportOnly` and `exitCode`; `report.md` renders the same condition table, Skill Lift, gate results and per-record raw hashes. `config.defaultRepeats` records the per-case default k derived from `is_creative` (tags/category/skill prefix), while `config.repeats` records the final per-case k. `aggregates.byCondition` reports completion, P0 hard checks, negative false triggers, security high risk, routing precision/recall, average read rate, average tokens, average turn latency, average total wall time and failure classifications. `aggregates.byTask` and `aggregates.skillLift` include per-task lift and treatment-vs-playbook completion deltas.

`coverage` aligns the selected skill with its suite and `docs/development/skill-coverage-matrix.md`: suite case/negative counts, cases run, unrun cases and the matrix cell count (`完整`/`降级`) for that playbook. The bilingual matrix in `docs/development/skill-coverage-matrix.zh-CN.md` is the review counterpart.

## Validation and Evidence Labels

`tests/python/evaluation/test_skill_eval.py` covers shared schema validation against all built-in suites, malformed input and malformed-model-store rejection, per-case creative defaults, condition materialization, double plans, hard checks including strict receipt object-type/revision/provenance/turn, duplicate-name latest-asset selection, receipt/command-status correlation and empty-type rejection, tool-only failure, ffprobe assertions, trace command extraction, security findings, read telemetry states, failure classification including same-name retry recovery, worker transport failure recording and continuation, token fallback, gate thresholds including median/noise-floor latency, exit codes, secret and store-path redaction, bundled-engine `runtimeSource`/trace-source resolution, deterministic paired runner-double reports with raw hash verification, negative false triggers, `--report-only`, concurrent isolated runs and repeatable outcomes.

Runner-double reports verify the runner itself and must be labeled as deterministic double evidence. Real paired evidence must use a configured model and preserve the report's raw files and headers; untested combinations are reported as gaps, not fixed gains.
