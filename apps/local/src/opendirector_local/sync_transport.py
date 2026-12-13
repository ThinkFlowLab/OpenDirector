"""SSE is a resumable observation of committed changes, never a write owner."""
import asyncio
import json
import time

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse
from opendirector_contracts import ContractError


def frame(batch):
    event = 'changes' if batch['status'] == 'ok' else 'resync_required'
    identity = f"id: {batch['cursor']}\n" if batch['status'] == 'ok' else ''
    return identity + f'event: {event}\ndata: ' + json.dumps(batch, ensure_ascii=False, separators=(',', ':')) + '\n\n'


def add_sync_routes(app, runtime, *, poll_interval=.2, heartbeat_interval=5):
    @app.get('/api/v1/projects/{project_id}/changes')
    async def changes(project_id: str, request: Request):
        controller = request.app.state.host
        raw = request.query_params.get('after', request.headers.get('Last-Event-ID', '0'))
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 16:
            raise ContractError('INVALID_ARGUMENT', 'after must be a nonnegative safe integer')
        after = int(raw)
        query = {'contractVersion': 1, 'projectId': project_id, 'query': 'project.changes',
                 'payload': {'after': after, 'limit': 128}}
        # All preflight failures retain normal structured HTTP errors.
        first = await run_in_threadpool(controller.work, runtime.queries.execute, query)

        async def events():
            batch, last_heartbeat = first, time.monotonic()
            try:
                while controller.state == 'ready':
                    if await request.is_disconnected():
                        break
                    yield frame(batch)
                    if batch['status'] == 'resync_required':
                        break
                    query['payload']['after'] = batch['cursor']
                    while controller.state == 'ready':
                        if await request.is_disconnected():
                            return
                        if batch['cursor'] >= batch['headCursor']:
                            await asyncio.sleep(poll_interval)
                        batch = await run_in_threadpool(controller.work, runtime.queries.execute, query)
                        if batch['status'] != 'ok' or batch['changes']:
                            break
                        if time.monotonic() - last_heartbeat >= heartbeat_interval:
                            yield ': keepalive\n\n'
                            last_heartbeat = time.monotonic()
            except ContractError:
                # A failed read must not fabricate an empty successful batch.
                # EOF causes clients to reconnect or re-read a snapshot.
                return

        return StreamingResponse(events(), media_type='text/event-stream', headers={
            'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no', 'X-Content-Type-Options': 'nosniff'})
