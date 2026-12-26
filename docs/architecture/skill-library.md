# Skill library contract

[中文](skill-library.zh-CN.md)

The global skill library stores reusable skills independently of any one project. It extends the global asset, subject and voice libraries with three discovery/import layers, immutable user versions, read-only preview and export, idempotent management operations and a dedicated application-level store.

The service lives in `packages/core/src/opendirector/application/library/skill_library.py`, the domain contracts in `packages/core/src/opendirector/domain/creation/library_skills.py`, the package contract parser in `packages/core/src/opendirector/domain/creation/skill_contract.py`, the storage adapter in `packages/core/src/opendirector/infrastructure/skill_library_store.py`, and the HTTP router in `apps/api/src/opendirector_api/skills.py`. Application code reaches storage through the `skill_library` port declared in `ports/gateway.py`; it does not import infrastructure modules. The generated contract artifacts are `apps/web/src/contracts/creation.schema.json` and `apps/web/src/contracts/generated.ts`.

## Sources and precedence

| Source | Location | Editing |
| --- | --- | --- |
| `builtin` | Bundled skills under `packages/agent/skills/` (or the installed bundled resource path) | Read-only |
| `user` | Entries in the application-level skill library store | Import, update, copy, export, delete, confirm scripts |
| `project` | Project overlay from `<project>/.opendirector/skills/` (`layer=project`) and `<repository>/.opendirector/skills/` (`layer=workspace`) | Read-only discovery, confirm scripts |

Effective precedence is `project > workspace > user > builtin`. When multiple layers contain the same canonical name, only the highest-priority entry enters the effective list; lower entries are not repeated there and are reported through `shadowedSources` and `shadowedLayers`. The API exposes `source=project` for both read-only project layers, with `layer` distinguishing them. Discovery is pure Python and does not require `opencode`, `pi`, a CLI binary or a subprocess.

The API list query `source=all` returns `builtin` and `user` entries without a project context; when `projectId` is supplied it also includes the project and workspace layers. `source=project` requires `projectId` and rejects the request without it; an unknown `projectId` still returns the workspace layer without project-specific entries. Read-only identifiers are stable UUIDv5 values derived from the layer, project identity and canonical name; user identifiers are stored UUIDv4 values.

## Read-only layers and user document limits

Read-only `builtin` and `project`/`workspace` entries retain their complete resource trees, including `.py` scripts, `.yaml` files and large JSON files, up to 512 resources and 16 MiB of resource bytes per skill; larger read-only skill directories are ignored during discovery. Import limits below apply only to portable single-text and ZIP user documents. Listing scans source paths and stats, parses `SKILL.md` metadata and reads any `skill.json` sidecar (bounded to 16 KiB) to expose contract metadata and skip invalid sidecars during discovery, without reading other resource bodies and without reading skill-library blob storage. Document fingerprints and summaries are materialized only for the returned page or the requested read-only entry using the same normalization as detail; for a skill with a valid sidecar, that page-time materialization verifies every declared resource size and checksum against the normalized files, so list summaries agree with detail and export fingerprints and an invalid off-page checksum does not cause unrelated resource bodies to be read. A bounded LRU cache (256 entries) stores metadata and materialized fingerprints keyed by source file signatures; it retains no resource bodies, and source changes invalidate both cached entries and list cursors. Lookups by ID, built-in name checks and shadow inspection likewise scan metadata without loading unrelated resource trees; a same-name lower-layer candidate that declares a contract is page-validated for checksum integrity before being reported as shadowing, while a contractless candidate needs no resource body read. Each read-only root scan captures a complete tree snapshot (relative paths, device/inode/mode, size, mtime_ns, ctime_ns and directory entries) and rechecks the complete root tree after reading all skill metadata; any skill directory or file that appeared, disappeared, changed or was renamed during the scan restarts the entire root scan from scratch within a bounded retry budget, never returning a partial or mixed view. Metadata reads, page fingerprint computation and full materialization validate the bound snapshot after reading; full materialization also validates before reading and rechecks the name-derived identity and parsed metadata. When a read-only source changes during an operation, the service retries from a fresh snapshot within the same bounded budget: list rescans, rebuilds its view and rechecks the cursor (so an existing cursor fails with `skill_cursor_stale` once the view changes), preview matches come from the root-validated snapshot, and detail/export/copy re-resolve the requested ID so a renamed skill's old ID returns `skill_not_found` instead of new content. Persistent changes return the controlled `skill_source_stale` error instead of committing a mixed document/resource snapshot.

