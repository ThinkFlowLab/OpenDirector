"""Rebuild only OpenDirector wheels; preserve the approved third-party Harmony lock."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
from email.parser import BytesParser
from zipfile import ZipFile
import base64
import csv
import io

ROOT=Path(__file__).resolve().parents[2]
DEST=ROOT/'apps/harmony/dependencies'


def product_wheel(path,excluded):
    """Remove only explicitly inventoried development modules; repair wheel RECORD."""
    with ZipFile(path) as archive:
        entries=[(entry,archive.read(entry)) for entry in archive.infolist() if entry.filename not in excluded]
    records=[entry.filename for entry,_ in entries if entry.filename.endswith('.dist-info/RECORD')]
    if len(records)!=1:raise ValueError('Expected one wheel RECORD')
    record=records[0];rows=[]
    for entry,data in entries:
        if entry.filename==record:continue
        digest=base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        rows.append([entry.filename,'sha256='+digest,str(len(data))])
    rows.append([record,'','']);out=io.StringIO(newline='');csv.writer(out,lineterminator='\n').writerows(rows)
    temporary=path.with_suffix('.product-tmp')
    try:
        with ZipFile(temporary,'w') as archive:
            for entry,data in entries:archive.writestr(entry,out.getvalue().encode() if entry.filename==record else data)
        temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)


def main():
    path=DEST/'manifest.json'
    manifest=json.loads(path.read_text())
    third_party=manifest['packages']
    for item in third_party:
        data=(DEST/'wheels'/item['filename']).read_bytes()
        if len(data)!=item['size'] or hashlib.sha256(data).hexdigest()!=item['sha256']:
            raise ValueError('Locked dependency changed: '+item['filename'])
    updated=[]
    for rel in ['packages/contracts','packages/connection','packages/backend','apps/local']:
        subprocess.run([sys.executable,'-m','build','--wheel','--no-isolation','--outdir',str(DEST/'wheels'),str(ROOT/rel)],check=True,stdout=subprocess.DEVNULL)
    excluded=set(json.loads((ROOT/'apps/harmony/product.json').read_text())['excludeWheelMembers'])
    for item in manifest['firstParty']:
        wheel=DEST/'wheels'/item['filename']
        product_wheel(wheel,excluded)
        data=wheel.read_bytes()
        with ZipFile(wheel) as archive:
            names=[n for n in archive.namelist() if n.endswith('.dist-info/METADATA')]
            if len(names)!=1:raise ValueError('Invalid first-party wheel')
            metadata=BytesParser().parsebytes(archive.read(names[0]))
        if metadata['Name']!=item['name'] or metadata['Version']!=item['version']:
            raise ValueError('Unexpected first-party identity')
        updated.append(dict(item,sha256=hashlib.sha256(data).hexdigest(),size=len(data),requiresDist=metadata.get_all('Requires-Dist',[])))
    manifest['firstParty']=updated
    manifest['productProfile']='workbench'
    manifest['excludedDevelopmentModules']=sorted(excluded)
    path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    prepared_path=DEST/'agent-manifest.json'
    if prepared_path.is_file():
        prepared=json.loads(prepared_path.read_text())
        if prepared['packages']==third_party:
            prepared.update(firstParty=updated,productProfile='workbench',excludedDevelopmentModules=sorted(excluded))
            prepared_path.write_text(json.dumps(prepared,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'thirdPartyUnchanged':len(third_party),'rebuiltFirstParty':len(updated),'deviceAccepted':False}))


if __name__=='__main__':main()
