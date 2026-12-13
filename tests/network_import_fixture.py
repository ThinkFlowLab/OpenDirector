"""Only installed by the test-host composition, never production settings."""
from pathlib import Path
import struct,zlib
class Transfer:
 def __init__(self,counter):self.counter=Path(counter)
 async def guarded(self,url,path,saved,**kw):
  def chunk(k,d):return struct.pack('!I',len(d))+k+d+struct.pack('!I',zlib.crc32(k+d))
  body=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',120,80,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x50\x90\x60'*120)*80))+chunk(b'IEND',b'')
  kw['check']();self.counter.write_text(str(int(self.counter.read_text())+1) if self.counter.exists() else '1');kw['charge'](len(body));kw['save'](dict(finalUrl=url,totalBytes=len(body),etag='"fixture"'));path.write_bytes(body);return dict(finalUrl=url,sizeBytes=len(body))
def install(runtime,counter):runtime.downloads.http=Transfer(counter)
