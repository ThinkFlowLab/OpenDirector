"""Official system voice lookup; expose the six product choices, never credentials."""
from hashlib import sha256
import json
from threading import RLock
from time import monotonic

import httpx
from opendirector_contracts import ContractError

VOICES=(('Chinese (Mandarin)_Reliable_Executive','沉稳高管'),
        ('Chinese (Mandarin)_News_Anchor','新闻女声'),
        ('Chinese (Mandarin)_Gentleman','温润男声'),
        ('Chinese (Mandarin)_Warm_Bestie','温暖闺蜜'),
        ('Chinese (Mandarin)_Male_Announcer','播报男声'),
        ('Chinese (Mandarin)_Sweet_Lady','甜美女声'))
DEFAULT_VOICE=VOICES[-1][0]


class AudioVoices:
    def __init__(self,adapter):self.adapter=adapter;self._cache={};self._lock=RLock()

    async def query(self,config):
        if config['providerId']!='minimax' or config['kind']!='audio':
            raise ContractError('MODEL_KIND_MISMATCH','系统音色查询仅用于 MiniMax 音频模型。')
        headers=self.adapter.headers(config)
        key=sha256(json.dumps({k:config[k] for k in ['providerId','url','apiKey']},sort_keys=True).encode()).hexdigest()
        with self._lock:
            cached=self._cache.get(key)
            if cached and cached[0]>monotonic():return [dict(row) for row in cached[1]]
        try:
            async with self.adapter.client() as client:
                async with client.stream('POST',config['url']+'/get_voice',headers=headers,json={'voice_type':'system'}) as response:
                    raw=bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw)>2*1024**2:raise ContractError('MODEL_RESPONSE_INVALID','官方音色目录超过当前读取限制。')
                    try:value=json.loads(raw)
                    except (ValueError,UnicodeError):
                        if response.status_code!=200:
                            value={'message':raw.decode('utf-8',errors='replace')} if 'text/plain' in response.headers.get('content-type','') else {}
                        else:raise ContractError('MODEL_RESPONSE_INVALID','官方音色目录格式无效。') from None
                    base=value.get('base_resp') if isinstance(value,dict) else None
                    if response.status_code!=200 or isinstance(value,dict) and ('error' in value or isinstance(base,dict) and base.get('status_code') not in (None,0)):
                        raise self.adapter.remote_error(value,config,response.status_code)
                    if not isinstance(value,dict) or not isinstance(value.get('base_resp'),dict) or value['base_resp'].get('status_code')!=0:
                        raise ContractError('MODEL_RESPONSE_INVALID','官方音色目录没有返回有效的成功状态。')
                    rows=value.get('system_voice')
                    if not isinstance(rows,list) or len(rows)>5000 or any(not isinstance(row,dict) or not isinstance(row.get('voice_id'),str) for row in rows):
                        raise ContractError('MODEL_RESPONSE_INVALID','官方音色目录格式无效。')
                    ids=[row['voice_id'] for row in rows]
                    if len(ids)!=len(set(ids)):raise ContractError('MODEL_RESPONSE_INVALID','官方音色目录包含重复身份。')
                    found=[{'id':identity,'name':name} for identity,name in VOICES if identity in ids]
        except httpx.TimeoutException:raise ContractError('MODEL_TIMEOUT','官方音色查询超时，请稍后重试。') from None
        except httpx.HTTPError:raise ContractError('MODEL_CONNECTION_FAILED','官方音色查询连接中断，请稍后重试。') from None
        with self._lock:
            now=monotonic();self._cache={k:v for k,v in self._cache.items() if v[0]>now}
            self._cache[key]=(now+300,found)
        return [dict(row) for row in found]
