"""Development-only observations of the real shared asset response."""
import re,time
from collections import deque
from starlette.responses import Response

class MediaTransfers:
    """Bounded in-memory server observations, correlated to one mounted media element."""
    def __init__(self):self.records=deque(maxlen=128)

    def wrap(self,request,response,source):
        token=request.query_params.get('playback','')
        if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',token):return response
        records=self.records
        class Traced(Response):
            async def __call__(self,scope,receive,send):
                began=time.monotonic();row=dict(elementId=token,source=source,at=int(time.time()*1000),method=request.method,
                    range=request.headers.get('range','')[:512] or None,status=None,contentType=None,contentRange=None,declaredBytes=None,
                    sentBytes=0,serverCompleted=False,error=None)
                async def observed(message):
                    if message['type']=='http.response.start':
                        headers={k.decode().lower():v.decode() for k,v in message['headers']}
                        row.update(status=message['status'],contentType=headers.get('content-type'),contentRange=headers.get('content-range'),declaredBytes=int(headers['content-length']) if headers.get('content-length','').isdigit() else None)
                    await send(message)
                    if message['type']=='http.response.body':
                        row['sentBytes']+=len(message.get('body',b''))
                        if not message.get('more_body',False):row['serverCompleted']=True
                try:await response(scope,receive,observed)
                except BaseException as error:
                    row['error']=type(error).__name__;raise
                finally:
                    row['durationMs']=round((time.monotonic()-began)*1000,3);records.append(row)
        return Traced()


def media_transfers(app):
    if not hasattr(app.state,'media_transfers'):app.state.media_transfers=MediaTransfers()
    return app.state.media_transfers


def install_media_transfers(app):
    """Wrap the original endpoint without changing authentication or responses."""
    transfers=media_transfers(app)
    for route in app.routes:
        if getattr(route,'path',None)!='/api/v1/projects/{project_id}/assets/{asset_id}/content':continue
        original=route.dependant.call
        async def observed(_call=original,**values):
            response=await _call(**values)
            return transfers.wrap(values['request'],response,values['asset_id'])
        route.dependant.call=observed
    @app.get('/api/v1/media-transfers')
    async def recent_transfers():return {'scope':'server-send-observation-not-client-decode','records':list(transfers.records)}
    return app
