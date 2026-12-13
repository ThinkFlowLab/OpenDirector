"""Fixed validation faults, scoped to explicitly armed original operation IDs.

The normal executor and runner remain shared. Unrelated work never receives a
fault; no mutable global executor/runner replacement is used by the check page.
"""
from dataclasses import dataclass, field, replace
from threading import Event, RLock, local
from time import monotonic
from opendirector_backend.modules.jobs.executors import ExecutionInterrupted


@dataclass
class Fault:
    mode: str
    entered: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    fired: bool = False
    encode_calls: int = 0
    children: list = field(default_factory=list)


class MediaValidationFaults:
    def __init__(self,runner):
        self.runner=runner;self.lock=RLock();self.states={};self.thread=local()

    def arm(self,operation_id,mode):
        if mode not in {'queued','cancel_child','hold_result','partial_output','failed_encode','render_handoff'}:
            raise ValueError('Unknown fixed media validation fault')
        with self.lock:
            if operation_id not in self.states:self.states[operation_id]=Fault(mode)
            return self.states[operation_id]

    def admission(self,definition):
        def accept(tx,command,prepared):
            value=definition.handler(tx,command,prepared)
            with self.lock:state=self.states.get(command['operationId'])
            if state and state.mode=='queued' and value.outcome=='accepted':
                job=tx.get('jobs',value.job_ids[0])
                tx.update('jobs',{**job,'revision':job['revision']+1,'dispatch':{'state':'held','reason':'resume_required'}},job['revision'])
            return value
        return replace(definition,handler=accept)

    def decorate(self,profile):
        def execute(context):
            with self.lock:state=self.states.get(context.snapshot['operationId'])
            if state and state.mode in {'partial_output','render_handoff'} and not state.fired:
                class Partial:
                    def __getattr__(self,name):return getattr(context,name)
                    def output(self,*args):
                        if state.mode=='render_handoff' and not state.fired:
                            state.fired=True;state.entered.set();raise ExecutionInterrupted()
                        value=context.output(*args)
                        if not state.fired:
                            state.fired=True;state.entered.set();raise ExecutionInterrupted()
                        return value
                actual=Partial()
            else:actual=context
            self.thread.state=state
            try:
                profile.execute(actual)
                if state and state.mode=='hold_result' and not state.release.is_set():
                    state.entered.set();deadline=monotonic()+30
                    while not state.release.wait(.05):
                        context.check_stop()
                        if monotonic()>deadline:raise ExecutionInterrupted()
            finally:self.thread.state=None
        return replace(profile,execute=execute,resume=execute)

    def run(self,arguments,timeout,*,check=None):
        state=getattr(self.thread,'state',None)
        # streams() uses ffprobe; only the actual editor encoding is controlled.
        if state is None or '-y' not in arguments:
            return self.runner.run(arguments,timeout,check=check)
        state.encode_calls+=1;args=list(arguments)
        if state.mode=='failed_encode':args.insert(1,'-opendirector-validation-invalid-option')
        if state.mode=='cancel_child':
            args.insert(args.index('-i'),'-re')
            def watched():
                with self.runner._mutex:
                    for child in self.runner._children:
                        if child.args==args and child not in state.children:state.children.append(child)
                state.entered.set()
                if check:check()
            return self.runner.run(args,timeout,check=watched)
        return self.runner.run(args,timeout,check=check)

    def release(self,operation_ids):
        with self.lock:
            for identity in operation_ids:
                state=self.states.pop(identity,None)
                if state:state.release.set()
