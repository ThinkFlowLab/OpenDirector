from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .base import Contract, Identifier, Positive, PositiveInt, Revision


class DirectorOutputPlan(Contract):
    simplifyPeople: bool = Field(default=False, strict=True, exclude_if=lambda value: not value, description="Render built-in people as simple figures.")
    cameraSource: Literal['camera', 'storyboard'] = Field(description='Camera selection strategy fixed for this render.')
    cameraId: Identifier | None = Field(default=None, description='Camera rig fixed for a camera render; omitted for storyboard renders.')
    width: PositiveInt = Field(description='Expected output width in pixels.')
    height: PositiveInt = Field(description='Expected output height in pixels.')
    durationSeconds: Positive = Field(description='Expected output duration in seconds.')
    frameRate: Positive = Field(description='Expected output frames per second.')

    @model_validator(mode='after')
    def camera_selection(self):
        if self.cameraSource == 'camera' and self.cameraId is None:
            raise ValueError('Camera renders require a camera ID. 相机渲染需要相机 ID。')
        if self.cameraSource == 'storyboard' and self.cameraId is not None:
            raise ValueError('Storyboard renders cannot select a camera ID. 分镜渲染不能选择相机 ID。')
        return self


class DirectorRenderEvidence(Contract):
    acceptedProjectCursor: PositiveInt = Field(description='Event cursor of the accepted project snapshot.')
    sourceEditorId: UUID = Field(description='Editable Director Stage document fixed at acceptance.')
    sourceEditorRevision: Revision = Field(description='Source stage revision fixed at acceptance.')
    plan: DirectorOutputPlan = Field(description='The accepted camera strategy, output size, duration and frame rate.')
