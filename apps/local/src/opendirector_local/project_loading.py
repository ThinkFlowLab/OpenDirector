"""Idle, bounded preparation using the existing SQLite and asset validators."""
from collections import OrderedDict
from threading import Condition, Event, Thread, current_thread
from time import monotonic, sleep
from sys import getsizeof

from opendirector_contracts import ContractError


class PreparationCancelled(Exception):
    pass


def snapshot_bytes(value, checkpoint=lambda:None):
    seen=set();stack=[value];size=0
    while stack:
        if len(seen)%256==0:checkpoint()
        item=stack.pop();identity=id(item)
        if identity in seen:continue
        seen.add(identity);size+=getsizeof(item)
        if isinstance(item,dict):stack.extend(item.keys());stack.extend(item.values())
        elif isinstance(item,(list,tuple)):stack.extend(item)
    return size


class ProjectLoading:
    def __init__(self, host, *, idle_seconds=3, max_projects=3, max_bytes=64*1024**2):
        self.host=host;self.projects=host.runtime.projects
        self.idle_seconds,self.max_projects,self.max_bytes=idle_seconds,max_projects,max_bytes
        self.condition=Condition();self.stop=Event();self.thread=None
        self.ready=OrderedDict();self.promoted=set();self.retired=set();self.skipped=set()
        self._sizes={}
        self.current=None;self.cancel=None;self.finished=None;self.clients={};self.explicit=set()
        self.projects.before_open=self.foreground
        self.projects.take_prepared=self.take

    def agent_projects(self):
        ledger=getattr(self.host.runtime,'assistant',None)
        if ledger is None:return set()
        with ledger.store.transaction() as db:
            return {row[0] for row in db.execute("SELECT DISTINCT project_id FROM runs WHERE status IN ('queued','running','waiting_jobs','reconciling','stopping','interrupted')")} if db else set()

    def necessary(self,pid,agents=None):
        """Discovery is conservative; it never certifies a project for execution."""
        try:
            if self.host.jobs and self.host.jobs.needs_recovery(pid):return True
            stage=self.projects.store.directory(pid)/'staging'
            if stage.exists():
                for path in stage.rglob('*'):
                    if path.is_symlink() or path.is_file() and path.suffix!='.lock':return True
            if self.host.recycle and self.host.recycle.ledger.unconfirmed(pid):return True
            if pid in (self.agent_projects() if agents is None else agents):return True
            return False
        except (ContractError,OSError,ValueError,TypeError):return True

    def _busy(self):
        h=self.host;now=monotonic()
        return (h.state!='ready' or h._exclusive or h._requests or h._work
            or monotonic()-h._last_activity<self.idle_seconds
            or bool(h.jobs and h.jobs.busy_hint) or bool(h.agent and h.agent.owned)
            or bool(getattr(h.runtime,'project_archives',None) and h.runtime.project_archives.running)
            or any(busy and expires>now for _,expires,busy,_ in tuple(self.clients.values())))

    def activity(self,value):
        now=monotonic()
        with self.condition:
            self.clients={key:row for key,row in self.clients.items() if row[1]>now}
            previous=self.clients.get(value['clientId'])
            if previous and value['sequence']<=previous[3]:return {'contractVersion':1}
            if previous is None and len(self.clients)>=64:return {'contractVersion':1}
            self.clients[value['clientId']]=(value['projectId'],now+120,value['busy'],value['sequence'])
            if value['busy']:self.host._last_activity=now
            self.condition.notify_all()
        return {'contractVersion':1}

    def selected(self,identity):
        with self.condition:
            self.host._startup_current=None
            self.retired.update(self.host.project_ids-{identity})
            self.skipped.discard(identity)
            self.condition.notify_all()

    def foreground(self,pid):
        with self.condition:
            self.promoted.add(pid)
            if self.current!=pid:return
            event=self.finished;self.condition.notify_all()
        # The worker uses no project-service, coordinator or admission lock.
        while not event.wait(.05):
            if self.stop.is_set():raise ContractError('HOST_STOPPING','宿主正在停止。')

    def take(self,pid):
        with self.condition:
            self.promoted.discard(pid)
            value=self.ready.pop(pid,None)
            return value[0] if value else None

    def _checkpoint(self,pid):
        with self.condition:
            while True:
                if self.stop.is_set() or self.cancel and self.cancel.is_set():raise PreparationCancelled()
                if pid in self.promoted:return
                now=monotonic();self.clients={key:row for key,row in self.clients.items() if row[1]>now}
                if not self._busy():break
                self.condition.wait(.05)
        # Yield between records and hash chunks instead of monopolising a core.
        sleep(.001)

    def start(self):
        with self.condition:
            if self.stop.is_set() or self.thread:return
            self.host._last_activity=monotonic()
            self.retired.update(self.host.project_ids-{self.host.last_project_id,self.host._startup_current})
            self.thread=Thread(target=self._loop,name='opendirector-idle-projects',daemon=True);self.thread.start()

    def _protected(self):
        now=monotonic()
        return ({self.host.last_project_id,self.host._startup_current}|self.explicit|self.promoted|
                {pid for pid,expires,_,_ in self.clients.values() if expires>now and pid})

    def _trim(self):
        with self.condition:
            protected=self._protected()
            ready={pid:size for pid,(_,size) in self.ready.items() if pid not in protected}
        # Only UI-retired sessions belong to this cache. Explicit CLI opens and
        # active project/task resources keep their original lifetime.
        states=self.projects.cached_states(self.retired-protected)
        self._sizes={pid:entry for pid,entry in self._sizes.items() if pid in states}
        sizes=dict(ready)
        for pid,state in states.items():
            if self._busy():return
            if not self.necessary(pid):
                known=self._sizes.get(pid)
                size=known[1] if known and known[0] is state else snapshot_bytes(state,lambda:self._checkpoint(pid))
                self._sizes[pid]=(state,size);sizes[pid]=size
        order=list(reversed(self.host.recent_project_ids))+[pid for pid in sizes if pid not in self.host.recent_project_ids]
        for pid in order:
            if len(sizes)<=self.max_projects and sum(sizes.values())<=self.max_bytes:break
            if pid not in sizes:continue
            with self.condition:
                if pid in self._protected():continue
                entry=self.ready.pop(pid,None)
            if entry:entry[0].close();sizes.pop(pid,None)
            else:
                with self.host._condition:
                    if self._busy():return
                    if self.projects.evict(pid):
                        self.host.recovery.pop(pid,None);sizes.pop(pid,None);self._sizes.pop(pid,None)
        return sizes

    def _loop(self):
        while True:
            with self.condition:
                # Hints and selection wake us promptly. Idle cache maintenance
                # needs only a slow tick, even with several retired projects.
                self.condition.wait(.5)
                if self.stop.is_set():return
            try:
                if self._busy():continue
                sizes=self._trim()
                if sizes is None or len(sizes)>=self.max_projects or sum(sizes.values())>=self.max_bytes:continue
                with self.condition:
                    opened=set(self.projects.open_ids())
                    candidates=[pid for pid in self.host.recent_project_ids[:7] if pid in self.host.project_ids
                        and pid not in opened and pid not in self.ready and pid not in self.skipped and pid not in self.promoted]
                if not candidates:continue
                pid=candidates[0]
                if self.necessary(pid):self.skipped.add(pid);continue
                with self.condition:
                    if self.stop.is_set():break
                    if self._busy() or pid in self.promoted or pid in self.projects.open_ids():continue
                    self.current=pid;self.cancel=Event();self.finished=Event()
                session=None
                try:
                    checkpoint=lambda:self._checkpoint(pid)
                    session=self.projects.store.prepare_open(pid,checkpoint)
                    self.host.assets.prepare_project(pid,session,checkpoint)
                    size=snapshot_bytes(session._validated,checkpoint)
                    with self.condition:
                        if self.stop.is_set() or self.cancel.is_set():raise PreparationCancelled()
                        if pid in self.promoted or size+sum(sizes.values())<=self.max_bytes:
                            self.ready[pid]=(session,size);session=None
                        else:self.skipped.add(pid)
                except PreparationCancelled:pass
                except (ContractError,OSError,ValueError) as error:
                    self.skipped.add(pid)
                    item={'projectId':pid,'code':getattr(error,'code','PROJECT_IO_ERROR')}
                    if item not in self.host.issues:self.host.issues.append(item)
                finally:
                    if session:session.close()
                    with self.condition:
                        self.current=None;self.cancel=None;self.finished.set();self.condition.notify_all()
            except PreparationCancelled:continue
            except (ContractError,OSError,ValueError):
                # Discovery failures do not change formal project facts.
                self.stop.wait(.5)

    def discard(self,pid=None):
        """Drain query-only handles before directory moves or shutdown (Windows too)."""
        with self.condition:
            active=self.current and (pid is None or pid==self.current)
            if active:self.cancel.set()
            event=self.finished if active else None
            if pid is None:
                entries=list(self.ready.values());self.ready.clear();self._sizes.clear()
            else:
                entry=self.ready.pop(pid,None);entries=[entry] if entry else []
                self._sizes.pop(pid,None);self.skipped.add(pid)
            self.condition.notify_all()
        if event and current_thread() is not self.thread:event.wait()
        for session,_ in entries:session.close()

    def close(self):
        self.stop.set();self.discard()
        if self.thread and current_thread() is not self.thread:self.thread.join()
