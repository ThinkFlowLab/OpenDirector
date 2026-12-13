"""A lost mock cannot send a provider request from controlled host fixtures."""
import subprocess
import sys


def test_fixture_guard_blocks_real_http_and_keeps_local_host_connections():
    code='''
import asyncio,socket,httpx
from tests.controlled_network import local_connections_only
local_connections_only()
server=socket.socket();server.bind(('127.0.0.1',0));server.listen()
client=socket.socket();client.connect(server.getsockname())
accepted,_=server.accept();accepted.close();client.close();server.close()
async def attempt():
    async with httpx.AsyncClient(trust_env=False,timeout=1) as client:
        try:await client.post('https://203.0.113.1/generation',json={'isolated':'fixture'})
        except BaseException as error:
            def leaves(value):
                return [leaf for child in value.exceptions for leaf in leaves(child)] if isinstance(value,BaseExceptionGroup) else [value]
            assert all(isinstance(e,AssertionError) and 'non-loopback socket' in str(e) for e in leaves(error)),repr(error)
        else:raise AssertionError('Unmocked provider connection was not blocked')
asyncio.run(attempt())
print('Local connection passed; unmocked external HTTP blocked before connect')
'''
    result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=15)
    assert result.returncode==0,(result.stdout,result.stderr)
    assert 'blocked before connect' in result.stdout
