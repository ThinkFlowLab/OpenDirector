"""A completed wait records what it observed, not only that the call succeeded.

Issue #449 counted 939 complete job queries for jobs that were still queued or
running. The record's status stays the transport outcome; waitOutcome carries
the business states the wait saw, so a timed-out window is distinguishable
from a settled one in the saved record.
"""
import asyncio
import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from capabilities import requires_posix
from opendirector.agent.cli_transport import start_server
from opendirector.agent.gateway import ToolResult, wait_outcome


def test_job_wait_outcome_counts_states_and_reports_settlement():
    window = {'jobs': [{'status': 'running'}, {'status': 'queued'}, {'status': 'succeeded'}], 'terminal': False}
    assert wait_outcome('query', {'type': 'job.status'}, window) == {
        'kind': 'job.status', 'settled': False, 'statuses': {'running': 1, 'queued': 1, 'succeeded': 1}}
    settled = {'jobs': [{'status': 'failed'}, {'status': 'succeeded'}], 'terminal': True}
    assert wait_outcome('query', {'type': 'job.status'}, settled)['settled'] is True
    assert wait_outcome('query', {'type': 'job.status'}, {'jobs': [], 'terminal': True}) == {
        'kind': 'job.status', 'settled': True, 'statuses': {}}


def test_canvas_wait_outcome_and_non_waits():
    assert wait_outcome('query', {'type': 'canvas.status'}, {'status': 'running'}) == {
        'kind': 'canvas.status', 'settled': False, 'status': 'running'}
    assert wait_outcome('query', {'type': 'canvas.status'}, {'status': 'idle'})['settled'] is True
    for name, arguments, value in (('query', {'type': 'job.get'}, {'status': 'running'}),
                                   ('read_project', {}, {'project': {}}),
                                   ('query', {'type': 'job.status'}, {'error': 'missing'}),
                                   ('query', ['job.status'], {'jobs': []})):
        assert wait_outcome(name, arguments, value) is None


class _Gateway:
    closed = False

    def __init__(self, project_id, result):
        self.run = SimpleNamespace(project_id=project_id)
        self.result = result

    async def call(self, key, name, arguments):
        return self.result


def transported(result, arguments):
    directory = Path(tempfile.mkdtemp(prefix='od-'))
    socket = str(directory / 'cli.sock')

    async def scenario():
        queue = asyncio.Queue()
        project = uuid4()
        server, _ = await start_server(_Gateway(project, result), queue, socket, set())
        try:
            reader, writer = await asyncio.open_unix_connection(socket)
            writer.write((json.dumps({'id': '1', 'cliCommand': 'opendirector job wait', 'projectId': str(project),
                                      'name': 'query', 'arguments': arguments}) + '\n').encode())
            await writer.drain()
            response = json.loads(await reader.readline())
            writer.close()
            await writer.wait_closed()
            return response, await asyncio.wait_for(queue.get(), 5), await asyncio.wait_for(queue.get(), 5)
        finally:
            server.close()
            await server.wait_closed()
    try:
        return asyncio.run(scenario())
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@requires_posix()
def test_a_timed_out_wait_window_is_complete_with_an_unsettled_outcome():
    value = {'jobs': [{'id': 'a', 'status': 'running'}], 'terminal': False}
    response, running, finished = transported(ToolResult(value=value), {'type': 'job.status', 'waitSeconds': 60})
    assert response['value'] == value
    assert 'waitOutcome' not in running
    assert finished['status'] == 'complete'
    assert finished['waitOutcome'] == {'kind': 'job.status', 'settled': False, 'statuses': {'running': 1}}


@requires_posix()
@pytest.mark.parametrize('arguments', [{'type': 'job.status'}, {'type': 'job.get', 'objectId': 'a'}])
def test_failed_calls_and_other_queries_carry_no_outcome(arguments):
    _, _, failed = transported(ToolResult(value={'error': 'gone'}, error='gone'), arguments)
    assert failed['status'] == 'failed' and 'waitOutcome' not in failed
    _, _, other = transported(ToolResult(value={'status': 'running'}), {'type': 'job.get', 'objectId': 'a'})
    assert 'waitOutcome' not in other
