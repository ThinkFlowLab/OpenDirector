"""Local work admission, project recovery, and resource lifetime."""
from contextlib import contextmanager
from threading import Condition,Thread
from uuid import uuid4
from time import monotonic

from opendirector_contracts import ContractError
from opendirector_connection.discovery import data_key
from .security import SessionAuthority

HOST='urn:opendirector:contracts:v1:host#/$defs/'


class HostLifecycle:
    def __init__(self,runtime,*,url=None,dev_origins=(),workspace=None):
        self.runtime,self.url,self.dev_origins,self.workspace=runtime,url,set(dev_origins),workspace
        self.instance_id=str(uuid4())
        self.data_key=data_key(runtime.paths.application_paths())
        self.auth=SessionAuthority(self.instance_id)
        self.assets=getattr(runtime,"assets",None)
        self.recycle=getattr(runtime,"recycle",None)
        self.jobs=getattr(runtime,"jobs",None)
        self.agent=getattr(runtime,"agent_engine",None)
        self.processes=getattr(runtime,"processes",None)
        self.state='ready'
        self._condition=Condition()
        self._requests=self._work=0
        self._exclusive=False
        self.issues=[]
        self.recovery={}
        self.project_ids=set()
        self.last_project_id=None
        self._startup_current=None
        self.recent_project_ids=[]
        self.pending_start_project_ids=set()
        self.stop_callback=lambda:None
        self.ready_callback=lambda:None
        self.stopping_callback=lambda:None
        self._process_stop=None
        self.startup_callback=None
        self._startup_restoring=False
        self.observers=[]
        self._last_activity=monotonic()
        from .project_loading import ProjectLoading
        self.loading=ProjectLoading(self)
        runtime.projects.on_open=self._opened
        runtime.projects.on_close=self._closed

    def observe(self,event):
        # Diagnostics must never prevent shutdown or change host state.
        for callback in tuple(self.observers):
            try:callback(event,self)
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Lifecycle observer failed during %s',event)

    def allowed_origins(self,host,scheme):
        if self.url:
            from urllib.parse import urlsplit
            port=urlsplit(self.url).port
            values={self.url,f'http://localhost:{port}'}
        else:values={scheme+'://'+host}
        return values|self.dev_origins

    def _admissible(self):
        if self.state!='ready':raise ContractError('HOST_'+self.state.upper(),'Local workbench is '+self.state)
        if self._exclusive:raise ContractError('PROJECT_BUSY','画布正在完成回收操作，请稍后重试。')

    def admit_request(self,*,foreground=True):
        with self._condition:
            self._admissible();self._requests+=1
            if foreground:self._last_activity=monotonic()

    def release_request(self):
        with self._condition:self._requests-=1;self._condition.notify_all()

    def work(self,function,*args,**kwargs):
        # Count the worker itself, even if its HTTP caller disconnects or is cancelled.
        with self._condition:
            self._admissible();self._work+=1;self._last_activity=monotonic()
        try:return function(*args,**kwargs)
        finally:
            with self._condition:self._work-=1;self._last_activity=monotonic();self._condition.notify_all()

    def exclusive_work(self,function,*args,**kwargs):
        with self._condition:
            self._admissible()
            if self._work or self._requests>1 or (self.agent.active_count if self.agent else 0):
                raise ContractError('PROJECT_BUSY','存在正在保存、读取或执行的工作，请稍后重试删除。')
            self._exclusive=True;self._work+=1
        try:
            self.loading.discard()
            return function(*args,**kwargs)
        finally:
            with self._condition:
                self._exclusive=False;self._work-=1;self._condition.notify_all()

    def _save_workspace(self):
        if self.workspace:self.workspace.save({'formatVersion':1,'projectIds':sorted(self.project_ids),
            'lastProjectId':self.last_project_id,'recentProjectIds':self.recent_project_ids,
            'pendingStartProjectIds':sorted(self.pending_start_project_ids)})

    def _opened(self,project_id,session):
        old=self.state
        if old=='ready':self.state='recovering'
        try:
            if self.assets is None:
                raise ContractError("CAPABILITY_UNAVAILABLE","Project restoration requires the asset module")
            options={'resume':True}
            if self._startup_restoring and self.startup_callback:
                options['on_progress']=lambda **info:self.startup_progress('project-content',projectId=project_id,**info)
            report=self.assets.recover(project_id,self.runtime.commands,**options)
            self.recovery[project_id]=report
            self.issues=[item for item in self.issues if item['projectId']!=project_id]
            for code in sorted({item['code'] or 'PUBLICATION_REJECTED' for item in report['items'] if item['status'] in {'issue','rejected'}}):
                self.issues.append({'code':code,'projectId':project_id})
            self.project_ids.add(project_id)
            self._save_workspace()
        finally:
            if self.state=='recovering':self.state=old

    def _closed(self,project_id):
        if self.state not in {'stopping','stopped'}:
            self.project_ids.discard(project_id);self.recovery.pop(project_id,None);self._save_workspace()
            self.issues=[item for item in self.issues if item['projectId']!=project_id]

    def startup_progress(self,step,**info):
        if self.startup_callback:self.startup_callback(step=step,**info)

    def restore(self):
        with self._condition:
            if self.state in {'stopping','stopped'}:return
            self.state='recovering'
            self._startup_restoring=True
        self.startup_progress('recovery-start')
        try:
            self.startup_progress('recycle')
            if self.recycle:self.recycle.recover()
            self.startup_progress('workspace')
            if self.workspace:
                try:
                    value=self.workspace.load()
                    self.project_ids=set(value['projectIds'])
                    self.last_project_id=value.get('lastProjectId')
                    self.recent_project_ids=value.get('recentProjectIds',[])
                    self.pending_start_project_ids=set(value.get('pendingStartProjectIds',[]))
                except ContractError as error:self.issues.append({'code':error.code,'projectId':None})
            self.project_ids={identity for identity in self.project_ids if not (self.recycle and self.recycle.is_trashed(identity))}
            self.recent_project_ids=[identity for identity in self.recent_project_ids if not (self.recycle and self.recycle.is_trashed(identity))]
            if self.last_project_id and (self.recycle and self.recycle.is_trashed(self.last_project_id)):self.last_project_id=None
            listing=self.runtime.projects.list_projects()
            available={p['id'] for p in listing['projects']}
            for item in listing['issues']:
                if item['directory'] in self.project_ids:
                    self.issues.append({'projectId':item['directory'],'code':item['code']})
            current=next((pid for pid in [self.last_project_id,*self.recent_project_ids,*sorted(self.project_ids)]
                          if pid in available and pid in self.project_ids),None)
            self._startup_current=current
            agents=self.loading.agent_projects()
            identities=([current] if current else [])+sorted(pid for pid in available if pid!=current and self.loading.necessary(pid,agents))
            for index,identity in enumerate(identities):
                if self.state in {'stopping','stopped'}:return
                self.startup_progress('project-open',projectId=identity,index=index+1,total=len(identities))
                try:self.runtime.projects.open(identity)
                except (ContractError,OSError) as error:
                    self.issues.append({'code':getattr(error,'code','PROJECT_IO_ERROR'),'projectId':identity})
            self.startup_progress('scheduler-start')
            # Serialize the final scheduler admission with begin_stop. A stop
            # received during startup must never restart a fenced coordinator.
            with self._condition:
                if self.jobs and self.state=='recovering':self.jobs.start()
        except BaseException:
            if self.state not in {'stopping','stopped'}:self.state="failed"
            raise
        finally:
            if self.state=='recovering':self.state='ready'
            self._startup_restoring=False
            self.startup_progress('recovery-finished',state=self.state,issueCount=len(self.issues))

    def open_project(self,identity,*,explicit=True):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        session=self.runtime.projects.open(identity)
        if identity not in self.recovery:self._opened(identity,session)
        if explicit:
            with self.loading.condition:self.loading.explicit.add(identity)
        value={'contractVersion':1,'project':session.snapshot()['project'],'recovery':self.recovery[identity]}
        return self.runtime.nodes.catalog.validate(HOST+'ProjectOpened',value)

    def close_project(self,identity):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        with self._condition:
            self._admissible()
            if self._requests or self._work:raise ContractError('PROJECT_BUSY','Wait for current requests before closing the project')
            if self.jobs and self.jobs.has_pending(identity):raise ContractError('PROJECT_BUSY','画布仍有后台任务或待核对的执行。')
            if self.agent and self.agent.has_pending(identity):raise ContractError('PROJECT_BUSY','画布仍有 Agent 运行。')
            self.loading.discard(identity)
            self.runtime.projects.close(identity)
            self.loading.explicit.discard(identity)
            self._closed(identity)
        return {'contractVersion':1,'projectId':identity,'closed':True}

    def liveness(self,challenge):
        # This management response must never wait for project, job or Agent locks.
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',challenge)
        with self._condition:
            value={'contractVersion':1,'instanceId':self.instance_id,'dataKey':self.data_key,
                'state':self.state,'challenge':challenge}
        return self.runtime.nodes.catalog.validate(HOST+'HostLiveness',value)

    def status(self):
        with self._condition:
            value={'contractVersion':1,'instanceId':self.instance_id,'dataKey':self.data_key,'state':self.state,
                'activeRequests':self._requests,'activeWork':self._work,
                'openProjects':self.runtime.projects.open_ids(),'issues':list(self.issues)}
        # Business telemetry can wait for coordinator locks. Do not hold the
        # admission/lifecycle lock while collecting it (or run this on the HTTP loop).
        value['activeWork']+=(self.jobs.active_count if self.jobs else 0)+(self.agent.active_count if self.agent else 0)
        value['issues']+=list(self.jobs.issues) if self.jobs else []
        return self.runtime.nodes.catalog.validate(HOST+'HostStatus',value)

    def begin_stop(self):
        with self._condition:
            if self.state in {'stopping','stopped'}:return
            self.state='stopping'
            if self.recycle:self.recycle.emptying.request_stop()
            def clean_processes():
                self.observe('stopping')
                try:self.stopping_callback()
                finally:
                    # Fence and checkpoint task callbacks before terminating children.
                    try:
                        self.loading.close()
                        if self.agent:self.agent.close()
                        archives=getattr(self.runtime,'project_archives',None)
                        if archives:archives.close()
                        if self.jobs:self.jobs.begin_stop()
                    finally:
                        if self.processes:self.processes.shutdown()
                        if self.jobs:self.jobs.stop(timeout=2)
            self._process_stop=Thread(target=clean_processes,name='opendirector-process-shutdown')
            self._process_stop.start()

    def request_stop(self):
        self.begin_stop();self.stop_callback()

    def finish(self):
        self.begin_stop()
        if self._process_stop:self._process_stop.join()
        if self.recycle:self.recycle.emptying.close()
        with self._condition:
            while self._work or self._requests or (self.agent.active_count if self.agent else 0):self._condition.wait(timeout=1)
        self.runtime.projects.close_all()
        self.state='stopped'
        self.observe('stopped')
