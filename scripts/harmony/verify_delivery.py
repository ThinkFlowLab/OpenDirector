"""Read-only audit of a staged Harmony HAP, embedded runtime and offline wheels."""
from __future__ import annotations
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path,PurePosixPath
import re
import subprocess
import struct
import tempfile
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[2]
SOURCE=ROOT/'apps/harmony'


def require(value,message):
    if not value:raise ValueError(message)


def digest(value):return hashlib.sha256(value).hexdigest()


def indexed_media(index,name,filename):
    """Read this SDK's RestoolV2 base-media ID/path directly from the signed HAP."""
    require(index.startswith(b'RestoolV2'),'Unsupported resource index format')
    encoded=name.encode();marker=struct.pack('<I',len(encoded))+encoded
    require(index.count(marker)==1,'Ambiguous resource index name: '+name)
    at=index.index(marker);require(at>=8,'Truncated resource name record')
    identity,offset=struct.unpack_from('<II',index,at-8)
    actual,size,count,qualifier,value=struct.unpack_from('<IIIII',index,offset)
    require(actual==identity and size==20 and count==1 and qualifier==0,'Unexpected base-media record: '+name)
    length=struct.unpack_from('<H',index,value)[0]
    path=index[value+2:value+2+length].decode()
    require(path=='entry/resources/base/media/'+filename,'Indexed media path differs: '+name)
    return identity


def compiled_icon(data,source):
    # The SDK's image transcoder can resize icon PNGs to 512px and slightly
    # round colors/alpha. Compare the rendered artwork at the compiled size.
    from PIL import Image,ImageChops,ImageStat
    with Image.open(BytesIO(data)) as image,Image.open(source) as original:
        require(image.format=='PNG' and image.size in [(512,512),(1024,1024)],'Invalid compiled icon: '+source.name)
        require(original.size==(1024,1024),'Invalid source icon dimensions')
        actual=image.convert('RGBA');expected=original.convert('RGBA').resize(image.size,Image.Resampling.LANCZOS)
        background=Image.new('RGBA',image.size,'#101114')
        difference=ImageChops.difference(Image.alpha_composite(background,actual),Image.alpha_composite(background,expected))
        mean=ImageStat.Stat(difference).mean
        alpha=ImageStat.Stat(ImageChops.difference(actual.getchannel('A'),expected.getchannel('A'))).mean[0]
        require(max(mean[:3])<=3 and alpha<=2,'Compiled icon artwork differs: '+source.name)
        if source.stem.endswith('background'):
            require(original.convert('RGBA').getchannel('A').getextrema()==(255,255),'Source background is transparent')
        return {'size':list(image.size),'renderedMeanAbsoluteError':mean[:3],'alphaMeanAbsoluteError':alpha,
                'alphaRange':list(actual.getchannel('A').getextrema()),'bytesIdentical':data==source.read_bytes()}


def receipt(path):
    value=path.read_bytes();return {'path':str(path),'size':len(value),'sha256':digest(value)}


def elf(value,name):
    require(len(value)>=64 and value[:4]==b'\x7fELF' and value[4:6]==b'\x02\x01' and int.from_bytes(value[18:20],'little')==183,'Not AArch64 ELF: '+name)


def names(archive):
    values=[entry.filename for entry in archive.infolist()]
    require(len(values)==len(set(values)),'Duplicate ZIP entries')
    for value in values:
        path=PurePosixPath(value)
        require(not path.is_absolute() and '..' not in path.parts and '\\' not in value,'Unsafe ZIP entry')
    return values


def signature(hap,tool,java='java'):
    with tempfile.TemporaryDirectory(prefix='opendirector-hap-verify-') as temporary:
        temporary=Path(temporary)
        # Avoid many small Java reads across a mounted Windows drive. Verify
        # byte-identical local inputs, retaining their hashes in the receipt.
        hap_bytes=hap.read_bytes();tool_bytes=tool.read_bytes()
        local_hap=temporary/'application.hap';local_tool=temporary/'hap-sign-tool.jar'
        local_hap.write_bytes(hap_bytes);local_tool.write_bytes(tool_bytes)
        require(digest(local_hap.read_bytes())==digest(hap_bytes),'Staged HAP differs')
        require(digest(local_tool.read_bytes())==digest(tool_bytes),'Staged verifier differs')
        result=subprocess.run([java,'-jar',str(local_tool),'verify-app','-inFile',str(local_hap),
            '-outCertChain',str(temporary/'certchain.cer'),'-outProfile',str(temporary/'profile.p7b')],
            capture_output=True,text=True,timeout=120)
        output=result.stdout+result.stderr
        require(result.returncode==0 and 'verify-app success' in output,'SDK signature verification failed')
        require('verify codesign success' in output and 'Digest verify result: true' in output,'Code or digest verification did not pass')
        return {'passed':True,'toolSha256':digest(tool_bytes),'verificationInputSha256':digest(hap_bytes),'stagedLocally':True,
                'hapSignatureVerified':True,'nativeCodeSignVerified':True,
                'digestVerified':True,'permissionSignVerified':'verify permission sign success' in output,
                'privateSigningMaterialRead':False,'certificateContentsPrinted':False}


