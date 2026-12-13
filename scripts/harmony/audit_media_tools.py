"""Static target artifact audit; explicitly makes no device execution claim."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[2]

def symbols(path):
 text=subprocess.check_output(['readelf','--dyn-syms','--wide',str(path)],text=True)
 return {line.split()[-1].split('@')[0] for line in text.splitlines() if len(line.split())>=8 and line.split()[6]!='UND'}

def main():
 p=argparse.ArgumentParser();p.add_argument('--sdk-native',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 folder=ROOT/'apps/harmony/media';bundle=folder/'payload';m=json.loads((folder/'manifest.json').read_text());results=[]
 exports=symbols(a.sdk_native/'sysroot/usr/lib/aarch64-linux-ohos/libc.so')
 for item in m['files']:
  b=(bundle/item['path']).read_bytes();assert len(b)==item['size'] and hashlib.sha256(b).hexdigest()==item['sha256'],item['path']
 for name in ['ffmpeg','ffprobe']:
  file=bundle/'bin'/name;b=file.read_bytes();assert b[:6]==b'\x7fELF\x02\x01' and int.from_bytes(b[18:20],'little')==183
  if m['stage']=='4B-codecs':
   for codec in ['libwebp','libmp3lame','libvorbis','libopus','libvpx']:
    assert ('--enable-'+codec).encode() in b,codec
  dyn=subprocess.check_output(['readelf','-d',str(file)],text=True);needed=re.findall(r'\(NEEDED\).*?\[(.*?)\]',dyn);assert needed==['libc.so'],needed
  prog=subprocess.check_output(['readelf','-l',str(file)],text=True);assert '/lib/ld-musl-aarch64.so.1' in prog
  table=subprocess.check_output(['readelf','--dyn-syms','--wide',str(file)],text=True)
  undefined={line.split()[-1].split('@')[0] for line in table.splitlines() if len(line.split())>=8 and line.split()[6]=='UND' and line.split()[4]!='WEAK'}
  missing=sorted(undefined-exports);assert not missing,missing
  results.append(dict(name=name,aarch64=True,pie=True,needed=needed,undefinedSymbolsResolvedAgainstFixedSdk=len(undefined),deviceExecuted=False))
 for item in m['sources']:
  b=(folder/'source-archives'/item['filename']).read_bytes();assert hashlib.sha256(b).hexdigest()==item['sha256']
 data=dict(stage=m['stage'],scope='static-target-artifact-audit',passed=True,tools=results,verifiedFiles=len(m['files']),sourceArchivesVerified=len(m['sources']),deviceExecuted=False,deviceAccepted=False)
 a.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');print(json.dumps(data))
if __name__=='__main__':main()