When a read-only skill directory contains `skill.json`, discovery reads only the bounded sidecar, parses the contract schema, and checks declared resource paths, checksum key coverage and the `SKILL.md` checksum without reading other resource bodies; resource sizes and checksums are verified when the entry is materialized for the returned page or requested detail. A read-only skill with an invalid, oversized or sidecar-declared path/checksum-cover mismatch is skipped from listing and discovery instead of being exposed unvalidated; a read-only skill without `skill.json` remains discoverable with legacy defaults, but any `.py` path (including mixed-case names) is treated as undeclared and untrusted. When a stored sidecar blob for an off-page user entry is missing or corrupt, listing degrades only that entry's contract metadata instead of failing the whole listing; explicit detail reads still return `skill_blob_missing` or `skill_blob_corrupt` for that entry.

A read-only entry can be inspected even when it contains resources that user imports would reject. Copying or exporting a read-only tree verifies that the entire normalized document and every resource can be represented under the user-document rules. If any resource cannot be represented, the operation fails with the controlled `skill_export_unsupported` error instead of silently dropping files. A resource path longer than the contract's 512-character limit is rejected the same way for read-only detail, copy and export; the effective list remains available.

## User document parsing and validation

Portable input is either one UTF-8 text document (`SKILL.md` content with YAML frontmatter and body) or a ZIP archive containing one root `SKILL.md`, optionally below a single nested root directory, plus relative resources.

| Rule | Limit / behavior |
| --- | --- |
| Raw input | At most 2 MiB for single text or ZIP |
| ZIP entries | At most 64 entries including directories |
| Resources | At most 32 resources besides `SKILL.md` |
| Entry and single text | Normalized `SKILL.md` at most 64 KiB |
| Resource size | Each normalized resource at most 64 KiB; resource paths at most 512 characters |
| Normalized total | `SKILL.md` plus resources at most 256 KiB |
| Resource extensions | Lowercase or uppercase suffix in `.md`, `.txt`, `.json`, `.csv`; `.py` only as a direct helper file `scripts/<name>.py` |
| Text normalization | UTF-8 with optional BOM; CRLF and CR normalized to LF |
| Paths | Relative POSIX paths only; reject empty/absolute/drive/backslash/NUL/control/traversal/out-of-root paths, symlinks, special entries and duplicate or case-insensitive/NFC-conflicting paths |
| YAML metadata | Parse as data; reject missing `name`/`description`/body, duplicate keys, non-string keys, aliases, anchors, explicit tags, non-finite numbers, nesting deeper than 16, more than 2048 syntax nodes, more than 128 object fields per level or more than 256 array items per level |
| Name identity | Canonical name is `NFC(name.strip())`; uniqueness key is `NFC(name.strip()).casefold()` |
| Metadata | `requiredTools` is preserved as metadata only and never grants capability authorization; extra frontmatter fields are preserved |
| Contract sidecar | Optional `skill.json` at the skill root, at most 16 KiB, valid UTF-8 strict JSON; unknown fields, duplicate keys and non-finite numbers are rejected |
| Fingerprint | Deterministic SHA-256 over sorted normalized file paths and their content digests (`sha256:<hex>`) |

Corrupt or unsupported ZIP streams (including damaged deflate data, truncated archives, unsupported compression and unsupported ZIP versions) produce `skill_format_invalid`. Single-text and ZIP resource paths over 512 characters produce `skill_format_invalid`. Errors never echo uploaded document content.

### Skill package contract

