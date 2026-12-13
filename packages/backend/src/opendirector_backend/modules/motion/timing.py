"""Bounded per-attempt timings; observation never changes pixels or task identity."""
from contextlib import contextmanager, ExitStack
from time import perf_counter
import math


class FrameTimings:
    def __init__(self):
        self.values=dict(frames=0,bytes=0,frameRoundTripMilliseconds=0,drawMilliseconds=0,
                         pngMilliseconds=0,hashMilliseconds=0,transportAndWaitMilliseconds=0)

    def add(self,state,size,elapsed):
        self.values['frames']+=1;self.values['bytes']+=size
        self.values['frameRoundTripMilliseconds']+=elapsed
        measured=0
        metrics=state.get('metrics');metrics=metrics if isinstance(metrics,dict) else {}
        for key in ('drawMilliseconds','pngMilliseconds','hashMilliseconds'):
            value=metrics.get(key,0)
            if type(value) not in {int,float} or not math.isfinite(value) or not 0<=value<=60000:value=0
            self.values[key]+=value;measured+=value
        self.values['transportAndWaitMilliseconds']+=max(0,elapsed-measured)

    def statistics(self):return dict(self.values)


class RenderTimings:
    def __init__(self):self.values={}

    @contextmanager
    def measure(self,key):
        start=perf_counter()
        try:yield
        finally:self.values[key]=self.values.get(key,0)+(perf_counter()-start)*1000

    def frames(self,session):
        read=getattr(session,'statistics',None)
        if read:
            for key,value in read().items():self.values[key]=self.values.get(key,0)+value

    @contextmanager
    def session(self,provider,context,**kwargs):
        with ExitStack() as stack:
            with self.measure('preparationMilliseconds'):
                session=stack.enter_context(provider.session(context,**kwargs))
            try:yield session
            finally:self.frames(session)

    def persist(self,context):
        values={key:round(value,3) for key,value in self.values.items()}
        def update(job):
            cp=context.coordinator._checkpoint(job,job['phase']);cp['motionRenderMetrics']=values;job['checkpoint']=cp
        context.coordinator._change(context.project_id,context.job_id,'progress',update,context=context)
