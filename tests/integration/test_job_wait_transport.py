import asyncio
from time import monotonic
from uuid import uuid4

import anyio
import httpx
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from ..job_support import seed_tasks


def test_waiters_release_shared_worker_capacity_and_cancellation_is_observable():
    pid,rows=seed_tasks();runtime=create_runtime();application=create_app(runtime)
    async def exercise():
        limiter=anyio.to_thread.current_default_thread_limiter();before=limiter.total_tokens;limiter.total_tokens=1
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://127.0.0.1',
                headers={'Authorization':'Bearer '+application.state.host.auth.token}) as client:
                job=next(j for j in runtime.projects.read(pid)['jobs'] if j['id']==rows['待处理任务一']['jobId'])
                request={'contractVersion':1,'projectId':pid,'query':'job.wait',
                    'payload':{'jobId':job['id'],'afterRevision':job['revision'],'timeoutMs':3000}}
                waiters=[asyncio.create_task(client.post('/api/v1/query',json=request)) for _ in range(3)]
                deadline=monotonic()+2
                while application.state.host.status()['activeRequests']<3:
                    assert monotonic()<deadline;await asyncio.sleep(.01)
                response=await asyncio.wait_for(client.post('/api/v1/commands',json={'contractVersion':1,'projectId':pid,
                    'operationId':str(uuid4()),'command':'job.cancel','expectedVersions':[{'objectType':'job','id':job['id'],'revision':job['revision']}],
                    'payload':{'jobId':job['id']}}),timeout=1)
                assert response.json()['outcome']=='applied'
                replies=await asyncio.wait_for(asyncio.gather(*waiters),timeout=2)
                assert all(r.json()['task']['job']['status']=='cancelled' and not r.json()['timedOut'] for r in replies)
                current=next(j for j in runtime.projects.read(pid)['jobs'] if j['id']==rows['待处理任务二']['jobId'])
                waiting=asyncio.create_task(client.post('/api/v1/query',json={**request,'payload':{
                    'jobId':current['id'],'afterRevision':current['revision'],'timeoutMs':3000}}))
                await asyncio.sleep(.05);waiting.cancel()
                try:await waiting
                except asyncio.CancelledError:pass
                assert next(j for j in runtime.projects.read(pid)['jobs'] if j['id']==current['id'])==current
        finally:limiter.total_tokens=before
    try:asyncio.run(exercise())
    finally:runtime.jobs.stop();runtime.archives.close();runtime.projects.close_all()
