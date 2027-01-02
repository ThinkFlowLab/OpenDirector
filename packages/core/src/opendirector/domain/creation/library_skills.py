"""Contracts for the global skill library and its immutable versions.

User documents are validated as portable text or ZIP packages. Built-in and
project skill directories are read-only discovery layers with their complete
resource trees; only the portable import/export format enforces the stricter
user-document limits.
"""
from typing import Literal
import unicodedata
from uuid import UUID

from pydantic import Field, JsonValue, field_validator, model_validator

from .base import Contract, Digest, Fingerprint, PositiveInt, Revision

SkillSource = Literal['builtin', 'user', 'project']
SkillLayer = Literal['builtin', 'user', 'project', 'workspace']
SkillState = Literal['active', 'deleted']
SkillAction = Literal['create', 'update', 'copy', 'delete', 'trust']
SkillScriptTrust = Literal['builtin', 'confirmed', 'untrusted']
SkillContractLoad = Literal['turn', 'onDemand']
SkillContractRole = Literal['document', 'reference', 'example', 'asset', 'template', 'script', 'agent']
SkillContractSurface = Literal['selectable', 'dependency']
SkillInputFormat = Literal['auto', 'text', 'zip']
SkillContentEncoding = Literal['utf8', 'base64']

SKILL_MAX_INPUT_BYTES = 2 * 1024 * 1024
SKILL_MAX_ZIP_ENTRIES = 64
SKILL_MAX_RESOURCES = 32
SKILL_MAX_DOCUMENT_BYTES = 64 * 1024


def is_script_path(path: str) -> bool:
    if not isinstance(path, str) or not path or path.startswith('/') or '\\' in path or '\x00' in path:
        return False
    parts = path.split('/')
    if len(parts) < 2 or any(part in {'', '.', '..'} for part in parts):
        return False
    return (parts[0].casefold() == 'scripts' and len(parts[-1]) > 3
            and parts[-1].casefold().endswith('.py'))
SKILL_MAX_NORMALIZED_BYTES = 256 * 1024
SKILL_MAX_CONTRACT_BYTES = 16 * 1024
SKILL_ALLOWED_EXTENSIONS = ('.md', '.txt', '.json', '.csv')


class SkillMetadata(Contract):
    name: str = Field(min_length=1, max_length=128, description='Normalized skill display name.')
    description: str = Field(min_length=1, max_length=20000, description='Skill summary from SKILL.md frontmatter.')
    requiredTools: tuple[str, ...] = Field(default=(), max_length=128, description='Declared tool names kept as metadata only.')
    extra: dict[str, JsonValue] = Field(default_factory=dict, description='Additional frontmatter fields preserved on export.')


class SkillResource(Contract):
    path: str = Field(min_length=1, max_length=512, description='POSIX path relative to the skill root.')
    digest: Digest = Field(description='SHA-256 hex digest of the stored resource bytes.')
    size: int = Field(ge=0, strict=True, description='Resource size in bytes.')


class SkillResourceContent(SkillResource):
    content: str = Field(description='Resource text content.')


class SkillVersionRecord(Contract):
    version: Revision = Field(description='Immutable version number of this skill entry.')
    createdAt: str = Field(description='Creation timestamp of this immutable version.')
    documentFingerprint: Fingerprint = Field(description='Stable fingerprint of normalized SKILL.md and resources.')
    metadata: SkillMetadata = Field(description='Normalized metadata parsed from SKILL.md frontmatter.')
    document: Digest = Field(description='SHA-256 blob identity of normalized SKILL.md bytes.')
    resources: tuple[SkillResource, ...] = Field(default=(), description='Immutable resource manifest stored for this version.')
    contract: 'SkillContract | None' = Field(default=None, description='Validated package contract cached for blob-free listing.')
    contractDigest: Fingerprint | None = Field(default=None, description='Canonical digest of the validated package contract.')
    scripts: tuple[str, ...] = Field(default=(), description='Declared executable script paths in this immutable version.')