A package may include a root `skill.json` declaring its installable contract. `schemaVersion` must be `1`. Required fields are `name` (matching `SKILL.md` frontmatter), complete `zh-CN` and `en-US` `displayName` and `description`, semantic `version`, `license`, non-empty unique `compatibleRuntime` (or the single wildcard `*`), `entry` (`SKILL.md` only), `checksums` and `resources`; `dependencies` (valid unique skill names, never self), `surface` (`selectable` or `dependency`) and optional `promptOptimization` (`kind` `image` or `video` with unique bounded `profiles`) default safely. Every declared resource records `path`, `role` (`document`, `reference`, `example`, `asset`, `template`, `script` or `agent`), `load` (`turn` or `onDemand`), `executable`, `size` and `sha256`. `SKILL.md` and `skill.json` cannot be declared resources and cannot load on demand. Executable resources must be `role=script`, `executable=true`, `load=turn` direct Python files under `scripts/`. Any new package, ZIP or copy containing a direct `.py` file under `scripts/` (case-insensitive) must include a valid contract and declare that file as an executable script; declared paths must be unique ignoring case, and `checksums` must contain exactly `SKILL.md` plus every declared resource with normalized-content SHA-256 values matching the uploaded files. Unknown fields are rejected and validation errors never echo uploaded content.

`resources` with `load=onDemand` are still verified and included in export and the immutable version, but are stored in the turn snapshot blob store instead of being copied into each turn's `.agents/skills/<name>` directory. Contract failures return `skill_contract_invalid` (422); a sidecar over 16 KiB returns `skill_too_large` (413). A skill without `skill.json` remains readable and writable with legacy defaults (`contract=null`, no declared scripts).

Preview (`POST /api/library/skills/preview`) performs the same parsing without writing the store, index, blobs or operation receipts. It returns normalized metadata, normalized document, resource manifest, document fingerprint, same-name matches across layers (marking the effective winner), contract and contract digest and optional target information for an existing user skill.

Every built-in package under `packages/agent/skills/` ships a validated `skill.json` with bilingual metadata, checksums, declared resources and `evals/evals.json`. `character-replacement` and `science-explainer` keep their existing selectable names as routing playbooks and declare their stage content as `surface: dependency` packages; stage rules are stored once and are not duplicated into the playbook. The two `character-replacement` ComfyUI workflow JSON templates stay declared `load=onDemand` resources on the playbook package, so they are verified and available without being copied into every turn. Prompt optimization profile-to-skill mappings and the H3 image/official skill constants are derived from the built-in `promptOptimization` declarations in `skill.json` rather than a second profile table. `GET /api/creation/projects/{project_id}/assistant/skills` returns contract rows with localized `displayName` and `description` selected from `Accept-Language` (zh-CN, with en-US fallback) while keeping `name` and `source` stable; legacy rows without a contract keep their frontmatter description. The assistant skill picker renders `displayName` when present and searches name, display name and description. Skills with `surface: dependency` are omitted from the `/assistant/skills` list, picker and offline CLI list; parent skills can still read their details and resources by name, selecting a parent freezes the stage content in the turn snapshot, and selecting a stage skill directly returns `skill_stale`.

## Independent storage

The skill library uses its own application-level store at `<state_dir>/skill-library/` (normally `<repository>/.opendirector/skill-library/`):

```text
<state_dir>/skill-library/
  index.json
  blobs/<sha256>
  skill-library.lock
```

It never writes into `library/blobs/`. The existing asset library garbage collection only scans its own index-referenced library blobs, so asset trash/purge and skill deletion cannot remove each other's content. Blobs are content-addressed by SHA-256; every blob read verifies the actual bytes against the requested SHA-256 and rejects missing (`skill_blob_missing`) or corrupt (`skill_blob_corrupt`) content.

`index.json` is the single atomic commit document containing all user entries, immutable version manifests and durable operation receipts. Writes use a temporary file, `fsync` and atomic replace, with a cross-thread and cross-process lock around read-check-write transactions. Once `index.json` has been replaced, a later directory `fsync` failure keeps the committed index and its new blobs consistent instead of deleting referenced blobs; a failure before replacement cleans up only newly created unreferenced blobs.

An existing `index.json` is parsed strictly before use. The root must contain exactly `version`, `revision`, `entries`, `operations` and `trust`, with `version` as strict integer `2` and `revision` as strict positive integer. Every persisted entry, version, metadata, resource, trust record, operation receipt and nested summary field must exist with the expected type and value constraints; missing fields, unknown fields, boolean/float versions, invalid operation responses and unsupported formats are rejected with `skill_storage_corrupt` without overwriting the original bytes. A legacy `version: 1` index with exact legacy root fields is normalized in memory with empty trust and legacy contract/summary defaults, then rewritten as `version: 2` on the next mutation. A missing index file still represents an empty new store.

