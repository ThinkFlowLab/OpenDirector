"""Validation and digest helpers for skill.json package contracts."""
import hashlib
import json
from typing import Any

from pydantic import ValidationError

from .library_skills import SKILL_MAX_CONTRACT_BYTES, SkillContract


class SkillContractInvalidError(ValueError):
    pass


class SkillContractTooLargeError(ValueError):
    pass


def _reject_constant(value: str) -> Any:
    raise ValueError(f'unsupported JSON constant: {value}')


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _check_depth(value: Any, depth: int = 0) -> None:
    if depth > 16:
        raise ValueError('JSON nesting too deep')
    if isinstance(value, dict):
        for item in value.values():
            _check_depth(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_depth(item, depth + 1)


def load_contract_json(data: bytes) -> dict[str, Any]:
    if len(data) > SKILL_MAX_CONTRACT_BYTES:
        raise SkillContractTooLargeError('skill.json exceeds the contract byte limit')
    try:
        text = data.decode('utf-8-sig')
        raw = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
        _check_depth(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SkillContractInvalidError(str(exc)) from None
    if not isinstance(raw, dict):
        raise SkillContractInvalidError('skill.json must contain a JSON object')
    return raw


def parse_contract_schema(data: bytes, metadata_name: str) -> SkillContract:
    raw = load_contract_json(data)
    try:
        contract = SkillContract.model_validate(raw)
    except ValidationError as exc:
        raise SkillContractInvalidError(str(exc)) from None
    if contract.name != metadata_name:
        raise SkillContractInvalidError('skill.json name must match SKILL.md frontmatter name')
    return contract


def parse_contract_files(
    data: bytes,
    metadata_name: str,
    files: dict[str, bytes],
) -> tuple[SkillContract, str]:
    contract = parse_contract_schema(data, metadata_name)
    declared = {item.path: item for item in contract.resources}
    physical = {path for path in files if path not in {'SKILL.md', 'skill.json'}}
    if set(declared) != physical:
        raise SkillContractInvalidError('declared resources must match package files')
    expected_checksums = {'SKILL.md'}
    expected_checksums.update(declared)
    if set(contract.checksums) != expected_checksums:
        raise SkillContractInvalidError('checksums must cover SKILL.md and every declared resource')
    document = files.get('SKILL.md')
    if document is None:
        raise SkillContractInvalidError('SKILL.md is missing')
    if hashlib.sha256(document).hexdigest() != contract.checksums['SKILL.md']:
        raise SkillContractInvalidError('SKILL.md checksum mismatch')
    for path, resource in declared.items():
        content = files[path]
        if len(content) != resource.size:
            raise SkillContractInvalidError(f'resource size mismatch: {path}')
        digest = hashlib.sha256(content).hexdigest()
        if digest != resource.sha256 or digest != contract.checksums[path]:
            raise SkillContractInvalidError(f'resource checksum mismatch: {path}')
    return contract, contract_fingerprint(contract)


def contract_fingerprint(contract: SkillContract) -> str:
    payload = contract.model_dump(mode='json')
    payload['resources'] = sorted(payload['resources'], key=lambda item: item['path'])
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(',', ':'),
        allow_nan=False,
    ).encode('utf-8')
    return 'sha256:' + hashlib.sha256(canonical).hexdigest()


def contract_scripts(contract: SkillContract | None) -> tuple[str, ...]:
    if contract is None:
        return ()
    return tuple(sorted(item.path for item in contract.resources if item.executable))


def contract_on_demand_paths(contract: SkillContract | None) -> tuple[str, ...]:
    if contract is None:
        return ()
    return tuple(sorted(item.path for item in contract.resources if item.load == 'onDemand'))


def render_contract(contract: SkillContract) -> bytes:
    payload = contract.model_dump(mode='json')
    payload['resources'] = sorted(payload['resources'], key=lambda item: item['path'])
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    return (text + '\n').encode('utf-8')


def approval_digest(
    *,
    key: str,
    skill_id: str,
    layer: str,
    project_id: str | None,
    version: int,
    fingerprint: str,
    scripts: list[str] | tuple[str, ...],
) -> str:
    payload = {
        'key': key,
        'skillId': skill_id,
        'layer': layer,
        'projectId': project_id,
        'version': version,
        'documentFingerprint': fingerprint,
        'scripts': sorted(scripts),
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()
