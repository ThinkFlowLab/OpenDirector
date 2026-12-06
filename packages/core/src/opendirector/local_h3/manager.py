"""Facade over installation, process lifecycle and one-shot generation."""
from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path

from opendirector.local_h3 import catalog
from opendirector.local_h3.client import ComfyUIClient, video_outputs
from opendirector.local_h3.errors import LocalH3Error
from opendirector.local_h3.installer import Installer, InstallStatus
from opendirector.local_h3.supervisor import Running, Supervisor
from opendirector.local_h3.workflow import align_frames, build_h3_workflow


class LocalH3Manager:
    def __init__(self, root: Path | None = None, *, installer: Installer | None = None,
                 supervisor: Supervisor | None = None):
        self.installer = installer or Installer(root)
        self.supervisor = supervisor or Supervisor(self.installer)

    @property
    def root(self) -> Path:
        return self.installer.layout.root

    def status(self) -> dict:
        running = self.supervisor.running()
        healthy = bool(running and self.supervisor.healthy(running.port))
        status: InstallStatus = self.installer.status(
            running=healthy, port=running.port if healthy else None, pid=running.pid if healthy else None)
        value = status.as_dict()
        value.update({'tier': 'lite', 'license': 'GPL-3.0 (ComfyUI) + MiniMax H3 Community License',
                      'totalBytes': catalog.install_bytes(), 'modelsBytes': catalog.artifact_bytes()})
        return value

    def start(self) -> Running:
        return self.supervisor.start()

    def stop(self) -> bool:
        return self.supervisor.stop()

    def client(self) -> ComfyUIClient:
        running = self.supervisor.running()
        if running is None:
            raise LookupError('local H3 runtime is not running')
        return ComfyUIClient(f'http://127.0.0.1:{running.port}')

    def connection(self) -> dict:
        """A video model connection pointing at this machine's runtime."""
        running = self.supervisor.running()
        if running is None:
            raise LookupError('local H3 runtime is not running')
        return {'kind': 'video', 'url': f'http://127.0.0.1:{running.port}',
                'modelId': 'minimax-h3-local', 'connectionType': 'self_hosted', 'protocol': 'comfyui',
                'authMode': 'none'}

    async def generate(self, prompt: str, *, width: int = 864, height: int = 480, seconds: float = 5.0,
                       seed: int | None = None, turbo: bool = True, steps: int | None = None,
                       first_frame: tuple[str, bytes] | None = None,
                       last_frame: tuple[str, bytes] | None = None,
                       on_submitted=None, poll: float = 2.0, timeout: float = 3600.0,
                       client: ComfyUIClient | None = None,
                       resume_prompt_id: str | None = None) -> dict:
        await asyncio.to_thread(self.start)
        client = client or self.client()
        if resume_prompt_id:
            started = time.monotonic()
            entry = await client.history(resume_prompt_id)
            if entry is None:
                raise LocalH3Error('local_h3_generation', detail='previous ComfyUI prompt is no longer available')
            if not (entry.get('status') or {}).get('completed'):
                entry = await client.wait(resume_prompt_id, poll=poll, timeout=timeout)
            if entry.get('status', {}).get('status_str') == 'error':
                raise LocalH3Error('local_h3_generation', detail='previous ComfyUI prompt failed')
            outputs = video_outputs(entry)
            if not outputs:
                raise LocalH3Error('local_h3_generation', detail='previous prompt produced no video')
            output = outputs[0]
            data = await client.view(output['filename'], output.get('subfolder') or '',
                                     output.get('type') or 'output')
            return {'promptId': resume_prompt_id, 'filename': output['filename'], 'data': data,
                    'seconds': round(time.monotonic() - started, 1), 'frames': 0}
        first = None
        last = None
        if first_frame:
            first = await client.upload_image(first_frame[0], first_frame[1])
        if last_frame:
            last = await client.upload_image(last_frame[0], last_frame[1])
        frames = align_frames(seconds)
        workflow = build_h3_workflow(
            prompt=prompt, width=width, height=height, frames=frames,
            seed=seed if seed is not None else uuid.uuid4().int % (2 ** 31),
            steps=steps or (8 if turbo else 20),
            unet=catalog.MODEL_NAMES['diffusion'],
            clip=catalog.MODEL_NAMES['text_encoder'],
            video_vae=catalog.MODEL_NAMES['video_vae'],
            audio_vae=catalog.MODEL_NAMES['audio_vae'],
            lora=catalog.MODEL_NAMES['turbo_lora'] if turbo else None,
            first_frame=first, last_frame=last)
        started = time.monotonic()
        prompt_id = await client.queue_prompt(workflow, str(uuid.uuid4()))
        if on_submitted:
            await on_submitted(prompt_id)
        entry = await client.wait(prompt_id, poll=poll, timeout=timeout)
        outputs = video_outputs(entry)
        if not outputs:
            raise RuntimeError('ComfyUI finished without a saved video output')
        output = outputs[0]
        data = await client.view(output['filename'], output.get('subfolder') or '', output.get('type') or 'output')
        return {'promptId': prompt_id, 'filename': output['filename'], 'data': data,
                'seconds': round(time.monotonic() - started, 1), 'frames': frames}


def run(coroutine):
    return asyncio.run(coroutine)
