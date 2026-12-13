"""Read-only public queries; querying never opens or acquires a project session."""
from opendirector_contracts import ContractError

SYNC = 'urn:opendirector:contracts:v1:sync#/$defs/'


class ProjectQueries:
    def __init__(self, projects, commands,*,content=None,types=None,assets=None,editors=None,jobs=None,generation=None,video_frames=None,motion_renders=None,motion_recovery=None,motion_inspections=None,timeline_renders=None):
        self.projects, self.commands = projects, commands
        self.content=content
        self.types=types
        self.assets=assets
        self.editors=editors
        self.jobs=jobs
        self.generation=generation
        self.video_frames=video_frames
        self.motion_renders=motion_renders
        self.motion_recovery=motion_recovery
        self.motion_inspections=motion_inspections
        self.timeline_renders=timeline_renders
        self.catalog = projects.store.registry.catalog

    def execute(self, query):
        if not isinstance(query, dict):
            raise ContractError('INVALID_ARGUMENT', 'Query must be a JSON object')
        kind = query.get('query')
        if kind in {'motion.inspect_plan','motion.inspection'}:
            prefix='urn:opendirector:contracts:v1:motion#/$defs/'
            key='InspectPlan' if kind=='motion.inspect_plan' else 'Inspection'
            self.catalog.validate(prefix+key+'Query',query)
            if self.motion_inspections is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
            state=self.projects.read(query['projectId'])
            data=(self.motion_inspections.plan if key=='InspectPlan' else self.motion_inspections.result)(state,query['payload'])
            return self.catalog.validate(prefix+key+'Response',dict(contractVersion=1,projectId=query['projectId'],changeCursor=state['changeCursor'],**data))
        if kind=='motion.repair_plan':
            prefix='urn:opendirector:contracts:v1:motion#/$defs/'
            self.catalog.validate(prefix+'RepairPlanQuery',query)
            if self.motion_recovery is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
            state=self.projects.read(query['projectId'])
            value=dict(contractVersion=1,projectId=query['projectId'],changeCursor=state['changeCursor'],
                       **self.motion_recovery.plan(state,query['payload']))
            return self.catalog.validate(prefix+'RepairPlanResponse',value)
        if kind == 'project.delta':
            self.catalog.validate(SYNC+'DeltaQuery',query)
            pid=query['projectId'];after=query['payload']['after']
            state=self.projects.read(pid);batch=self.projects.changes(pid,after,256)
            value={'contractVersion':1,'projectId':pid,'after':after,'cursor':state['changeCursor'],
                   'status':'resync_required','patch':None,'removed':[]}
            if batch['status']=='ok' and batch['cursor']==batch['headCursor']==state['changeCursor']:
                registry=self.projects.store.registry
                names={d['recordType']:d['collection'] for d in registry.definitions()}
                identities={}
                for change_set in batch['changes']:
                    for change in change_set['changes']:
                        if change['objectType']=='project':continue
                        name=names.get(change['objectType'])
                        if name is None:return self.catalog.validate(SYNC+'DeltaResponse',value)
                        identities.setdefault(name,set()).add(change['id'])
                patch=registry.empty(state['project']);patch['changeCursor']=state['changeCursor']
                for name,ids in identities.items():
                    patch[name]=[row for row in state[name] if row['id'] in ids]
                    present={row['id'] for row in patch[name]}
                    value['removed'].extend({'collection':name,'id':i} for i in sorted(ids-present))
                value.update(status='ok',patch=patch)
            return self.catalog.validate(SYNC+'DeltaResponse',value)
        if kind in {'job.list','job.get','job.wait'} and self.jobs:return self.jobs.execute(query)
        if kind in {'history.list','history.status'}:
            from ..canvas.history import query as history_query
            return history_query(self.projects, query)
        if kind == 'operation.get':
            return self.commands.operation(query)
        if kind == 'project.snapshot':
            self.catalog.validate(SYNC + 'SnapshotQuery', query)
            value = {'contractVersion': 1, 'projectId': query['projectId'],
                     'state': self.projects.read(query['projectId'])}
            return self.catalog.validate(SYNC + 'SnapshotResponse', value)
        if kind == 'project.changes':
            self.catalog.validate(SYNC + 'ChangesQuery', query)
            return self.projects.changes(query['projectId'], **query['payload'])
        from ..assets.queries import QUERIES as ASSET_QUERIES,execute as asset_query
        if kind in ASSET_QUERIES:return asset_query(self.projects,query,publication=self.assets)
        from ..canvas.queries import QUERIES,execute
        if kind in QUERIES:return execute(self.projects,self.commands,query,content=self.content,types=self.types,editors=self.editors,generation=self.generation,motion_renders=self.motion_renders,timeline_renders=self.timeline_renders)
        raise ContractError('CAPABILITY_UNAVAILABLE', str(kind))
