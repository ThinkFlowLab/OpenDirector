"""Disposable thumbnail cache, verified source leases even on cache hits."""
from threading import RLock

from opendirector_contracts import ContractError

ALGORITHM='still-v1-512'
LIMIT=3*1024*1024


class MediaThumbnails:
    def __init__(self,assets,extractor,cache):
        self.assets,self.extractor,self.cache=assets,extractor,cache
        # Single decode at a time; thumbnail work cannot fan out into media processes.
        self._analysis=RLock()

    def read(self,project_id,asset_id):
        with self._analysis:
            content=self.assets.open_content(project_id,asset_id)
            try:
                if not content.metadata['mimeType'].startswith(('image/','video/')):
                    raise ContractError('ASSET_KIND_MISMATCH','只有图片和视频支持静态缩略图。')
                key=content.fingerprint.removeprefix('sha256:')+'-'+ALGORITHM
                path=self.cache/(key+'.png')
                data=None
                try:
                    self.assets.files.check_directory(self.cache)
                    with self.assets.files.read(path) as handle:data=handle.read(LIMIT+1)
                    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data)>LIMIT:data=None
                except (OSError,ContractError):pass
                if data is None:
                    source=self.assets.projects.store.directory(project_id)/'assets'/asset_id
                    data=self.extractor.extract(source)
                    # External replacement during decoding must not publish an old cache hit.
                    checked=self.assets.open_content(project_id,asset_id);checked.close()
                    try:
                        self.cache.parent.mkdir(parents=True,exist_ok=True)
                        self.assets.files.directory(self.cache)
                        if path.exists() or path.is_symlink():self.assets.files.remove(path)
                        self.assets.files.write_once(path,data)
                        # Regenerable cache is bounded, independently of project retention.
                        entries=sorted(self.cache.glob('*-'+ALGORITHM+'.png'),key=lambda p:p.stat().st_mtime)
                        for old in entries[:-256]:self.assets.files.remove(old)
                    except (OSError,ContractError):pass
                return data,key
            finally:content.close()

    def purge(self,project_id,assets):
        # Cached bytes are never an availability authority. Do not wait for an
        # unrelated asset's decoder while finalizing a formal deletion.
        try:
            if not self.cache.exists():return
            self.assets.files.check_directory(self.cache)
            for asset in assets:
                path=self.cache/(asset['fingerprint'].removeprefix('sha256:')+'-'+ALGORITHM+'.png')
                self.assets.files.remove(path)
        except (OSError,ContractError):pass
