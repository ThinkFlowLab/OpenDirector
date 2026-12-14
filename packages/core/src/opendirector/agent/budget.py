"""Input-size budget for one agent turn."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os

from opendirector.domain.projects import ProjectError

DEFAULT_CONTEXT_BUDGET_BYTES = 8 * 1024 * 1024
OUTPUT_RESERVE_BYTES = 64 * 1024
GATEWAY_REQUEST_LIMIT_BYTES = 48 * 1024 * 1024
BUDGET_ENV = 'OPENDIRECTOR_CONTEXT_BUDGET_BYTES'


@dataclass(frozen=True)
class ContextEstimate:
    bytes: int
    tokens: int


class ContextBudgetError(ProjectError):
    """A turn whose last message alone cannot fit the input budget."""

    def __init__(self, message: str, stats: dict):
        super().__init__(message, 413, code='context_budget_exceeded')
        self.stats = stats


def context_budget_bytes() -> int:
    """Return the per-turn input byte budget, below the model gateway limit."""
    ceiling = GATEWAY_REQUEST_LIMIT_BYTES - OUTPUT_RESERVE_BYTES
    raw = os.environ.get(BUDGET_ENV)
    if not raw:
        return min(DEFAULT_CONTEXT_BUDGET_BYTES, ceiling)
    try:
        configured = int(raw)
    except ValueError:
        return min(DEFAULT_CONTEXT_BUDGET_BYTES, ceiling)
    if configured <= 0:
        return min(DEFAULT_CONTEXT_BUDGET_BYTES, ceiling)
    return min(configured, ceiling)


def estimate_context(messages: list[dict]) -> ContextEstimate:
    """Measure the authoritative context as UTF-8 JSON for a fresh runtime."""
    size = len(json.dumps(messages, ensure_ascii=False).encode('utf-8'))
    return ContextEstimate(bytes=size, tokens=size // 4)


def _oldest_turn(messages: list[dict], index: int) -> int:
    if len(messages) - index <= 1:
        return 0
    if messages[index].get('role') == 'user' and messages[index + 1].get('role') == 'assistant':
        return 2
    return 1


def _drop_boundaries(messages: list[dict]) -> list[int]:
    boundaries, index = [0], 0
    while count := _oldest_turn(messages, index):
        if count >= len(messages) - index:
            break
        index += count
        boundaries.append(index)
    return boundaries


def _omitted_note(turns: int) -> str:
    label = 'turn' if turns == 1 else 'turns'
    return f'Earlier {turns} {label} omitted to fit the context budget.'


def _format_bytes(size: int) -> str:
    if size < 1024 * 1024:
        return f'{size / 1024:.0f} KB'
    return f'{size / 1048576:.1f} MB'


def fit_context(messages: list[dict], *, budget: int | None = None,
                reserve: int = 0) -> tuple[list[dict], dict]:
    """Drop the oldest complete turns until the input fits, keeping the last message."""
    limit = context_budget_bytes() if budget is None else budget
    reserved = max(0, reserve)
    sizes = [len(json.dumps(message, ensure_ascii=False).encode('utf-8')) for message in messages]
    prefix = [0]
    for size in sizes:
        prefix.append(prefix[-1] + size)
    total = prefix[-1] + 2 * len(sizes) if sizes else 2
    boundaries = _drop_boundaries(messages)
    low, high = 0, len(boundaries) - 1
    while low < high:
        middle = (low + high) // 2
        dropped = boundaries[middle]
        if total - prefix[dropped] - 2 * dropped + reserved <= limit:
            high = middle
        else:
            low = middle + 1
    omitted = low
    while True:
        selected = [dict(message) for message in messages[boundaries[omitted]:]]
        if omitted and selected:
            note = _omitted_note(omitted)
            last = selected[-1]
            content = last.get('content')
            last['content'] = note if content is None else f'{note}\n{content}'
        estimate = estimate_context(selected)
        if estimate.bytes + reserved <= limit or omitted == len(boundaries) - 1:
            break
        omitted += 1
    stats = {'bytes': estimate.bytes, 'tokensEstimate': estimate.tokens,
             'omittedTurns': omitted, 'reserve': reserved, 'limit': limit}
    if estimate.bytes + reserved > limit:
        raise ContextBudgetError(
            f'本轮上下文约 {_format_bytes(estimate.bytes)}，超过请求预算 {_format_bytes(limit)}。'
            '请新建对话、减少引用或附件，或清理已归档对话后重试。', stats)
    return selected, stats
