"""Portable inline references. Plain inputs are projections, never a second draft."""

from typing import Annotated, Literal
from uuid import UUID

from opendirector.domain.rule_facts import PROMPT_MAX_LENGTH, REFERENCE_CONTENT_PARTS

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class TextPart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    type: Literal['text']
    text: str = Field(max_length=PROMPT_MAX_LENGTH)


class ReferencePart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    type: Literal['reference']
    assetId: UUID
    binding: Literal["asset"] | None = Field(default=None, exclude_if=lambda value: value is None)
    referenceId: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    transmission: Literal["context_only"] | None = Field(default=None, exclude_if=lambda value: value is None)
    sourceRole: str | None = Field(default=None, max_length=100, exclude_if=lambda value: value is None)
    nodeId: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    name: str = Field(min_length=1, max_length=255)
    fingerprint: str | None = Field(default=None, max_length=1000)


ReferenceContent = Annotated[list[Annotated[TextPart | ReferencePart, Field(discriminator='type')]], Field(max_length=REFERENCE_CONTENT_PARTS)]
content_adapter = TypeAdapter(ReferenceContent)


def project_content(content, *, speech=False, reference_labels=None):
    """Accept JSON or validated parts; retain first-mention ordering for providers."""
    parts = content_adapter.validate_python(content)
    references, text = {}, []
    for part in parts:
        if part.type == 'text':
            text.append(part.text)
        else:
            if part.transmission == 'context_only':
                continue
            asset_id = str(part.assetId)
            number = references.setdefault(asset_id, len(references) + 1)
            if not speech:
                label = reference_labels.get(asset_id) if reference_labels else None
                text.append(label if label is not None else f'［参考{number}：{part.name}］')
    prompt = ''.join(text)
    if speech:
        prefix, has_reference = '', False
        for part in parts:
            if part.type == 'reference':
                has_reference = True
                continue
            line, newline, _ = part.text.partition('\n')
            prefix += line
            if newline:
                if has_reference and not prefix.strip():
                    prompt = prompt[len(prefix) + 1:]
                break
    if len(prompt) > PROMPT_MAX_LENGTH:
        raise ValueError(f'正文最多 {PROMPT_MAX_LENGTH} 字')
    return prompt, list(references)


def format_text_reference_context(index: int, name: str, body: str, *, mentioned: bool = False) -> str:
    return f'\n\n参考{index}：{name}\n{body}' if mentioned else f'\n\n{body}'


def expand_prompt_text(prompt: str, *, prompt_content=None, reference_labels=None, text_contexts=()) -> str:
    """Expand inline prompt references and connected text-reference bodies."""
    if prompt_content is not None:
        if reference_labels is not None and all(hasattr(part, 'type') for part in prompt_content):
            base = ''.join(
                part.text if part.type == 'text' else reference_labels.get(str(part.referenceId), '')
                for part in prompt_content
            )
        else:
            base = project_content(prompt_content, reference_labels=reference_labels)[0]
    else:
        base = prompt
    expanded = base + ''.join(text_contexts)
    return expanded.lstrip() if not base.strip() else expanded
