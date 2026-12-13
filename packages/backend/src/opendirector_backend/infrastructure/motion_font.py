"""Application-owned motion font, shared by previews and frozen output sessions."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from opendirector_contracts import ContractError

@lru_cache(maxsize=8)
def identity(path,signature):return 'sha256:'+sha256(Path(path).read_bytes()).hexdigest()

class MotionFont:
    def __init__(self,path):self.path=Path(path)
    def fingerprint(self):
        if not self.path.is_file() or self.path.stat().st_size>32*1024*1024:
            raise ContractError('MOTION_FONT_MISSING','应用动效字体不可用。')
        s=self.path.stat();return identity(str(self.path),(s.st_size,s.st_mtime_ns,s.st_ctime_ns))
    def read(self,expected):
        if expected!=self.fingerprint():raise ContractError('MOTION_FONT_CHANGED','原动效绘制字体已变化。')
        raw=self.path.read_bytes()
        if 'sha256:'+sha256(raw).hexdigest()!=expected:raise ContractError('MOTION_FONT_CHANGED','动效字体内容校验失败。')
        return raw