## Versions, naming and deletion

Each user skill has immutable versions numbered sequentially from 1. Importing a new name creates version 1. Updating requires `skillId` and `expectedVersion` matching the current latest version, appends a new version and retains every older version's document, resources, fingerprint and metadata. Older versions remain readable and exportable by explicit `?version=`.

Updates cannot rename a skill (`skill_name_changed`); a different name must be imported as a new skill. A new import cannot silently overwrite an active same-name user skill (`skill_name_conflict`) and cannot reuse a name already occupied by a built-in skill (`skill_builtin_name_conflict`). Stale updates or deletes fail with `skill_version_conflict`. Built-in and project entries reject update/delete with `skill_read_only`.

Deletion removes the entry from the active directory and marks its identity deleted without removing its versions or blobs. Reading a deleted skill without a version returns `skill_not_found`; a fixed version remains readable/exportable for existing execution records, but the deleted identity cannot be updated or used to accept new work. The same name may then be imported as a new identity with a new ID.

## Script trust

Built-in skills are trusted automatically (`scriptTrust=builtin`). User, project and workspace skills that declare scripts start as `scriptTrust=untrusted`; legacy skills without declared scripts also report `untrusted` but expose no scripts. Confirming a skill calls `POST /api/library/skills/{skill_id}/trust` with `operationId`, `expectedVersion`, the reviewed `documentFingerprint` and optional `projectId` for a project/workspace entry. A missing or wrong fingerprint is rejected; before committing, confirmation re-resolves the current item and compares its fingerprint with the request, returning `skill_version_conflict` (409) on mismatch (including a project/workspace directory replaced by a different valid package after review), and the fingerprint is part of the idempotency key. Confirmation fails with `skill_trust_not_required` (409) when the skill has no scripts, `skill_version_conflict` (409) when `expectedVersion` is stale, and follows the same read-only and missing-identity rules as other mutations. The stored approval digest binds the trust key (`user:{skillId}` or `readonly:{layer}:{projectId or ""}:{skillId}`), layer, project scope, version, document fingerprint and sorted declared script paths. Updating, copying or changing read-only content therefore resets trust to `untrusted`, and deleting a user skill removes its trust record.

An untrusted skill's scripts (including legacy contractless skills, v2 snapshots and mixed-case `.py` paths) are excluded from the materialized `.agents/skills` tree and from its readable resource manifest, and both resource reads and helper execution fail with `skill_script_untrusted` (403). Confirmed and built-in scripts are materialized owner-only executable (`0500`) and ordinary documents/resources owner-only readable (`0400`). Before a helper is returned for execution, its current bytes are re-read without following links and verified against the snapshot/contract resource digest, then the verified bytes are copied to a private per-invocation protected file whose directory and file are owner-only before the interpreter runs, so replacing the turn-directory file after verification does not change what executes; digest failures return `skill_script_forbidden` (403). Legacy contractless skills and v2 snapshots remain readable with untrusted defaults and expose or execute no scripts; legacy built-in skills retain compatibility trust. A copy carries the contract with rewritten name and checksums but starts untrusted.

## Idempotency and concurrency

Every mutation carries a client `operationId`. A successful write stores its full response receipt in the same atomic index commit as the entry/version change. Replaying the same `operationId` with the same request returns the original receipt even after later updates, copies or deletion, and even after restart. Reusing the same `operationId` with different request input fails with `skill_operation_conflict`. Failed validation or rejected writes do not consume the operation ID.

Transactions publish and fsync `index.json` only when they actually changed the index; replaying an existing receipt or rejecting a request does not write or fsync storage. Concurrent same-name imports use a file lock and in-process lock around the transaction; exactly one active entry can be created for a name. Concurrent identical `operationId` requests replay one committed receipt, and concurrent distinct requests conflict without lost updates.

## Assistant discovery and turn snapshots

