"""Remux accepted video sound into fixed audio-only diagnostic references; no re-encoding."""
import argparse,hashlib,json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def main():
 p=argparse.ArgumentParser();p.add_argument('--ffmpeg',required=True);p.add_argument('--ffprobe',required=True);args=p.parse_args();media=ROOT/'tests/fixtures/harmony/stage/media';payload=media;dest=payload/'audio-references';dest.mkdir(exist_ok=True);refs=[]
 def packets(path):
  return json.loads(subprocess.check_output([args.ffprobe,'-v','error','-select_streams','a:0','-show_packets','-show_data_hash','sha256','-show_entries','packet=data_hash','-of','json',str(path)]))['packets']
 for source,name in [('flash.mp4','mp4.m4a'),('flash.webm','webm.webm')]:
  original=payload/'codec-fixtures'/source;target=dest/name
  subprocess.run([args.ffmpeg,'-v','error','-nostdin','-y','-i',str(original),'-map','0:a:0','-c:a','copy',str(target)],check=True)
  assert packets(original)==packets(target),'Audio packet payload differs'
  value=target.read_bytes();refs.append(dict(path=target.relative_to(payload).as_posix(),size=len(value),sha256=hashlib.sha256(value).hexdigest(),source=source,sourceSha256=hashlib.sha256(original.read_bytes()).hexdigest(),packetPayloadsUnchanged=True))
 reference_manifest=dest/'manifest.json';reference_manifest.write_text(json.dumps(dict(scope='same-audio-packet-reference-without-video',references=refs),indent=2)+'\n');raw=reference_manifest.read_bytes();refs_for_bundle=refs+[dict(path='audio-references/manifest.json',size=len(raw),sha256=hashlib.sha256(raw).hexdigest())]
 path=media/'fixture-manifest.json';manifest=json.loads(path.read_text());manifest['files']=[f for f in manifest['files'] if not f['path'].startswith('audio-references/')]+[{k:r[k] for k in ['path','size','sha256']} for r in refs_for_bundle];manifest['files'].sort(key=lambda f:f['path']);path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
 (media/'audio-references.json').write_text(json.dumps(dict(scope='same-audio-packet-reference-without-video',references=refs),indent=2)+'\n');print(json.dumps(refs))
if __name__=='__main__':main()
