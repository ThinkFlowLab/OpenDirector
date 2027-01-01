"""Loopback-only async video gateway for an existing qualified Pika runtime."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import UUID

from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse


def save_json(path, value):
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix='.receipt-')
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(value, stream)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def create_app(entry, root, *, execute=None, worker_python=None, runtime_src=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    running = {}
    busy = asyncio.Semaphore(1)

    @asynccontextmanager
    async def lifespan(app):
        import fcntl
        lease = (root / '.gateway.lock').open('a')
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lease.close()
            raise RuntimeError('Another Pika gateway already owns this job directory') from None
        app.state.lease = lease
        try:
            for directory in root.iterdir():
                if not directory.is_dir():
                    continue
                try:
                    if str(UUID(directory.name)) != directory.name:
                        continue
                except ValueError:
                    continue
                receipt = directory / 'job.json'
                if not receipt.exists():
                    save_json(receipt, dict(id=directory.name, status='failed', fingerprint=None,
                        error='Admission interrupted before its receipt was published; inputs are retained. No automatic retry.'))
                value = json.loads(receipt.read_text())
                if value['status'] in {'admitting', 'queued', 'in_progress'}:
                    save_json(receipt, {**value, 'status': 'failed', 'error': 'Gateway restarted; inspect the existing job before a new attempt.'})
            yield
        finally:
            pending = tuple(running.values())
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            lease.close()

    app = FastAPI(lifespan=lifespan)

    def read_job(identity):
        try:
            key = str(UUID(identity))
        except ValueError:
            raise HTTPException(404, 'Unknown video job') from None
        path = root / key / 'job.json'
        if not path.is_file():
            raise HTTPException(404, 'Unknown video job')
        return path, json.loads(path.read_text())

    async def generate(directory, value, prompt, seed):
        try:
            async with busy:
                save_json(directory / 'job.json', {**value, 'status': 'in_progress'})
                output = directory / 'result.mp4'
                if execute is not None:
                    await asyncio.to_thread(execute, directory, prompt, seed)
                else:
                    prompt_file = directory / "prompt.txt"
                    prompt_file.write_text(prompt, encoding="utf-8")
                    worker_command = [str(worker_python or sys.executable), '-u', str(Path(__file__).with_name('worker.py')),
                        '--entry', str(entry), '--video', str(directory / 'source.mp4'),
                        '--audio', str(directory / 'dialogue'), '--output', str(output),
                        '--prompt-file', str(prompt_file), '--seed', str(seed), '--num-frames', str(value['numFrames'])]
                    supervisor = Path(__file__).resolve().parents[2] / 'packages/core/src/opendirector/infrastructure/local_model_worker.py'
                    command = [sys.executable, '-u', str(supervisor), 'serve', *worker_command]
                    import_path = str(Path(runtime_src or Path(entry).parent / 'runtime' / 'src').resolve())
                    with (directory / 'worker.log').open('wb') as log:
                        process = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.PIPE,
                            stdout=log, stderr=log, pass_fds=(app.state.lease.fileno(),),
                            env={**os.environ, 'PYTHONPATH': os.pathsep.join(filter(None, [import_path, os.environ.get('PYTHONPATH')])),
                                 'OMP_NUM_THREADS': '4', 'HF_HUB_OFFLINE': '1',
                                 'TRANSFORMERS_OFFLINE': '1', 'HF_DATASETS_OFFLINE': '1'})
                        try:
                            code = await asyncio.wait_for(process.wait(), 7200)
                            if code != 0:
                                raise RuntimeError('Pika worker failed')
                        finally:
                            if process.stdin is not None:
                                process.stdin.close()
                            if process.returncode is None:
                                await process.wait()

                if not output.is_file() or output.stat().st_size == 0:
                    raise ValueError('No video output')
                save_json(directory / 'job.json', {**value, 'status': 'completed'})
        except asyncio.CancelledError:
            save_json(directory / 'job.json', {**value, 'status': 'cancelled'})
            raise
        except Exception:
            save_json(directory / 'job.json', {**value, 'status': 'failed',
                'error': 'Generation failed; inspect the retained worker log. No automatic retry.'})

    @app.get('/v1/models')
    def models():
        return {'object': 'list', 'data': [{'id': 'pika8-frozen-audio', 'object': 'model'}]}

    @app.post('/v1/videos')
    async def submit(input_references: UploadFile, frozen_audio: UploadFile, request_id: str = Form(),
                     num_frames: int = Form(),
                     prompt: str = Form(), model: str = Form(), seed: int = Form(1),
                     size: str = Form('832x480'), num_inference_steps: int = Form(8)):
        if model != 'pika8-frozen-audio' or size != '832x480' or num_inference_steps != 8:
            raise HTTPException(422, 'Use the qualified Pika model, 832x480 and eight steps')
        if not 4 <= num_frames / 24 <= 15 or num_frames % 17 != 5:
            raise HTTPException(422, 'Use a 24fps source shot on the qualified 17n+5 frame grid')
        if not prompt.strip() or len(prompt) > 60000 or not 0 <= seed <= 2147483647:
            raise HTTPException(422, 'Invalid performance prompt or seed')
        try:
            key = str(UUID(request_id))
        except ValueError:
            raise HTTPException(422, 'request_id must be the accepted project job UUID') from None
        video, audio = await input_references.read(128 * 1024 * 1024 + 1), await frozen_audio.read(15 * 1024 * 1024 + 1)
        if not video or len(video) > 128 * 1024 * 1024 or not audio or len(audio) > 15 * 1024 * 1024:
            raise HTTPException(413, 'Input size exceeds the frozen-audio contract')
        fingerprint = hashlib.sha256(json.dumps([hashlib.sha256(video).hexdigest(), hashlib.sha256(audio).hexdigest(), prompt, seed, model, num_frames]).encode()).hexdigest()
        directory = root / key
        if directory.exists() and not (directory / 'job.json').exists():
            save_json(directory / 'job.json', dict(id=key, status='failed', fingerprint=None,
                error='Admission interrupted before its receipt was published; inputs are retained. No automatic retry.'))
        if (directory / 'job.json').exists():
            _, value = read_job(key)
            if value.get('fingerprint') is None:
                raise HTTPException(409, 'Incomplete admission retained; inspect the failed job before a new request')
            if value['fingerprint'] != fingerprint:
                raise HTTPException(409, 'The same request_id has different inputs')
            if value['status'] == 'admitting':
                value = {**value, 'status': 'failed', 'error': 'Input admission was interrupted. No automatic retry.'}
                save_json(directory / 'job.json', value)
            return {'id': key, 'status': value['status']}
        if len(running) >= 4:
            raise HTTPException(429, 'The local generation queue is full')
        directory.mkdir()
        value = {'id': key, 'status': 'admitting', 'fingerprint': fingerprint, 'numFrames': num_frames}
        save_json(directory / 'job.json', value)
        (directory / 'source.mp4').write_bytes(video)
        (directory / 'dialogue').write_bytes(audio)
        value = {'id': key, 'status': 'queued', 'fingerprint': fingerprint, 'numFrames': num_frames}
        save_json(directory / 'job.json', value)
        task = asyncio.create_task(generate(directory, value, prompt, seed))
        running[key] = task
        task.add_done_callback(lambda finished: running.pop(key, None))
        return {'id': key, 'status': 'queued'}

    @app.delete('/v1/videos/{identity}')
    async def cancel(identity):
        path, value = read_job(identity)
        task = running.get(value['id'])
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            _, value = read_job(identity)
            if value['status'] in {'queued', 'in_progress'}:
                value = {**value, 'status': 'cancelled'}
                save_json(path, value)
        return {'id': value['id'], 'status': value['status']}

    @app.get('/v1/videos/{identity}')
    def status(identity):
        _, value = read_job(identity)
        return {key: value[key] for key in ('id', 'status', 'error') if key in value}

    @app.get('/v1/videos/{identity}/content')
    def content(identity):
        receipt, value = read_job(identity)
        if value['status'] != 'completed':
            raise HTTPException(409, 'Video is not complete')
        return FileResponse(receipt.with_name('result.mp4'), media_type='video/mp4')

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--entry', type=Path, required=True)
    parser.add_argument('--jobs', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8094)
    parser.add_argument('--runtime-src', type=Path, help='Installed Pika runtime/src import directory for the worker')
    parser.add_argument('--worker-python', type=Path,
                        help='Existing qualified Pika Python; gateway dependencies may live in a separate environment')
    args = parser.parse_args()
    if not args.entry.is_file():
        parser.error('Use the existing qualified road-a68-turbo.py entry')
    if args.worker_python is not None and (not args.worker_python.is_file() or not os.access(args.worker_python, os.X_OK)):
        parser.error('worker-python must be an existing executable Python')
    runtime_src = (args.runtime_src or args.entry.parent / 'runtime' / 'src').resolve()
    if not runtime_src.is_dir():
        parser.error('runtime-src must be the existing qualified Pika import directory')
    import uvicorn
    uvicorn.run(create_app(args.entry.resolve(), args.jobs.resolve(), worker_python=args.worker_python, runtime_src=runtime_src),
                host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