`GET /api/creation/projects/{project_id}/assistant/skills` and `GET /api/creation/projects/{project_id}/assistant/skills?name=...` discover skills in pure Python from the built-in, user, project and workspace layers with `project > workspace > user > builtin` precedence. Discovery does not invoke opencode, pi or another external executable; read-only metadata is cached by source signature and invalidated when files change. The response exposes only `name`, `description` and `source`, while the detail query resolves normalized instructions, resources and scripts.

When a turn is accepted, the complete visible catalog is resolved in one pass over the skill store index with bounded per-root read-only scans (same bounded retry budget) and stored as an immutable snapshot under `agent-runs/skill-snapshots/`: a compact manifest `<digest>.json` holds only schema version 3 plus sorted compact refs (`name`, `description`, `source`, `layer`, `skillId`, `version`, `documentFingerprint`, `contractDigest`, `scriptTrust`, `scriptApproval`, `scriptProjectId`, `scripts`, `contentDigest`, `onDemandResources`), while each skill body is persisted independently as a content-addressed blob under `blobs/<contentDigest>.json`; on-demand resources are persisted in separate content-addressed blobs referenced by `onDemandResources` (path, hex digest, size, blob digest) instead of being copied with the turn. The accepted user message records only the manifest digest plus those compact refs; document and resource bodies stay in blobs. Admission first preflights the full manifest over compact catalog refs only (name, description, source, identity, version, contract digest, scripts and approval digests, without resolving or parsing bodies) and rejects an over-64-MiB result with `skill_too_large` (413) before resolving any body or writing any blob. It then streams entries, rechecks the final manifest size, retains no newly staged blobs when a later entry overflows, keeps bounded per-entry memory, reuses verified existing blobs and leaves content-addressed blobs intact when a write fails; each entry body enforces the read-only 16 MiB resource cap. Schema version 2 manifests remain readable with legacy defaults (`contractDigest=null`, no scripts, `untrusted` trust). Queued, retried and recovered turns load the recorded snapshot, verify manifest, content and on-demand blob digests and bounded sizes, verify any contract sidecar, resource checksums, declared scripts and the recomputed script approval digest (including its project scope) against the snapshot, and materialize one turn's `.agents/skills/<name>` directory from it so external coding harnesses read exactly the accepted versions. On-demand resources are not materialized per turn; `skill_content` reads them lazily after digest verification. Trust state is frozen in the snapshot at acceptance, so later confirmations, updates or deletions do not change an accepted turn. Updating or deleting a skill after acceptance does not change an accepted turn, and recovery succeeds from the persisted blobs even if the original project source was deleted; waiting turns bind the catalog current when they are accepted. Selecting an unavailable skill fails with `skill_stale`, and a missing, pre-upgrade-absent or tampered snapshot fails with `skill_snapshot_unavailable`. Skills that cannot be resolved or serialized are omitted when unselected, while a selected unusable skill fails before message acceptance; an oversized compact manifest fails with `skill_too_large` (413) before acceptance. Every supported runtime writes an empty-catalog manifest even when no skill is visible. Pre-upgrade queued messages that selected skills but carry no `skillSnapshot`, and pre-upgrade task continuations without a snapshot, fail explicitly with `skill_snapshot_unavailable` instead of silently scanning current sources or substituting newer content; users resend the message or start a new task.

Runtime `skill_content` reads append metadata-only evidence to the turn audit as `skills.selected`, `skills.resolved`, `skills.reads` (`manifest` or `resource` with name, path, skill identity, version, fingerprint, contract digest, script trust and digest) and `skills.snapshotDigest`; audit records omit document and resource bodies.

## HTTP API

All routes inherit the local/loopback host check, cross-origin rejection, `X-OpenDirector-Request: 1` requirement, CSRF convention and bilingual error presentation of `/api/*`. Every skill route and skill error response sets `Cache-Control: no-store`.