def verify(project,signature_tool=None,baseline=None):
    project=project.resolve()
    app=json.loads((SOURCE/'AppScope/app.json5').read_text())['app']
    expected_ability=json.loads((SOURCE/'entry/src/main/module.json5').read_text())['module']['abilities'][0]
    hnp_config=json.loads((SOURCE/'runtime/hnp.json').read_text())
    dependencies=json.loads((SOURCE/'dependencies/manifest.json').read_text())
    payload=json.loads((SOURCE/'runtime/payload-manifest.json').read_text())
    product=json.loads((SOURCE/'product.json').read_text())
    page_manifest=json.loads((SOURCE/'workbench-manifest.json').read_text())
    hap=project/'entry/build/default/outputs/default/entry-default-signed.hap'
    hnp=project/'hnp/arm64-v8a/opendirectorruntime.hnp'
    result={'schemaVersion':1,'scope':'development-artifact-audit','deviceAcceptanceInferred':False,
            'bundleName':app['bundleName'],'applicationVersion':app['versionName'],'versionCode':app['versionCode'],
            'signedHap':receipt(hap),'hnp':receipt(hnp)}
    for member in product['excludeWheelMembers']:
        directory=ROOT/('apps/local/src' if member.startswith('opendirector_local/') else 'packages/backend/src')
        require(not (directory/member).exists(),'Development module remains in production source: '+member)
    for player in ['TimelinePlayer.tsx','PreviewMedia.tsx']:
        source=(ROOT/'apps/web/src/workbench'/player).read_text()
        for marker in ['onDiagnostics','onResources','__OPENDIRECTOR_MEDIA_DIAGNOSTICS__','synchronizingSeconds','media-disposed','timeline-disposed']:
            require(marker not in source,'Development evidence remains in player source: '+player+': '+marker)
    result['developmentModulesAndPlayerEvidenceAbsentFromSource']=True
    if baseline:
        expected=json.loads(baseline.read_text())['checks']['sdkBuild']['artifactReceipt']
        require(result['signedHap']['sha256']==expected['signedHap']['sha256'] and result['hnp']['sha256']==expected['hnp']['sha256'],'Artifacts differ from the previously built validation baseline')
        result['matchesPreviousSignedBaseline']=True
    exported=json.loads((project/'source-manifest.json').read_text())
    require(exported['bundleName']==app['bundleName'],'Wrong exported project identity')
    for entry in exported['files']:
        name=PurePosixPath(entry['path']);require(not name.is_absolute() and '..' not in name.parts,'Unsafe source manifest path')
        value=(project/name).read_bytes()
        require(digest(value)==entry['sha256'] and value==(SOURCE/name).read_bytes(),'Managed source differs: '+str(name))
    result['managedFilesVerified']=len(exported['files'])
    native_files=[];wheel_files=0;own_python_files=0
    modules={'opendirector_contracts':ROOT/'packages/contracts/src','opendirector_connection':ROOT/'packages/connection/src',
             'opendirector_backend':ROOT/'packages/backend/src','opendirector_local':ROOT/'apps/local/src'}
    with ZipFile(hap) as outer:
        outer_names=names(outer);module=json.loads(outer.read('module.json'))
        require(module['app']['bundleName']==app['bundleName'] and module['app']['versionName']==app['versionName'] and module['app']['versionCode']==app['versionCode'],'Compiled application identity/version differs')
        require(module['module']['name']=='entry' and module['module']['deviceTypes']==['2in1'],'Wrong target application module')
        ability=next(a for a in module['module']['abilities'] if a['name']==expected_ability['name'])
        require(module['app']['icon']==app['icon']==ability['icon']==expected_ability['icon'],'Compiled application/launcher icons differ')
        require(ability['startWindowIcon']==expected_ability['startWindowIcon'],'Compiled starting-window icon differs')
        require(set(ability['supportWindowMode'])==set(expected_ability['supportWindowMode']),'Compiled window modes differ')
        metadata={item['name']:item.get('value') for item in ability['metadata']}
        require(metadata.get('ohos.ability.window.isMaximize')=='true','Compiled startup maximization missing')
        require(set(ability['supportWindowMode'])=={'fullscreen','split','floating'},'Window restore/split support missing')
        brand=SOURCE/'AppScope/resources/base/media'
        icon_files=sorted(brand.glob('opendirector_icon*'))
        require(len(icon_files)==3,'Brand resource set missing')
        index=outer.read('resources.index')
        identities={source.stem:indexed_media(index,source.stem,source.name) for source in icon_files}
        require(ability['iconId']==module['app']['iconId']==identities['opendirector_icon'],'Application icon ID differs')
        require(ability['startWindowIconId']==identities['opendirector_icon_foreground'],'Starting-window icon ID differs')
        layered=json.loads(outer.read('resources/base/media/opendirector_icon.json'))['layered-image']
        expected_layered=json.loads((brand/'opendirector_icon.json').read_bytes())['layered-image']
        require(set(layered)==set(expected_layered),'Compiled layered icon fields differ')
        for key,reference in expected_layered.items():
            require(layered[key]=='$media:'+str(identities[reference.removeprefix('$media:')]),'Layered icon ID differs: '+key)
        result['compiledIconImages']={source.name:compiled_icon(outer.read('resources/base/media/'+source.name),source)
                                      for source in icon_files if source.suffix=='.png'}
        result['brandResourceIndexReferencesVerified']=True
        require(not any(n in outer_names for n in ['resources/base/media/foreground.png','resources/base/media/background.png',
                                                  'resources/base/media/layered_image.json','resources/base/media/startIcon.png']),
                'Template icon remains in application package')
        result['brandIconResourcesVerified']=len(icon_files)
        result['startingWindowBrandIconVerified']=True
        result['startupMaximizationVerified']=True
        result['windowRestoreAndSplitModesRetained']=True
        require(module['module']['hnpPackages']==[{'package':'opendirectorruntime.hnp','type':'private','independentSign':False}],'Wrong private HNP declaration')
        embedded=outer.read('hnp/arm64-v8a/opendirectorruntime.hnp');require(embedded==hnp.read_bytes(),'Embedded HNP differs')
        for name in outer_names:
            if re.search(r'\.so(\.\d+)*$',name):elf(outer.read(name),name);native_files.append(name)
        native=outer.read('libs/arm64-v8a/libopendirectorprobe.so')
        require(('opendirectorruntime_'+hnp_config['version']).encode() in native,'Native launcher HNP version differs')
        for source in (SOURCE/'entry/src/main/resources/rawfile').rglob('*'):
            if source.is_file() and source.relative_to(SOURCE/'entry/src/main/resources/rawfile').parts[0] in product['rawDirectories']:
                require(outer.read('resources/rawfile/'+source.relative_to(SOURCE/'entry/src/main/resources/rawfile').as_posix())==source.read_bytes(),'Raw page differs: '+str(source))
        require(not any(n.startswith(('resources/rawfile/host/','resources/rawfile/probe/')) for n in outer_names),'Stage raw page remains in product HAP')
        native_bridge=outer.read('libs/arm64-v8a/libopendirectorprobe.so')
        for name in [b'runDiagnostics',b'takeEvents',b'cancelDiagnostics',b'runtime_probe.py']:
            require(name not in native_bridge,'Development native entry remains: '+name.decode())
        for name in [b'runHostLink',b'startHost',b'readHost',b'stopHost']:
            require(name in native_bridge,'Production native entry missing: '+name.decode())
        result['nativeDevelopmentExportsAbsent']=True

        with ZipFile(BytesIO(embedded)) as inner:
            inner_names=names(inner);configs=[n for n in inner_names if n=='hnp.json' or n.endswith('/hnp.json')]
            require(len(configs)==1,'Unexpected HNP config count');prefix=configs[0][:-8]
            require(json.loads(inner.read(configs[0]))==hnp_config,'Embedded HNP version/config differs')
            for name in inner_names:
                if name.endswith('/bin/python3.12') or re.search(r'\.so(\.\d+)*$',name):elf(inner.read(name),name);native_files.append(name)
            # Runtime payload is matched byte-for-byte except zlib, which is built
            # by the SDK and independently covered by ABI and signature checks.
            for entry in payload['files']:
                value=inner.read(prefix+entry['path']);require(len(value)==entry['size'] and digest(value)==entry['sha256'],'CPython payload differs: '+entry['path'])
            extra_path=SOURCE/'runtime/extra-libraries.json'
            if extra_path.exists():
                extras=json.loads(extra_path.read_text())['files']
                for entry in extras:
                    value=inner.read(prefix+entry['destination'])
                    require(len(value)==entry['size'] and digest(value)==entry['sha256'],'SDK support library differs: '+entry['name'])
                    elf(value,entry['name'])
                result['sdkSupportLibrariesVerified']=len(extras)
            sources=[SOURCE/'python'/name for name in product['pythonFiles']]
            sources.extend(p for p in (SOURCE/'python/certs').rglob('*') if p.is_file())
            sources.extend(SOURCE/'python/workbench'/entry['path'] for entry in page_manifest['artifacts'])
            expected_app={'vendor/manifest.json','media/manifest.json'}
            for source in sources:
                relative=source.relative_to(SOURCE/'python').as_posix()
                require(inner.read(prefix+'app/'+relative)==source.read_bytes(),'Application Python/page differs: '+relative)
                expected_app.add(relative)
            media_path=SOURCE/'media/product-manifest.json'
            if media_path.exists():
                media=json.loads(media_path.read_text())
                require(json.loads(inner.read(prefix+'app/media/manifest.json'))==media,'Media inventory differs')
                for entry in media['files']:
                    value=inner.read(prefix+'app/media/'+entry['path'])
                    require(len(value)==entry['size'] and digest(value)==entry['sha256'],'Media payload differs: '+entry['path'])
                    expected_app.add('media/'+entry['path'])
                    if entry['path'] in {'bin/ffmpeg','bin/ffprobe'}:
                        elf(value,entry['path']);native_files.append(prefix+'app/media/'+entry['path'])
                for entry in page_manifest['files']:
                    require(digest((ROOT/entry['path']).read_bytes())==entry['sha256'],'Workbench source changed since build: '+entry['path'])
                for entry in page_manifest['artifacts']:
                    require(digest(inner.read(prefix+'app/workbench/'+entry['path']))==entry['sha256'],'Workbench artifact differs: '+entry['path'])
                scripts=b'\n'.join(inner.read(prefix+'app/workbench/'+entry['path']) for entry in page_manifest['artifacts'] if entry['path'].endswith('.js'))
                for marker in [b'timeline-disposed',b'media-disposed',b'synchronizingSeconds',b'joinElapsedMs']:
                    require(marker not in scripts,'Development media evidence remains in workbench: '+marker.decode())
                result['mediaEvidenceCompiledOut']=True
                result['mediaFilesVerified']=len(media['files'])
                result['workbenchSourceFilesVerified']=len(page_manifest['files'])
            require(json.loads(inner.read(prefix+'app/vendor/manifest.json'))==dependencies,'Dependency inventory differs')
            seen=set()
            for package in dependencies['packages']+dependencies['firstParty']:
                value=(SOURCE/'dependencies/wheels'/package['filename']).read_bytes()
                require(len(value)==package['size'] and digest(value)==package['sha256'],'Wheel hash differs: '+package['filename'])
                with ZipFile(BytesIO(value)) as wheel:
                    for name in names(wheel):
                        if name.endswith('/'):continue
                        require(name not in seen,'Overlapping wheel member: '+name);seen.add(name)
                        content=wheel.read(name);require(inner.read(prefix+'app/vendor/'+name)==content,'Bundled wheel file differs: '+name);wheel_files+=1
                        expected_app.add('vendor/'+name)
                        top=name.split('/')[0]
                        if top in modules and name.endswith('.py'):
                            require((modules[top]/name).read_bytes()==content,'First-party Python source differs: '+name);own_python_files+=1
            for name in product['excludeWheelMembers']:
                require(prefix+'app/vendor/'+name not in inner_names,'Development Python module remains: '+name)
            actual_app={n[len(prefix+'app/'):] for n in inner_names if n.startswith(prefix+'app/') and not n.endswith('/')}
            require(actual_app==expected_app,'Unexpected/missing product app payload: '+str(sorted(actual_app.symmetric_difference(expected_app))[:12]))
            result['productProfile']='workbench'
            result['productPayloadFilesVerified']=len(actual_app)
            result['excludedDevelopmentModulesVerified']=len(product['excludeWheelMembers'])
            result['stagePagesAndFixturesAbsent']=True
    result.update(passed=True,embeddedHnpMatches=True,embeddedPagesMatch=True,embeddedDependencyManifestMatches=True,
        nativeRuntimeRootMatchesVersion=True,runtimePayloadFilesVerified=len(payload['files']),
        thirdPartyWheelsVerified=len(dependencies['packages']),firstPartyWheelsVerified=len(dependencies['firstParty']),
        wheelMembersVerified=wheel_files,firstPartyPythonSourcesVerified=own_python_files,
        aarch64ElfFilesVerified=len(native_files),nativeFiles=native_files)
    result['signatureVerification']=signature(hap,signature_tool) if signature_tool else {'passed':None,'reason':'SDK signature tool not supplied; this audit alone does not attest the signature'}
    if signature_tool:
        require(result['signatureVerification']['verificationInputSha256']==result['signedHap']['sha256'],
                'HAP changed between content audit and cryptographic verification')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=ROOT.parent/'DevEcoStudioProjects/OpenDirectorHarmony')
    parser.add_argument('--signature-tool',type=Path)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    try:value=verify(args.project,args.signature_tool,args.baseline)
    except (ValueError,OSError,KeyError,subprocess.SubprocessError) as error:parser.exit(1,str(error)+'\n')
    if args.output:args.output.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({key:item for key,item in value.items() if key!='nativeFiles'},ensure_ascii=False,indent=2))
