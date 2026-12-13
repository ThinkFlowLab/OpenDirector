"""Declared capabilities and delivered availability are separate facts."""
from copy import deepcopy
from typing import Any

from opendirector_contracts import ContractError

from .modules.canvas.types import NodeTypeRegistry

RUNTIME = "urn:opendirector:contracts:v1:runtime#/$defs/"


def availability(available: bool, milestone: str | None = None) -> dict[str, Any]:
    return {"available": available, "reason": None if available else "not_implemented",
            "plannedMilestone": milestone}


class CapabilityCatalog:
    def __init__(self, nodes: NodeTypeRegistry, available_commands=(), *, editors=None):
        self.nodes = nodes
        self.available_commands=set(available_commands)
        from .modules.canvas.editors import builtin_document_editors
        self.editors=editors or builtin_document_editors()
        self._capabilities = [
            {"key": "project.delta", "kind": "query", "schemaRef": "urn:opendirector:contracts:v1:sync#/$defs/DeltaQuery",
             "availability": availability(True)},
            {"key": "project.snapshot", "kind": "query", "schemaRef": "urn:opendirector:contracts:v1:sync#/$defs/SnapshotQuery",
             "availability": availability(True)},
            {"key": "project.changes", "kind": "query", "schemaRef": "urn:opendirector:contracts:v1:sync#/$defs/ChangesQuery",
             "availability": availability(True)},
            {"key": "system.health", "kind": "query", "schemaRef": RUNTIME + "HealthResponse",
             "availability": availability(True)},
            {"key": "capabilities.list", "kind": "query", "schemaRef": RUNTIME + "CapabilityCatalog",
             "availability": availability(True)},
            {"key": "operation.get", "kind": "query", "schemaRef": "urn:opendirector:contracts:v1:commands#/$defs/OperationQuery",
             "availability": availability(bool(available_commands), "M1-03" if not available_commands else None)},
        ]
        for key,kind,schema in [('skill.list','query','ListRequest'),('skill.get','query','GetRequest'),('skill.action','command','Action'),('skill.preview','query','ImportPreviewRequest'),('skill.export','query','ExportRequest')]:
            self._capabilities.append(dict(key=key,kind=kind,schemaRef='urn:opendirector:contracts:v1:skills#/$defs/'+schema,availability=availability(True)))
        for key,kind,schema in [('motion_library.list','query','ListRequest'),('motion_library.get','query','GetRequest'),('motion_library.preview','query','SavePreviewRequest'),('motion_library.save','command','SaveRequest'),('motion_library.delete','command','DeleteRequest')]:
            self._capabilities.append(dict(key=key,kind=kind,schemaRef='urn:opendirector:contracts:v1:motion-library#/$defs/'+schema,availability=availability(True)))
        declaration = nodes.catalog.schema("urn:opendirector:contracts:v1:commands#/$defs/Command")
        for branch in declaration["oneOf"]:
            if '$ref' in branch:
                reference=branch['$ref']
                branch = nodes.catalog.schema('urn:opendirector:contracts:v1:commands'+reference if reference.startswith('#') else reference)
            name = branch["properties"]["command"]["const"]
            self._capabilities.append({"key": name, "kind": "command",
                "schemaRef": "urn:opendirector:contracts:v1:commands#/$defs/Command",
                "availability": availability(name in available_commands, None if name in available_commands else "M2+")})
        from .modules.canvas.queries import QUERIES,CANVAS
        for key,name in QUERIES.items():
            self._capabilities.append({'key':key,'kind':'query','schemaRef':CANVAS+name+'Query',
                'availability':availability('node.create' in self.available_commands,'M2-01' if 'node.create' not in self.available_commands else None)})
        from .modules.assets.queries import QUERIES as ASSETS,FILES
        from .modules.jobs.queries import QUERIES as JOB_QUERIES,JOBS
        for key,name in JOB_QUERIES.items():
            self._capabilities.append({'key':key,'kind':'query','schemaRef':JOBS+name+'Query','availability':availability(True)})
        for key,name in ASSETS.items():
            self._capabilities.append({'key':key,'kind':'query','schemaRef':FILES+name+'Query','availability':availability(True)})
        for key,kind,name in [('web.status','query','StatusResponse'),('web.request','query','Request'),('web.lookup','query','LookupRequest')]:
            self._capabilities.append({'key':key,'kind':kind,'schemaRef':'urn:opendirector:contracts:v1:web#/$defs/'+name,'availability':availability(True)})
        from .modules.assistant.rules import ASSISTANT, QUERIES as AGENT_QUERIES
        for key,name in AGENT_QUERIES.items():
            self._capabilities.append({'key':key,'kind':'query','schemaRef':ASSISTANT+name+'Query','availability':availability(True)})
        for key,name in [('agent.session.create','SessionCreateRequest'),('agent.session.draft','DraftSaveRequest'),('agent.run.submit','SubmitRequest'),('agent.run.stop','StopRequest'),
                         ('agent.run.reconcile','ReconcileRequest'),('agent.run.resume','ResumeRequest')]:
            self._capabilities.append({'key':key,'kind':'command','schemaRef':ASSISTANT+name,'availability':availability(True)})
        for key,name,kind in [('models.catalog','Catalog','query'),('models.action','Action','command'),('chat.send','ChatRequest','command'),('chat.state','ChatState','query'),('chat.cancel','CancelRequest','command')]:
            self._capabilities.append({'key':key,'kind':kind,'schemaRef':'urn:opendirector:contracts:v1:models#/$defs/'+name,'availability':availability(True)})

    def describe(self) -> dict[str, Any]:
        value = {"contractVersion": 1, 'projectFormats':[2], "nodeTypes": [
            {"definition": definition, "availability": availability(
                'node.create' in self.available_commands and ('initialBinding' in definition or definition.get('createCommand') in self.available_commands),
                None if 'node.create' in self.available_commands and ('initialBinding' in definition or definition.get('createCommand') in self.available_commands) else 'M2+')}
            for definition in self.nodes.definitions()], "capabilities": deepcopy(self._capabilities),
            'documentEditors':self.editors.definitions(self.available_commands)}
        self.nodes.catalog.validate(RUNTIME + "CapabilityCatalog", value)
        return value

    def require_available(self, key: str) -> None:
        capability = next((c for c in self._capabilities if c["key"] == key), None)
        if capability is None or not capability["availability"]["available"]:
            raise ContractError("CAPABILITY_UNAVAILABLE", key)