| Method and path | Contract |
| --- | --- |
| `GET /api/library/skills` | Query `source=all\|builtin\|user\|project`, `layer=builtin\|user\|project\|workspace`, `search`, `projectId?`, `limit` (1–200, default 50), `cursor?`. Returns effective items ordered by `name.casefold()` then ID and an opaque `nextCursor`. Cursors embed a view fingerprint over entry identity, version or read-only source signature, shadowing and query; any catalog or read-only source change invalidates the cursor with `skill_cursor_stale` |
| `GET /api/library/skills/{skill_id}?version=` | Returns metadata, normalized document, resource contents, fingerprint, contract and contract digest, declared scripts and script trust, version list and shadowing metadata. Optional `projectId` assists project-layer lookup |
| `POST /api/library/skills/preview` | Read-only preflight. JSON body fields `content`, `encoding=utf8\|base64`, `format=auto\|text\|zip`, optional `projectId`/`skillId`; a raw document body with query parameters is also accepted |
| `POST /api/library/skills/import` | Create or explicit update. JSON fields include `operationId`, document fields, optional `skillId` and `expectedVersion`; raw document body with query `operationId`, `skillId`, `expectedVersion`, `format` is also accepted |
| `POST /api/library/skills/{skill_id}/copy` | Copy an active skill into a new user item under a new `name`, rewriting any contract name/checksums and resetting trust; requires `operationId`. JSON or query parameters are accepted |
| `POST /api/library/skills/{skill_id}/trust` | Confirm declared scripts for a user, project or workspace skill; requires `operationId`, `expectedVersion`, `documentFingerprint` and optional `projectId`. Returns the updated receipt and stores durable trust together with the mutation receipt |
| `DELETE /api/library/skills/{skill_id}` | Delete an active user entry; requires `operationId` and `expectedVersion` via JSON body or query |
| `GET /api/library/skills/{skill_id}/export?version=` | Returns `application/zip` with root `SKILL.md`, optional `skill.json` contract and relative resources, plus an attachment filename containing `<skill name>.zip` (RFC 5987 encoded when non-ASCII). The archive injects no host ID, source, internal version or local path, and re-importing it produces the same normalized document fingerprint |

Request bodies are bounded before JSON decoding or document parsing. Oversized `Content-Length` or streamed raw document bodies are rejected with `skill_too_large` (413) as soon as the 2 MiB raw limit is exceeded; JSON envelope bodies are bounded at 3 MiB before JSON parsing. Deeply nested JSON that triggers recursion limits returns `invalid_input` (422), not an internal error.

### Error codes

Stable lowercase snake_case codes are returned with Chinese and English (`ENGLISH_BY_CODE`) messages. Principal codes include:

| Code | Meaning |
| --- | --- |
| `skill_not_found` | No active skill or requested identity exists |
| `skill_version_not_found` | The fixed version does not exist |
| `skill_version_conflict` | Optimistic `expectedVersion` does not match the latest version |
| `skill_name_conflict` | Another active user skill uses the canonical name |
| `skill_name_changed` | An update tried to change the canonical name |
| `skill_builtin_name_conflict` | A built-in skill already uses the name |
| `skill_read_only` | Update/delete was attempted on a built-in or project skill |
| `skill_format_invalid` | Invalid text, YAML, ZIP, path or container structure |
| `skill_contract_invalid` | `skill.json` is malformed, inconsistent with files/checksums or violates the package contract |
| `skill_script_untrusted` | Reading or running a declared script without script trust confirmation, including legacy contractless and mixed-case `.py` paths |
| `skill_trust_not_required` | Trust confirmation was requested for a skill without scripts |
| `skill_script_forbidden` | Helper execution requested an undeclared or unsupported script path |
| `skill_too_large` | Input, request body, entry count, resource count, normalized size, contract sidecar size or compact turn snapshot manifest size exceeds limits |
| `skill_cursor_stale` | Cursor is malformed or the list view changed |
| `skill_source_stale` | Read-only skill source files changed throughout a bounded snapshot retry |
| `skill_operation_conflict` | `operationId` was reused with different request input |
| `skill_storage_corrupt` | Existing index is damaged, incomplete or an unknown format; original bytes are retained |
| `skill_blob_missing` / `skill_blob_corrupt` | Stored blob is missing or fails SHA-256 verification |
| `skill_export_unsupported` | Read-only resource tree/path cannot be represented as a portable user skill without dropping content |
| `skill_project_required` | Project layer query omitted `projectId` |
| `skill_stale` | A selected assistant skill is no longer available |
| `skill_snapshot_unavailable` | The saved skill snapshot for a turn is missing (including pre-upgrade messages without one), invalid or tampered |
