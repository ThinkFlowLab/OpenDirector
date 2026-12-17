"""The continuous Director Stage Storyboard rule: one implementation for every entry point.

A Storyboard is a single exclusive camera-cut track. It starts at 0, every block starts
where the previous one ends, durations are positive, and its end never passes the main
timeline. These functions are pure: the application write boundary calls them when a
Director Stage document enters or changes project state, and the read model calls them
to report a stored track. Nothing here sorts, compacts or repairs the blocks it is given.
"""
from decimal import Decimal
from math import floor, isfinite
from uuid import UUID

from opendirector.domain.creation.commands import DirectorStoryboardBlock, DirectorStoryboardState
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.storyboard_errors import STORYBOARD_MESSAGES, StoryboardIssueCode

# The stored interval checks use this tolerance; the guard judges against the same line
# so a document it accepts is never rejected later by the model.
STORYBOARD_TIME_TOLERANCE = 1e-8
# Duration of an appended block when at least this much main-timeline time remains.
STORYBOARD_DEFAULT_SECONDS = 2.0


def normalize_storyboard_time(value: float) -> float:
    """Seconds rounded to milliseconds: half toward positive infinity, as JavaScript's Math.round.

    Both runtimes first form the same double ``value * 1000``. Rounding that exact value
    with decimals avoids Python's banker's ``round``, which sends 1000.5 down to 1000
    where JavaScript sends it up to 1001.
    """
    scaled = value * 1000
    return floor(Decimal(scaled) + Decimal(0.5)) / 1000 if isfinite(scaled) else value


def storyboard_rejection(code: StoryboardIssueCode, object_id: UUID | None = None,
                         index: int | None = None) -> ContractError:
    """A rejection carrying the Chinese catalog copy; the presentation boundary selects the language by code."""
    return ContractError(code, STORYBOARD_MESSAGES[code][0], object_id,
                         field=None if index is None else f'data.shots.{index}')


def storyboard_issue(shots, duration, camera_ids, *, object_id: UUID | None = None) -> ContractError | None:
    """The first continuity violation of a shot list, or None when the list is continuous.

    ``shots`` is read in stored order and never changed. Times are judged after
    millisecond normalization, so float noise is neither a gap nor an overlap and a
    duration that rounds to nothing is not positive. The caller decides whether a
    returned issue rejects a write or is reported for a stored track.
    """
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
    """Place consecutive blocks from zero, preserving identities and stored durations."""
    start = 0.0
    packed = []
    for shot in shots:
        packed.append({**shot, 'start': start})
        start = normalize_storyboard_time(start + normalize_storyboard_time(shot['duration']))
    return packed


def delete_storyboard_blocks(shots, block_ids):
    """Remove blocks in stored time order; packing applies the cumulative ripple."""
    return (shot for shot in shots if shot['id'] not in block_ids)


def storyboard_end(shots):
    if not shots:
        return 0.0
    last = shots[-1]
    return normalize_storyboard_time(normalize_storyboard_time(last['start']) + normalize_storyboard_time(last['duration']))


def appended_block(shots, duration):
    """Start and duration of the block appended to a continuous shot list.

    Returns None when no positive usable time remains. A block lasts
    ``STORYBOARD_DEFAULT_SECONDS`` and takes all of the remaining time when less than
    that is left. The remainder is normalized first, because the block is stored in
    milliseconds; when rounding it up would run past a main duration that itself has
    sub-millisecond precision, the block gives one millisecond back instead of
    exceeding the main timeline.
    """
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
    """The Storyboard of one stored document, reported exactly as stored.

    Blocks are listed in stored order with their stored times; nothing is sorted, compacted
    or normalized here. ``canAppend`` is False with the stable reason when the stored track
    is not continuous or no positive usable time remains.
    """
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
