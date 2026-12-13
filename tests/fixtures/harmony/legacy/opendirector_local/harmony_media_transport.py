"""Authenticated 4A diagnostics, isolated from the production command catalog."""
from pathlib import Path
from hashlib import sha256
import json
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse
from opendirector_contracts import ContractError


def add_media_validation_routes(app,runtime,controller,web_directory,body):
    if runtime.playback_validation:
        controller.observers.append(runtime.playback_validation.lifecycle)
        runtime.playback_validation.lifecycle('started',controller)
    def service():
        if runtime.media_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','4A 媒体制品未装配。')
        return runtime.media_validation

    @app.get('/api/v1/validation/media-4a')
    async def read():return await run_in_threadpool(controller.work,service().read)

    @app.post('/api/v1/validation/media-4a/start')
    async def start(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid media check request')
        return await run_in_threadpool(controller.work,service().start,value['requestId'],controller.work)

    @app.post('/api/v1/validation/media-4a/stop')
    async def stop(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid media stop request')
        return await run_in_threadpool(controller.work,service().stop,value['requestId'])

    @app.post('/api/v1/validation/media-4a/fixture')
    async def fixture(request:Request):
        value=await body(request)
        if value!={'contractVersion':1}:raise ContractError('INVALID_ARGUMENT','Invalid media fixture request')
        return await run_in_threadpool(controller.work,service().fixture)

    def codecs():
        if runtime.codec_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','4B 编码器专项未装配。')
        return runtime.codec_validation

    @app.get('/api/v1/validation/media-4b-codecs')
    async def read_codecs():return await run_in_threadpool(controller.work,codecs().read)

    @app.post('/api/v1/validation/media-4b-codecs/start')
    async def start_codecs(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid codec check request')
        return await run_in_threadpool(controller.work,codecs().start,value['requestId'],controller.work)

    @app.post('/api/v1/validation/media-4b-codecs/stop')
    async def stop_codecs(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid codec stop request')
        return await run_in_threadpool(controller.work,codecs().stop,value['requestId'])

    if runtime.video_frames is not None:
        from .asset_transport import add_asset_preview_routes
        add_asset_preview_routes(app,runtime)

    def edits():
        if runtime.edit_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','4B 正式媒体编辑未装配。')
        return runtime.edit_validation

    @app.get('/api/v1/validation/media-4b')
    async def read_edits():return await run_in_threadpool(controller.work,edits().read)

    async def edit_action(request,action):
        value=await body(request)
        if set(value)!={'contractVersion','requestId'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid 4B request')
        return await run_in_threadpool(controller.work,action,value['requestId'],controller.work)

    @app.post('/api/v1/validation/media-4b/start')
    async def start_edits(request:Request):return await edit_action(request,edits().start)

    @app.post('/api/v1/validation/media-4b/resume')
    async def resume_edits(request:Request):return await edit_action(request,edits().resume)

    @app.post('/api/v1/validation/media-4b/stop')
    async def stop_edits(request:Request):return await edit_action(request,edits().stop)

    def timeline():
        if runtime.timeline_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','4C 时间线合成未装配。')
        return runtime.timeline_validation

    @app.get('/api/v1/validation/media-4c')
    async def read_timeline():return await run_in_threadpool(controller.work,timeline().read)

    @app.post('/api/v1/validation/media-4c/start')
    async def start_timeline(request:Request):return await edit_action(request,timeline().start)

    @app.post('/api/v1/validation/media-4c/resume')
    async def resume_timeline(request:Request):return await edit_action(request,timeline().resume)

    @app.post('/api/v1/validation/media-4c/stop')
    async def stop_timeline(request:Request):return await edit_action(request,timeline().stop)

    @app.get('/api/v1/timeline/font')
    async def font(fingerprint:str=''):
        from opendirector_backend.modules.timeline.fonts import font_file,font_identity
        service()
        if fingerprint and fingerprint!=font_identity():raise ContractError('SUBTITLE_FONT_CHANGED','字幕字体指纹不同。')
        return FileResponse(font_file(),media_type='font/otf',headers={'Cache-Control':'private, no-cache'})

    def playback():
        if runtime.playback_validation is None:raise ContractError('CAPABILITY_UNAVAILABLE','4D 播放检查未装配。')
        return runtime.playback_validation

    @app.get('/api/v1/validation/media-4d')
    async def read_playback():return await run_in_threadpool(controller.work,playback().read)

    @app.api_route('/api/v1/validation/media-4d/audio-reference/{kind}',methods=['GET','HEAD'])
    async def audio_reference(kind:str,request:Request):
        if kind not in {'mp4','webm'}:raise ContractError('NOT_FOUND','Unknown audio reference')
        bundle=playback().probe.bundle
        def verified_reference():
            manifest=json.loads((bundle/'audio-references/manifest.json').read_text())
            name='mp4.m4a' if kind=='mp4' else 'webm.webm';path=bundle/'audio-references'/name
            expected=next(r for r in manifest['references'] if r['path']=='audio-references/'+name)
            value=path.read_bytes()
            if len(value)!=expected['size'] or sha256(value).hexdigest()!=expected['sha256']:raise ContractError('MEDIA_BUNDLE_CHANGED','音频参考与固定清单不符。')
            return path,expected['sha256']
        path,digest=await run_in_threadpool(controller.work,verified_reference)
        from .media_transfers import media_transfers
        response=FileResponse(path,media_type='audio/mp4' if kind=='mp4' else 'audio/webm',headers={'ETag':'"'+digest+'"','Cache-Control':'private, no-cache','X-Content-Type-Options':'nosniff'})
        return media_transfers(app).wrap(request,response,'audio-reference:'+kind)

    @app.post('/api/v1/validation/media-4d/attach')
    async def attach_playback(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid playback request')
        return await run_in_threadpool(controller.work,playback().attach,value['requestId'])

    @app.post('/api/v1/validation/media-4d/events')
    async def append_playback(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId','events'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid playback observations')
        return await run_in_threadpool(controller.work,playback().append,value['requestId'],value['events'])

    @app.post('/api/v1/validation/media-4d/work')
    async def playback_work(request:Request):
        value=await body(request)
        if set(value)!={'contractVersion','requestId','mode'} or value['contractVersion']!=1:raise ContractError('INVALID_ARGUMENT','Invalid playback work request')
        return await run_in_threadpool(controller.work,playback().probe.start_probe,value['requestId'],value['mode'],controller.work)

    @app.post('/api/v1/validation/media-4d/work-stop')
    async def stop_playback_work(request:Request):return await edit_action(request,playback().probe.stop)

    # The unchanged shared client uses Ajv's runtime-compiled contract validators.
    # Only this bundled React diagnostic page needs eval; scripts remain same-origin.
    @app.get('/media-check')
    async def page():
        service()
        return FileResponse(Path(web_directory)/'media-check.html',media_type='text/html',headers={
            'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-eval'; connect-src 'self'; img-src 'self' data:; media-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'"})

    @app.get('/media-check/{name}')
    async def file(name:str):
        service()
        if name not in {'media-check.js','media-check.css'}:raise ContractError('NOT_FOUND','Unknown media resource')
        return FileResponse(Path(web_directory)/name,media_type='text/javascript' if name.endswith('.js') else 'text/css',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
