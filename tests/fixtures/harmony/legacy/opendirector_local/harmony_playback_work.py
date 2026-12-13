"""Explicitly owned, real render used only for 4D stop and host-exit checks."""
import time
from .harmony_timeline import TimelineValidation
from .harmony_media_edits import MediaEditValidation
from opendirector_backend.modules.timeline.rules import TICKS
from opendirector_contracts import ContractError


class PlaybackWorkProbe(TimelineValidation):
    def __init__(self,runtime,bundle):
        MediaEditValidation.__init__(self,runtime,bundle,stage='4D-work',directory='media-4d-work')
        self.requested_mode=None

    def read(self):
        value=MediaEditValidation.read(self);value['scope']='owned-render-stop-exit-probe';return value

    def start_probe(self,request_id,mode,work):
        if self.runtime.media_faults is None:raise ContractError('CAPABILITY_UNAVAILABLE','未装配固定受控退出检查。')
        if mode not in {'cancel','exit'}:raise ContractError('INVALID_ARGUMENT','Unknown playback work probe')
        with self.lock:
            if self.report and self.report['requestId']==request_id and self.report.get('mode')!=mode:
                raise ContractError('REQUEST_ID_REUSED','原停止检查参数不同。')
            self.requested_mode=mode
            return super().start(request_id,work)

    def _launch(self,work,resuming):
        self.report.setdefault('mode',self.requested_mode);self._persist();super()._launch(work,resuming)

    def _run(self):
        mode=self.report['mode']
        if not self.report['projectId']:
            receipt=self._command('project','project.create',dict(name='4D 停止与退出 · '+self.report['requestId'][:8]),project_id=False)
            self._require(receipt['outcome']=='applied',str(receipt))
            self.report.update(projectId=receipt['projectId'],fixture=dict(projectId=receipt['projectId'],status='preparing',items=[]));self._persist()
        self._case('owned-source',lambda:self._import(self.bundle/'fixtures/image.png','image','small'))
        nid=self._timeline('probe');clip=self._add('probe/source',nid,'small')
        self._change('probe/duration',nid,dict(key='duration',clipId=clip['id'],duration=120*TICKS))
        jid=self._render('render/probe',nid,'cancel_child');fault=self.runtime.media_faults.states[self._identity('render/probe')]
        self._wait_fault(fault,30)
        self._require(fault.children and any(c.poll() is None for c in fault.children),'受控渲染子进程尚未运行')
        with self.lock:
            self.report.update(jobId=jid,ownedChildPids=[c.pid for c in fault.children],phase='ready-to-exit' if mode=='exit' else 'cancelling');self._persist()
        if mode=='cancel':
            self._control(jid,'cancel');observation=self._await(jid,'cancelled')
            deadline=time.monotonic()+5
            while any(c.poll() is None for c in fault.children) and time.monotonic()<deadline:time.sleep(.05)
            self._require(all(c.poll() is not None for c in fault.children) and not observation['task']['job']['outputs'],'取消后子进程仍运行或发布了半成片')
            with self.lock:
                self.report.update(status='finished',passed=True,phase='completed',finishedAt=time.time(),childrenReaped=True,childResults=[dict(pid=c.pid,returnCode=c.returncode) for c in fault.children]);self._persist()
        else:
            # No automatic rerun. Closing the host interrupts this original Job;
            # the lifecycle observer records resource counts after shutdown.
            self._await(jid,timeout=180)
            raise RuntimeError('退出检查等待已结束，尚未观察到宿主退出；请保留原记录，不作为退出通过。')
