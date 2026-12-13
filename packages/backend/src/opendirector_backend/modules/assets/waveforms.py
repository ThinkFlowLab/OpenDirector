"""Read-only asset previews: regenerable cache, no project writes or versions."""
from pathlib import Path
from threading import Lock
from typing import Protocol

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from .publication import encoded

FILES='urn:opendirector:contracts:v1:files#/$defs/'
ALGORITHM='peak-v1-512'


class WaveformExtractor(Protocol):
    def extract(self,path:Path,metadata:dict,points:int) -> list[float]: ...


class AudioWaveforms:
    def __init__(self,assets,extractor:WaveformExtractor,cache:Path):
        self.assets,self.extractor,self.cache=assets,extractor,cache
        self._analysis=Lock()

    def read(self,project_id,asset_id):
        # Serialize analysis and recheck the original on every request, including
        # cache hits. A cached waveform must never hide missing/corrupt content.
        with self._analysis:
            content=self.assets.open_content(project_id,asset_id)
            try:
                metadata,fingerprint=content.metadata,content.fingerprint
                if not metadata['mimeType'].startswith('audio/'):
                    raise ContractError('ASSET_KIND_MISMATCH','只有音频素材支持波形预览。')
                path=self.cache/(fingerprint.removeprefix('sha256:')+'-'+ALGORITHM+'.json')
                data=self._cached(path,metadata,fingerprint)
                if data is None:
                    source=self.assets.projects.store.directory(project_id)/'assets'/asset_id
                    peaks=self.extractor.extract(source,metadata,512)
                    data={'algorithm':ALGORITHM,'fingerprint':fingerprint,'duration':metadata['duration'],'peaks':peaks}
                    self.assets.catalog.validate(FILES+'AudioWaveformData',data)
                    self._store(path,data)
                return self.assets.catalog.validate(FILES+'AudioWaveformResponse',{
                    'contractVersion':1,'projectId':project_id,'assetId':asset_id,'waveform':data})
            finally:content.close()

    def purge(self,project_id,assets):
        with self._analysis:
            if not self.cache.exists():return
            self.assets.files.check_directory(self.cache)
            for asset in assets:
                for path in self.cache.glob(asset['fingerprint'].removeprefix('sha256:')+'-*.json'):
                    self.assets.files.remove(path)

    def _cached(self,path,metadata,fingerprint):
        try:
            self.assets.files.check_directory(self.cache)
            with self.assets.files.read(path) as handle:raw=handle.read(128*1024+1)
            if len(raw)>128*1024:return None
            data=self.assets.catalog.validate(FILES+'AudioWaveformData',loads(raw))
            if data['algorithm']==ALGORITHM and data['fingerprint']==fingerprint and data['duration']==metadata['duration']:return data
        except (OSError,ContractError):pass
        return None

    def _store(self,path,data):
        try:
            self.cache.parent.mkdir(parents=True,exist_ok=True)
            self.assets.files.directory(self.cache)
            # A malformed cache is disposable; immutable project files are untouched.
            if path.exists() or path.is_symlink():self.assets.files.remove(path)
            self.assets.files.write_once(path,encoded(data))
        except (OSError,ContractError):pass  # An unwritable cache must not break a usable preview.
