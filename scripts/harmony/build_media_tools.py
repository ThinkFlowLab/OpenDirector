"""Build the 4A OHOS tools from pinned sources; never use host codec libraries.

Linux clang/lld plus the fixed OHOS SDK headers, libraries and compiler-rt are
used for cross compilation. Compilation is not a device execution claim.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'.local/harmony-4a'

def main():
 p=argparse.ArgumentParser();p.add_argument('--sdk-native',type=Path,required=True);p.add_argument('--clang-bin',type=Path,required=True);p.add_argument('--cmake',type=Path,required=True);p.add_argument('--jobs',type=int,default=4);p.add_argument('--profile',choices=['4a','4b-codecs'],default='4a');a=p.parse_args()
 sdk=a.sdk_native.resolve();tools=a.clang_bin.resolve();cmake=a.cmake.resolve();prefix=WORK/'prefix';src=WORK/'sources';src.mkdir(parents=True,exist_ok=True);prefix.mkdir(exist_ok=True);wrappers=WORK/'wrappers';wrappers.mkdir(exist_ok=True)
 inventory=[i for i in json.loads((ROOT/'apps/harmony/media/sources.json').read_text()) if a.profile in i.get('profiles',['4a','4b-codecs'])]
 for i in inventory:
  archive=src/i['filename']
  if not archive.exists():archive.write_bytes(urlopen(i['url'],timeout=120).read())
  if hashlib.sha256(archive.read_bytes()).hexdigest()!=i['sha256']:raise ValueError('Source changed: '+i['filename'])
  with tarfile.open(archive) as t:
   for m in t.getmembers():
    if m.name.startswith('/') or '..' in Path(m.name).parts or m.issym() or m.islnk():raise ValueError('Unsafe source entry')
   top=t.getnames()[0].split('/')[0]
   if not (src/'unpacked'/top).exists():t.extractall(src/'unpacked',filter='data')
 common=['--target=aarch64-linux-ohos',f'--sysroot={sdk}/sysroot','-fPIC','-O2','-Wno-unused-command-line-argument','-fuse-ld=lld',f'-B{tools}',f'-L{sdk}/llvm/lib/aarch64-linux-ohos',f'-rtlib=compiler-rt',f'-resource-dir={sdk}/llvm/lib/clang/15.0.4']
 for name,compiler,flags in [('cc','clang',[]),('cxx','clang++',['-nostdinc++','-isystem',str(sdk/'llvm/include/libcxx-ohos/include/c++/v1'),'-stdlib=libc++'])]:
  f=wrappers/name;f.write_text('#!/bin/sh\nexec '+shlex.join([str(tools/compiler),*common,*flags])+' "$@"\n');f.chmod(0o755)
 env={**os.environ,'CC':str(wrappers/'cc'),'CXX':str(wrappers/'cxx'),'LD':str(wrappers/'cxx'),'AR':str(tools/'llvm-ar'),'RANLIB':str(tools/'llvm-ranlib'),'STRIP':str(tools/'llvm-strip'),'PKG_CONFIG':str(WORK/'build-tools/root/usr/bin/pkgconf'),'LD_LIBRARY_PATH':str(WORK/'build-tools/root/usr/lib/x86_64-linux-gnu'),'PKG_CONFIG_LIBDIR':str(prefix/'lib/pkgconfig'),'PKG_CONFIG_PATH':str(prefix/'lib/pkgconfig')}
 logs=WORK/'build-logs';logs.mkdir(exist_ok=True)
 def run(name,args,cwd):
  print(name,flush=True)
  with (logs/(name+'.log')).open('w') as f:
   result=subprocess.run([str(v) for v in args],cwd=cwd,env=env,stdout=f,stderr=subprocess.STDOUT)
  if result.returncode:raise RuntimeError(f'{name} failed: {logs/(name+".log")}')
 sources=src/'unpacked'
 x=sources/'x264-stable'
 if not (prefix/'lib/libx264.a').exists():
  run('x264-configure',['./configure','--host=aarch64-linux-musl',f'--prefix={prefix}','--enable-static','--enable-pic','--disable-cli','--disable-asm','--disable-opencl'],x)
  run('x264-make',['make',f'-j{a.jobs}'],x);run('x264-install',['make','install'],x)
 for name,folder,extra in [('freetype','freetype-2.14.1',['-DFT_DISABLE_ZLIB=ON','-DFT_DISABLE_BZIP2=ON','-DFT_DISABLE_PNG=ON','-DFT_DISABLE_HARFBUZZ=ON','-DFT_DISABLE_BROTLI=ON']),('harfbuzz','harfbuzz-12.2.0',['-DHB_BUILD_SUBSET=OFF','-DHB_BUILD_UTILS=OFF','-DHB_HAVE_FREETYPE=ON',f'-DFREETYPE_INCLUDE_DIRS={prefix}/include/freetype2',f'-DFREETYPE_LIBRARY={prefix}/lib/libfreetype.a',f'-DCMAKE_PREFIX_PATH={prefix}','-DHB_HAVE_GLIB=OFF','-DHB_HAVE_ICU=OFF'])]:
  build=WORK/(name+'-build')
  if not (prefix/f'lib/lib{name}.a').exists():
   run(name+'-configure',[cmake,'-S',sources/folder,'-B',build,'-DCMAKE_SYSTEM_NAME=Linux','-DCMAKE_SYSTEM_PROCESSOR=aarch64',f'-DCMAKE_C_COMPILER={wrappers}/cc',f'-DCMAKE_CXX_COMPILER={wrappers}/cxx',f'-DCMAKE_AR={tools}/llvm-ar',f'-DCMAKE_RANLIB={tools}/llvm-ranlib','-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY','-DBUILD_SHARED_LIBS=OFF','-DCMAKE_BUILD_TYPE=Release',f'-DCMAKE_INSTALL_PREFIX={prefix}',*extra],WORK)
   run(name+'-make',[cmake,'--build',build,'--parallel',str(a.jobs)],WORK);run(name+'-install',[cmake,'--install',build],WORK)
 # Use the already pinned application zlib source, required by PNG decoding.
 zsrc=ROOT/'apps/harmony/third_party/zlib';zbuild=WORK/'zlib-static';zbuild.mkdir(exist_ok=True)
 if not (prefix/'lib/libz.a').exists():
  units='adler32 compress crc32 deflate gzclose gzlib gzread gzwrite infback inffast inflate inftrees trees uncompr zutil'.split()
  for unit in units:run('zlib-'+unit,[wrappers/'cc','-DZ_HAVE_UNISTD_H',f'-I{zsrc}','-c',zsrc/(unit+'.c'),'-o',zbuild/(unit+'.o')],WORK)
  run('zlib-archive',[tools/'llvm-ar','rcs',prefix/'lib/libz.a',*[zbuild/(u+'.o') for u in units]],WORK)
  for n in ['zlib.h','zconf.h']:shutil.copyfile(zsrc/n,prefix/'include'/n)
  (prefix/'lib/pkgconfig/zlib.pc').write_text(f'prefix={prefix}\nlibdir=${{prefix}}/lib\nincludedir=${{prefix}}/include\nName: zlib\nDescription: pinned application zlib\nVersion: 1.3.1\nLibs: -L${{libdir}} -lz\nCflags: -I${{includedir}}\n')
 if a.profile=='4b-codecs':
  from build_extra_codecs import build_extra
  build_extra(WORK,prefix,sources,tools,cmake,wrappers,env,a.jobs,run)
 ff=sources/'ffmpeg-8.0.1';build=WORK/'ffmpeg-build';build.mkdir(exist_ok=True)
 config=[str(ff/'configure'),f'--prefix={prefix}',f'--cc={wrappers}/cc',f'--cxx={wrappers}/cxx',f'--ar={tools}/llvm-ar',f'--nm={tools}/llvm-nm',f'--ranlib={tools}/llvm-ranlib',f'--strip={tools}/llvm-strip','--enable-cross-compile','--target-os=linux','--arch=aarch64','--disable-autodetect','--enable-gpl','--enable-libx264','--enable-libfreetype','--enable-libharfbuzz','--enable-zlib','--disable-shared','--enable-static','--enable-pic','--disable-doc','--disable-debug','--disable-ffplay','--disable-network','--disable-asm','--enable-pthreads',f'--pkg-config={WORK}/build-tools/root/usr/bin/pkgconf','--pkg-config-flags=--static',f'--extra-cflags=-I{prefix}/include',f'--extra-ldflags=-L{prefix}/lib', '--extra-libs=-lc++_static -lc++abi -lunwind -lm']
 if a.profile=='4b-codecs':config+=['--enable-libwebp','--enable-libmp3lame','--enable-libvorbis','--enable-libopus','--enable-libvpx']
 signature=hashlib.sha256(json.dumps(config).encode()).hexdigest();stamp=build/'opendirector-config.sha256'
 if not stamp.exists() or stamp.read_text()!=signature or not (build/'config.h').exists():
  run('ffmpeg-configure',config,build);stamp.write_text(signature)
 run('ffmpeg-make',['make',f'-j{a.jobs}'],build)
 dest=ROOT/'apps/harmony/media/payload';(dest/'bin').mkdir(parents=True,exist_ok=True);(dest/'licenses').mkdir(exist_ok=True)
 archives=ROOT/'apps/harmony/media/source-archives';archives.mkdir(exist_ok=True)
 for i in inventory:shutil.copyfile(src/i['filename'],archives/i['filename'])
 for name in ['ffmpeg','ffprobe']:
  shutil.copyfile(build/name,dest/'bin'/name);subprocess.run([str(tools/'llvm-strip'),str(dest/'bin'/name)],check=True);(dest/'bin'/name).chmod(0o755)
 for folder,file,label in [('ffmpeg-8.0.1','COPYING.GPLv2','FFmpeg-GPLv2.txt'),('x264-stable','COPYING','x264-COPYING.txt'),('freetype-2.14.1','docs/FTL.TXT','FreeType-FTL.txt'),('freetype-2.14.1','docs/GPLv2.TXT','FreeType-GPLv2.txt'),('harfbuzz-12.2.0','COPYING','HarfBuzz-COPYING.txt')]:shutil.copyfile(sources/folder/file,dest/'licenses'/label)
 if a.profile=='4b-codecs':
  for folder,file,label in [('libwebp-1.6.0','COPYING','WebP-COPYING.txt'),('libwebp-1.6.0','PATENTS','WebP-PATENTS.txt'),('libvpx-1.15.2','LICENSE','libvpx-LICENSE.txt'),('libvpx-1.15.2','PATENTS','libvpx-PATENTS.txt'),('opus-1.5.2','COPYING','Opus-COPYING.txt'),('libogg-1.3.6','COPYING','Ogg-COPYING.txt'),('libvorbis-1.3.7','COPYING','Vorbis-COPYING.txt'),('lame-3.100','COPYING','LAME-COPYING.txt')]:shutil.copyfile(sources/folder/file,dest/'licenses'/label)
 shutil.copyfile(ROOT/'apps/harmony/third_party/zlib/LICENSE',dest/'licenses/zlib-LICENSE.txt')
 files=[dict(path=f.relative_to(dest).as_posix(),size=f.stat().st_size,sha256=hashlib.sha256(f.read_bytes()).hexdigest()) for f in sorted(dest.rglob('*')) if f.is_file()]
 info=dict(schemaVersion=1,stage='4A' if a.profile=='4a' else '4B-codecs',target='aarch64-linux-ohos',sdk='26.0.1',ffmpeg='8.0.1',license='GPL-2.0-or-later',sources=inventory,zlibSource=json.loads((ROOT/'apps/harmony/runtime/zlib-source.json').read_text()),fontSource=json.loads((ROOT/'apps/harmony/media/font.json').read_text()),configure=config,compiler=subprocess.check_output([str(tools/'clang'),'--version'],text=True).splitlines()[0],files=files,deviceExecuted=False)
 if a.profile=='4b-codecs':info['codecBuildPolicy']=dict(libvpx='NEON/dotprod/i8mm/SVE/SVE2 and runtime CPU detection disabled',webp='SIMD disabled',opus='upstream aarch64 NEON baseline; DRED and OSCE disabled',threads='editor encode commands use one output thread')
 (ROOT/'apps/harmony/media/manifest.json').write_text(json.dumps(info,indent=2)+'\n');print(json.dumps(dict(built=True,files=len(files),deviceExecuted=False)))

if __name__=='__main__':main()
