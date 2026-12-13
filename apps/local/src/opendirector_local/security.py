"""Per-instance local credentials, one-use browser bootstrap and request admission."""
from http.cookies import SimpleCookie
import secrets
from threading import RLock
import time

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from opendirector_contracts import ContractError


class SessionAuthority:
    def __init__(self,instance_id):
        self.token=secrets.token_urlsafe(32)
        self.cookie_name='opendirector_'+instance_id.replace('-','')
        self._codes,self._sessions,self._mutex={}, {}, RLock()
        self._bearer_csrf=secrets.token_urlsafe(32)

    def bootstrap(self):
        with self._mutex:
            now=time.monotonic()
            self._codes={k:v for k,v in self._codes.items() if v>now}
            if len(self._codes)>=32:self._codes.pop(next(iter(self._codes)))
            code=secrets.token_urlsafe(32)
            self._codes[code]=now+60
            return code

    def exchange(self,code):
        with self._mutex:
            expires=self._codes.pop(code,0)
            if expires<=time.monotonic():raise ContractError('BOOTSTRAP_EXPIRED','Open a fresh link from the workbench launcher')
            now=time.monotonic()
            self._sessions={k:v for k,v in self._sessions.items() if v[0]>now}
            if len(self._sessions)>=128:self._sessions.pop(next(iter(self._sessions)))
            token,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
            self._sessions[token]=(now+12*3600,csrf)
            return token,csrf

    def authenticate(self,headers):
        authorization=headers.get('authorization','')
        if authorization:
            expected='Bearer '+self.token
            if secrets.compare_digest(authorization.encode(),expected.encode()):return 'bearer',self._bearer_csrf
            raise ContractError('UNAUTHORIZED','Invalid local instance credential')
        cookies=SimpleCookie()
        try:cookies.load(headers.get('cookie',''))
        except Exception:raise ContractError('UNAUTHORIZED','Invalid local session cookie')
        token=cookies.get(self.cookie_name)
        with self._mutex:
            session=self._sessions.get(token.value if token else '')
            if session and session[0]>time.monotonic():return 'cookie',session[1]
        raise ContractError('UNAUTHORIZED','Open the workbench through its local launcher')


def error_response(error,status):
    headers={'WWW-Authenticate':'Bearer'} if status==401 else {}
    return JSONResponse({'contractVersion':1,'code':error.code,'message':error.message,'capability':None,'path':error.path},
        status_code=status,headers=headers)


class LocalSecurity:
    def __init__(self,app,controller):self.app,self.controller=app,controller

    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or not scope['path'].startswith('/api/'):
            await self.app(scope,receive,send);return
        headers=Headers(scope=scope)
        origin=headers.get('origin')
        allowed=self.controller.allowed_origins(headers.get('host',''),scope.get('scheme','http'))
        if origin and origin not in allowed:
            await error_response(ContractError('ORIGIN_REJECTED','Origin does not match this local workbench'),403)(scope,receive,send);return
        path,method=scope['path'],scope['method']
        if path=='/api/v1/health' and method in {'GET','HEAD'}:
            await self.app(scope,receive,send);return
        if path=='/api/v1/session/exchange' and method=='POST':
            if not origin:
                await error_response(ContractError('ORIGIN_REJECTED','Browser bootstrap requires its local origin'),403)(scope,receive,send);return
            await self.app(scope,receive,send);return
        try:
            mode,csrf=self.controller.auth.authenticate(headers)
            if method not in {'GET','HEAD','OPTIONS'} and mode=='cookie':
                if not origin or not secrets.compare_digest(headers.get('x-opendirector-csrf','').encode(),csrf.encode()):
                    raise ContractError('CSRF_REJECTED','Local browser request needs its session CSRF token')
        except ContractError as error:
            await error_response(error,403 if error.code=='CSRF_REJECTED' else 401)(scope,receive,send);return
        scope.setdefault('state',{}).update(session_mode=mode,csrf_token=csrf)
        management=(path.startswith('/api/v1/host/') or path=='/api/v1/session' or
                    path.endswith('/open') or path.endswith('/close'))
        if management:
            await self.app(scope,receive,send);return
        try:self.controller.admit_request(foreground=path!='/api/v1/workspace/activity')
        except ContractError as error:
            await error_response(error,503)(scope,receive,send);return
        if method=='GET' and path.startswith('/api/v1/projects/') and path.endswith('/changes'):
            # Idle SSE observers cannot prevent closing a project or draining the host.
            # Each actual read is admitted and counted separately by controller.work.
            self.controller.release_request()
            await self.app(scope,receive,send)
            return
        try:await self.app(scope,receive,send)
        finally:self.controller.release_request()
