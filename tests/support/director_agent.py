import asyncio
from uuid import uuid4

from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs


def agent_project(tmp_path, name):
    projects = CreationProjects(LocalProjects(tmp_path))
    pid, turn, session = uuid4(), uuid4(), str(uuid4())
    assert projects.execute(parse_command(dict(projectId=pid, commandId=uuid4(), type='project.create',
                                               payload=dict(name=name)))).status == 'applied'
    projects.open(pid, session)
    with projects.local.transaction() as db:
        directory, _, _ = projects._load(db, pid)
    business = AgentTools(projects, None, ModelConfigs(tmp_path))
    run = RunContext(runtime='codex', project_id=pid, turn_id=turn, session=session,
                     directory=directory, config=None, messages=[], selected_skills=[])
    return business, run, projects


def call(business, run, call_id, kind, payload, versions=()):
    gateway = ToolGateway(business, run)

    async def run_call():
        response = await gateway.call(call_id, 'execute_command', {
            'type': kind, 'payload': payload,
            **({'expectedVersions': [dict(objectType=entry[0], id=str(entry[1]), revision=entry[2])
                                     for entry in versions]} if versions else {})})
        await gateway.close()
        return response

    return asyncio.run(run_call())


def versions(*pairs):
    return [(kind, value.id, value.revision) for kind, value in pairs]
