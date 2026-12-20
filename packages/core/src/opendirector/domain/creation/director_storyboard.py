from decimal import Decimal
from math import floor, isfinite
from uuid import UUID

from opendirector.domain.creation.commands import DirectorStoryboardBlock, DirectorStoryboardState
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.storyboard_errors import STORYBOARD_MESSAGES, StoryboardIssueCode

STORYBOARD_TIME_TOLERANCE = 1e-8
STORYBOARD_DEFAULT_SECONDS = 2.0


def normalize_storyboard_time(value: float) -> float:
    scaled = value * 1000
    return floor(Decimal(scaled) + Decimal(0.5)) / 1000 if isfinite(scaled) else value


def storyboard_rejection(code: StoryboardIssueCode, object_id: UUID | None = None,
                         index: int | None = None) -> ContractError:
    return ContractError(code, STORYBOARD_MESSAGES[code][0], object_id,
                         field=None if index is None else f'data.shots.{index}')


def storyboard_issue(shots, duration, camera_ids, *, object_id: UUID | None = None) -> ContractError | None:
    camera_ids = set(camera_ids)
    identities: set[str] = set()
    previous_end = 0.0
    for index, shot in enumerate(shots):
        identity = shot['id']
        if identity in identities:
            return storyboard_rejection('storyboard_block_exists', object_id, index)
        identities.add(identity)
        if shot['cameraId'] not in camera_ids:
            return storyboard_rejection('storyboard_camera_unknown', object_id, index)
        start = normalize_storyboard_time(shot['start'])
        span = normalize_storyboard_time(shot['duration'])
        if span <= 0:
            return storyboard_rejection('storyboard_duration_invalid', object_id, index)
        if index == 0 and start != 0:
            return storyboard_rejection('storyboard_leading_gap', object_id, index)
        if start > previous_end:
            return storyboard_rejection('storyboard_internal_gap', object_id, index)
        if start < previous_end:
            return storyboard_rejection('storyboard_overlap', object_id, index)
        end = normalize_storyboard_time(start + span)
        if end - duration > STORYBOARD_TIME_TOLERANCE:
            return storyboard_rejection('storyboard_exceeds_duration', object_id, index)
        previous_end = end
    return None


def pack_storyboard(shots):
    start = 0.0
    packed = []
    for shot in shots:
        packed.append({**shot, 'start': start})
        start = normalize_storyboard_time(start + normalize_storyboard_time(shot['duration']))
    return packed


def delete_storyboard_blocks(shots, block_ids):
    return (shot for shot in shots if shot['id'] not in block_ids)


def storyboard_end(shots):
    if not shots:
        return 0.0
    last = shots[-1]
    return normalize_storyboard_time(normalize_storyboard_time(last['start']) + normalize_storyboard_time(last['duration']))


def appended_block(shots, duration):
    start = storyboard_end(shots)
    remaining = duration - start
    span = normalize_storyboard_time(remaining)
    if remaining <= 0 or span <= 0:
        return None
    span = min(STORYBOARD_DEFAULT_SECONDS, span)
    if span - remaining > STORYBOARD_TIME_TOLERANCE:
        span = normalize_storyboard_time(span - 0.001)
        if span <= 0:
            return None
    return start, span


def storyboard_blocks(shots) -> tuple[DirectorStoryboardBlock, ...]:
    return tuple(DirectorStoryboardBlock(order=index, **shot) for index, shot in enumerate(shots))


def storyboard_state(document_id, version, shots, duration, camera_ids) -> DirectorStoryboardState:
    issue = storyboard_issue(shots, duration, camera_ids, object_id=document_id)
    if issue is not None:
        reason = issue.issue.code
    elif appended_block(shots, duration) is None:
        reason = 'storyboard_exhausted'
    else:
        reason = None
    return DirectorStoryboardState(
        documentId=document_id, version=version,
        storyboardEnd=storyboard_end(shots),
        canAppend=reason is None, cannotAppendReason=reason,
        blocks=storyboard_blocks(shots))
