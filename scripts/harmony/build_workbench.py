"""Build the original workbench and inventory only its production inputs/assets."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[2]
SOURCE=ROOT/'apps/harmony'


def main():
    subprocess.run(['npm','run','build'],cwd=ROOT,check=True)
    built=ROOT/'apps/web/dist';dest=SOURCE/'python/workbench'
    if dest.exists():shutil.rmtree(dest)
    shutil.copytree(built,dest)
    inputs=[ROOT/'apps/web/package.json',ROOT/'apps/web/tsconfig.json',ROOT/'apps/web/vite.config.ts',ROOT/'apps/web/vite.motion.config.ts',ROOT/'apps/web/index.html',ROOT/'package-lock.json']
    for directory in ['apps/web/src','apps/web/public','packages/contracts/generated']:
        inputs.extend(p for p in (ROOT/directory).rglob('*') if p.is_file() and 'harmony-media' not in p.parts and p.name!='harmony-media.html')
    def row(path,base):
        data=path.read_bytes();return dict(path=path.relative_to(base).as_posix(),size=len(data),sha256=hashlib.sha256(data).hexdigest())
    manifest=dict(schemaVersion=1,profile='workbench',applicationVersion=json.loads((SOURCE/'AppScope/app.json5').read_text())['app']['versionName'],
                  files=[row(p,ROOT) for p in sorted(set(inputs))],artifacts=[row(p,dest) for p in sorted(dest.rglob('*')) if p.is_file()])
    (SOURCE/'workbench-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    media=json.loads((SOURCE/'media/manifest.json').read_text())
    policy=json.loads((SOURCE/'product.json').read_text())
    media['files']=[r for r in media['files'] if not any(r['path'].startswith(prefix) for prefix in policy['mediaExcludePrefixes'])]
    media['profile']='workbench'
    (SOURCE/'media/product-manifest.json').write_text(json.dumps(media,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(profile='workbench',inputs=len(manifest['files']),artifacts=len(manifest['artifacts']),mediaFiles=len(media['files']))))


if __name__=='__main__':main()