class SkillEntry(Contract):
    id: UUID = Field(description='Stable user skill identity.')
    name: str = Field(min_length=1, max_length=128, description='Canonical user skill name.')
    state: SkillState = Field(default='active', description='Active or deleted user library entry state.')
    createdAt: str = Field(description='Creation timestamp of this skill entry.')
    updatedAt: str = Field(description='Last mutation timestamp of this skill entry.')
    deletedAt: str | None = Field(default=None, description='Deletion timestamp when the entry is no longer active.')
    versions: tuple[SkillVersionRecord, ...] = Field(min_length=1, description='Append-only immutable version history.')

    @model_validator(mode='after')
    def versions_are_contiguous(self):
        if [item.version for item in self.versions] != list(range(1, len(self.versions) + 1)):
            raise ValueError('Skill versions must be contiguous starting at 1')
        if (self.state == 'deleted') != (self.deletedAt is not None):
            raise ValueError('Deleted skill entries must record their deletion time')
        return self


class SkillOperationRecord(Contract):
    operationId: str = Field(min_length=1, max_length=200, description='Client-supplied mutation idempotency key.')
    action: SkillAction = Field(description='Mutation kind associated with this receipt.')
    requestFingerprint: Digest = Field(description='Canonical fingerprint of the original mutation request.')
    response: dict[str, JsonValue] = Field(description='Original successful response replayed for an identical request.')
    createdAt: str = Field(description='Commit timestamp of the stored receipt.')


class SkillTrustRecord(Contract):
    key: str = Field(min_length=1, max_length=400, description='Stable trust record key for a user entry or read-only layer scope.')
    skillId: UUID = Field(description='Stable skill identity bound to this approval.')
    layer: SkillLayer = Field(description='Discovery layer bound to this approval.')
    projectId: str | None = Field(default=None, description='Project or repository scope bound to a read-only approval.')
    version: Revision = Field(description='Immutable skill version covered by this approval.')
    documentFingerprint: Fingerprint = Field(description='Skill fingerprint covered by this approval.')
    approvalDigest: Digest = Field(description='Canonical digest of the approved identity, version and script manifest.')
    confirmedAt: str = Field(description='Timestamp when the user confirmed this skill script manifest.')


class SkillIndex(Contract):
    version: Literal[2] = Field(default=2, description='Skill library index format version.')
    revision: Revision = Field(default=1, description='Monotonic revision of the skill library index.')
    entries: dict[UUID, SkillEntry] = Field(default_factory=dict, description='User skill entries, including deleted identities.')
    operations: dict[str, SkillOperationRecord] = Field(default_factory=dict, description='Durable operationId receipts committed with writes.')
    trust: dict[str, SkillTrustRecord] = Field(default_factory=dict, description='Persistent per-skill script trust confirmations.')

    @model_validator(mode='after')
    def keys_match_identities(self):
        for key, entry in self.entries.items():
            if str(key) != str(entry.id):
                raise ValueError('Skill entry keys must equal skill IDs')
        for key, operation in self.operations.items():
            if key != operation.operationId:
                raise ValueError('Skill operation keys must equal operation IDs')
        for key, record in self.trust.items():
            if key != record.key:
                raise ValueError('Skill trust keys must equal trust record keys')
        return self


class SkillContractResource(Contract):
    path: str = Field(min_length=1, max_length=512, description='POSIX path relative to the skill root.')
    role: SkillContractRole = Field(description='Declared resource role in the skill package.')
    load: SkillContractLoad = Field(default='turn', description='Whether the resource is copied with each turn or read on demand.')
    executable: bool = Field(default=False, strict=True, description='Whether this resource is an executable Python helper script.')
    size: int = Field(ge=0, strict=True, description='Declared normalized resource size in bytes.')
    sha256: Digest = Field(description='Declared SHA-256 digest of the normalized resource bytes.')

    @model_validator(mode='after')
    def script_role_matches_executable(self):
        if self.executable != (self.role == 'script'):
            raise ValueError('Only script resources can be executable and every script resource must be executable')
        if self.executable:
            parts = self.path.split('/')
            if (len(parts) != 2 or parts[0] != 'scripts' or len(parts[1]) <= 3
                    or not parts[1].casefold().endswith('.py')):
                raise ValueError('Executable scripts must be Python files under scripts/')
            if self.load != 'turn':
                raise ValueError('Executable scripts must load with the turn')
        elif is_script_path(self.path):
            raise ValueError('Python files under scripts/ must be executable scripts')
        if self.load == 'onDemand' and self.path in {'SKILL.md', 'skill.json'}:
            raise ValueError('Package identity files cannot load on demand')
        return self


