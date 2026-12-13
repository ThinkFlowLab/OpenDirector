"""Bundle the existing React media components for the minimal 4A host page."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
ROOT=Path(__file__).resolve().parents[2]

def main():
 subprocess.run(['node',str(ROOT/'node_modules/vite/bin/vite.js'),'build','--config',str(ROOT/'tests/fixtures/harmony/media.vite.config.ts'),'--configLoader','native'],cwd=ROOT,check=True)
 build=ROOT/'.local/harmony-4a/web-build';dest=ROOT/'tests/fixtures/harmony/stage/python/project-page'
 shutil.copyfile(build/'media-check.html',dest/'media-check.html')
 for n in ['media-check.js','media-check.css']:shutil.copyfile(build/n,dest/n)
 inputs=[]
 for directory in ['apps/web/src','packages/contracts/generated','tests/fixtures/harmony/web']:
  inputs.extend(p for p in (ROOT/directory).rglob('*') if p.is_file())
 inputs.extend(ROOT/p for p in ['tests/fixtures/harmony/media-check.html','tests/fixtures/harmony/media.vite.config.ts',
  'tests/fixtures/harmony/playbackEvidencePlugin.ts','tests/fixtures/harmony/playback-evidence-patches.json',
  'apps/harmony/AppScope/app.json5'])
 record=dict(stage='4D',source='existing React media components with formal edits, timeline render and durable playback/lifecycle observations',files=[dict(path=p.relative_to(ROOT).as_posix(),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(inputs)],artifacts=[dict(path=n,sha256=hashlib.sha256((dest/n).read_bytes()).hexdigest()) for n in ['media-check.html','media-check.js','media-check.css']])
 (ROOT/'tests/fixtures/harmony/stage/media/page-manifest.json').write_text(json.dumps(record,indent=2)+'\n')
if __name__=='__main__':main()
