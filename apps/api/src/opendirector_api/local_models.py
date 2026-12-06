"""Local deployment controls share the Host's normal local-request protection."""
from uuid import UUID
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field


class DeploymentInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    recipeId: str = Field(min_length=1, max_length=100)


def local_model_routes(service):
    router = APIRouter(prefix='/api/local-models')

    @router.get('')
    async def status():
        return service.status()

    @router.post('', status_code=202)
    async def deploy(value: DeploymentInput):
        return dict(service.deploy(value.recipeId))

    @router.post('/{deployment_id}/start', status_code=202)
    async def start(deployment_id: UUID):
        record = service.record(str(deployment_id))
        return dict(service.deploy(record['recipeId']))

    @router.post('/{deployment_id}/stop', status_code=204)
    async def stop(deployment_id: UUID):
        await service.stop(str(deployment_id))

    @router.delete('/{deployment_id}', status_code=204)
    async def remove(deployment_id: UUID):
        await service.remove(str(deployment_id))

    return router