class SkillContractPromptOptimization(Contract):
    kind: Literal['image', 'video'] = Field(description='Prompt optimization target kind declared by this skill.')
    profiles: tuple[str, ...] = Field(min_length=1, max_length=64, description='Prompt optimization profile identifiers served by this skill.')

    @field_validator('profiles')
    @classmethod
    def profiles_are_unique_names(cls, value):
        if any(not item.strip() or item != item.strip() or len(item) > 128 for item in value):
            raise ValueError('Prompt optimization profiles must be non-empty trimmed names')
        if len(set(value)) != len(value):
            raise ValueError('Prompt optimization profiles must be unique')
        return value


class SkillContract(Contract):
    schemaVersion: Literal[1] = Field(description='Skill package contract schema version.')
    name: str = Field(min_length=1, max_length=128, description='Canonical skill name matching SKILL.md frontmatter.')
    displayName: dict[str, str] = Field(description='Bilingual display names keyed by zh-CN and en-US.')
    description: dict[str, str] = Field(description='Bilingual descriptions keyed by zh-CN and en-US.')
    version: str = Field(min_length=1, max_length=64, pattern=r'^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-(?:(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?(?:\+(?:[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$', description='Package semantic version string.')
    license: str = Field(min_length=1, max_length=128, description='License identifier or notice for this skill package.')
    compatibleRuntime: tuple[str, ...] = Field(min_length=1, max_length=32, description='Harness identifiers supported by this skill, or a single wildcard.')
    dependencies: tuple[str, ...] = Field(default=(), max_length=64, description='Skill names this package can resolve as dependencies.')
    resources: tuple[SkillContractResource, ...] = Field(default=(), max_length=64, description='Declared resource manifest with checksums.')
    entry: str = Field(default='SKILL.md', max_length=512, description='Declared skill entry document path.')
    checksums: dict[str, Digest] = Field(description='SHA-256 checksums for SKILL.md and every declared non-contract resource.')
    surface: SkillContractSurface = Field(default='selectable', description='Whether the skill is directly selectable or only a dependency.')
    promptOptimization: SkillContractPromptOptimization | None = Field(default=None, description='Optional prompt optimization profile declaration.')

    @field_validator('schemaVersion', mode='before')
    @classmethod
    def schema_version_is_strict_integer(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('schemaVersion must be integer 1')
        return value

    @field_validator('displayName', 'description')
    @classmethod
    def localized_text_is_complete(cls, value, info):
        if set(value) != {'zh-CN', 'en-US'}:
            raise ValueError(f'{info.field_name} must contain exactly zh-CN and en-US')
        limit = 20000 if info.field_name == 'description' else 200
        if any(not isinstance(text, str) or not text.strip() or len(text) > limit for text in value.values()):
            raise ValueError(f'{info.field_name} translations must be non-empty bounded strings')
        return value

    @field_validator('compatibleRuntime')
    @classmethod
    def runtimes_are_unique_and_valid(cls, value):
        if any(not item.strip() or item != item.strip() or len(item) > 64 for item in value):
            raise ValueError('Compatible runtimes must be non-empty trimmed names')
        if len(set(value)) != len(value):
            raise ValueError('Compatible runtimes must be unique')
        if '*' in value and len(value) != 1:
            raise ValueError('Wildcard runtime must be used alone')
        return value

    @field_validator('dependencies')
    @classmethod
    def dependencies_are_valid_names(cls, value):
        keys = set()
        for item in value:
            if (not item.strip() or item != item.strip() or len(item) > 128
                    or item in {'.', '..'} or item.endswith('.')
                    or any(ch in '/\\<>:"|?*' or ord(ch) < 32 or ord(ch) == 127 for ch in item)):
                raise ValueError('Dependencies must be valid skill names')
            key = unicodedata.normalize('NFC', item).casefold()
            if key in keys:
                raise ValueError('Dependencies must be unique')
            keys.add(key)
        return value

    @model_validator(mode='after')
    def contract_paths_and_identity(self):
        if self.entry != 'SKILL.md':
            raise ValueError('Only SKILL.md can be the package entry')
        canonical_name = unicodedata.normalize('NFC', self.name.strip()).casefold()
        if any(unicodedata.normalize('NFC', item).casefold() == canonical_name
               for item in self.dependencies):
            raise ValueError('A skill cannot depend on itself')
        seen = set()
        for resource in self.resources:
            if resource.path in {'SKILL.md', 'skill.json'}:
                raise ValueError('SKILL.md and skill.json are not declared resources')
            folded = resource.path.casefold()
            if folded in seen:
                raise ValueError('Declared resource paths must be unique ignoring case')
            seen.add(folded)
        return self


class SkillSummary(Contract):
    id: UUID = Field(description='Stable skill identity for this source layer.')
    source: SkillSource = Field(description='Library source category exposed by the management API.')
    layer: SkillLayer = Field(description='Concrete discovery layer, distinguishing project and workspace overlays.')
    state: SkillState = Field(default='active', description='Whether this entry is active or deleted.')
    name: str = Field(description='Normalized skill display name.')
    description: str = Field(description='Skill summary from metadata.')
    version: Revision = Field(description='Current or selected immutable version number.')
    documentFingerprint: Fingerprint = Field(description='Stable fingerprint of normalized skill content.')
    readOnly: bool = Field(description='Whether this skill comes from a read-only discovery layer.')
    effective: bool = Field(default=True, description='Whether this entry is the effective winner after source precedence.')
    shadowedSources: tuple[SkillSource, ...] = Field(default=(), description='Lower-priority source categories hidden by this entry.')
    shadowedLayers: tuple[SkillLayer, ...] = Field(default=(), description='Lower-priority layers hidden by this entry.')
    contract: SkillContract | None = Field(default=None, description='Validated skill.json package contract when present.')
    contractDigest: Fingerprint | None = Field(default=None, description='Canonical digest of the validated package contract.')
    scripts: tuple[str, ...] = Field(default=(), description='Declared executable script paths in this skill.')
    scriptTrust: SkillScriptTrust = Field(default='untrusted', description='Script trust state for this skill.')


class SkillList(Contract):
    items: tuple[SkillSummary, ...] = Field(default=(), description='Effective skill entries ordered by name then ID.')
    nextCursor: str | None = Field(default=None, description='Opaque cursor for the next page, or null on the final page.')


class SkillDetail(Contract):
    id: UUID = Field(description='Stable skill identity for this source layer.')
    source: SkillSource = Field(description='Library source category exposed by the management API.')
    layer: SkillLayer = Field(description='Concrete discovery layer for this skill.')
    state: SkillState = Field(default='active', description='Whether this entry is active or deleted.')
    name: str = Field(description='Normalized skill display name.')
    description: str = Field(description='Skill summary from metadata.')
    version: Revision = Field(description='Selected immutable version number.')
    createdAt: str = Field(description='Creation timestamp of the selected version.')
    documentFingerprint: Fingerprint = Field(description='Stable fingerprint of normalized skill content.')
    metadata: SkillMetadata = Field(description='Normalized metadata parsed from SKILL.md frontmatter.')
    document: str = Field(description='Normalized SKILL.md text.')
    resources: tuple[SkillResourceContent, ...] = Field(default=(), description='Normalized resource contents for this version.')
    readOnly: bool = Field(description='Whether this skill comes from a read-only discovery layer.')
    shadowedSources: tuple[SkillSource, ...] = Field(default=(), description='Lower-priority source categories hidden by this entry.')
    shadowedLayers: tuple[SkillLayer, ...] = Field(default=(), description='Lower-priority layers hidden by this entry.')
    versions: tuple[Revision, ...] = Field(default=(), description='Available immutable version numbers for this entry.')
    contract: SkillContract | None = Field(default=None, description='Validated skill.json package contract when present.')
    contractDigest: Fingerprint | None = Field(default=None, description='Canonical digest of the validated package contract.')
    scripts: tuple[str, ...] = Field(default=(), description='Declared executable script paths in this skill.')
    scriptTrust: SkillScriptTrust = Field(default='untrusted', description='Script trust state for this skill.')


class SkillDocumentRequest(Contract):
    content: str = Field(description='Skill document text or encoded archive content.')
    encoding: SkillContentEncoding = Field(default='utf8', description='Decode mode for content: raw UTF-8 text or base64 bytes.')
    format: SkillInputFormat = Field(default='auto', description='Input document format; auto detects ZIP archives by magic bytes.')


class SkillPreviewRequest(SkillDocumentRequest):
    projectId: UUID | None = Field(default=None, description='Optional project ID for project skill layer matches.')
    skillId: UUID | None = Field(default=None, description='Optional existing skill ID being considered as an update target.')


class SkillImportRequest(SkillDocumentRequest):
    operationId: str = Field(min_length=1, max_length=200, description='Idempotency key for this import or update.')
    skillId: UUID | None = Field(default=None, description='Existing user skill ID when explicitly updating a skill.')
    expectedVersion: PositiveInt | None = Field(default=None, description='Current version required for an explicit update.')


class SkillCopyRequest(Contract):
    operationId: str = Field(min_length=1, max_length=200, description='Idempotency key for this copy operation.')
    name: str = Field(min_length=1, max_length=128, description='New user skill name for the copied entry.')


class SkillDeleteRequest(Contract):
    operationId: str = Field(min_length=1, max_length=200, description='Idempotency key for this delete operation.')
    expectedVersion: PositiveInt = Field(description='Current version required for deletion.')


class SkillTrustRequest(Contract):
    operationId: str = Field(min_length=1, max_length=200, description='Idempotency key for this script trust confirmation.')
    expectedVersion: PositiveInt = Field(description='Current version required for script trust confirmation.')
    documentFingerprint: Fingerprint = Field(description='Reviewed skill content fingerprint required for script trust confirmation.')
    projectId: UUID | None = Field(default=None, description='Optional project ID for a read-only project skill trust confirmation.')


class SkillPreviewResult(Contract):
    metadata: SkillMetadata = Field(description='Normalized metadata parsed from the uploaded document.')
    document: str = Field(description='Normalized SKILL.md text.')
    documentFingerprint: Fingerprint = Field(description='Stable fingerprint of normalized skill content.')
    resources: tuple[SkillResource, ...] = Field(default=(), description='Normalized resource manifest.')
    matches: tuple[SkillSummary, ...] = Field(default=(), description='Same-name skills across discovery layers, including shadowed entries.')
    target: SkillSummary | None = Field(default=None, description='Existing user skill named by the preview request, if present.')
    contract: SkillContract | None = Field(default=None, description='Validated skill.json package contract when present.')
    contractDigest: Fingerprint | None = Field(default=None, description='Canonical digest of the validated package contract.')


class SkillMutationReceipt(Contract):
    operationId: str = Field(description='Idempotency key that produced this receipt.')
    action: SkillAction = Field(description='Mutation action recorded by this receipt.')
    skillId: UUID = Field(description='Stable skill identity affected by the mutation.')
    version: Revision = Field(description='Immutable version produced or deleted by the mutation.')
    state: SkillState = Field(description='State of the skill entry after the mutation.')
    item: SkillSummary = Field(description='Summary of the skill entry after the mutation.')
    source: SkillSource | None = Field(default=None, description='Library source of the mutated skill.')
    sha256: Digest | None = Field(default=None, description='SHA-256 digest of the mutated normalized SKILL.md document.')


SkillVersionRecord.model_rebuild()
SkillEntry.model_rebuild()
SkillIndex.model_rebuild()
