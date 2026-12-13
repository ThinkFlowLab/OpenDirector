"""Build the additional 4B codec libraries against the fixed OHOS SDK inputs."""
from pathlib import Path


def build_extra(work,prefix,sources,tools,cmake,wrappers,env,jobs,run):
    args=['-DCMAKE_SYSTEM_NAME=Linux','-DCMAKE_SYSTEM_PROCESSOR=aarch64',
          f'-DCMAKE_C_COMPILER={wrappers}/cc',f'-DCMAKE_CXX_COMPILER={wrappers}/cxx',
          f'-DCMAKE_AR={tools}/llvm-ar',f'-DCMAKE_RANLIB={tools}/llvm-ranlib',
          '-DCMAKE_HAVE_LIBC_PTHREAD=1','-DCMAKE_POLICY_VERSION_MINIMUM=3.5','-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY','-DBUILD_SHARED_LIBS=OFF',
          '-DCMAKE_BUILD_TYPE=Release',f'-DCMAKE_INSTALL_PREFIX={prefix}',f'-DCMAKE_PREFIX_PATH={prefix}']
    def cmake_build(name,folder,extra,marker):
        directory=work/(name+'-build')
        run(name+'-configure',[cmake,'-S',sources/folder,'-B',directory,*args,*extra],work)
        run(name+'-make',[cmake,'--build',directory,'--parallel',str(jobs)],work)
        run(name+'-install',[cmake,'--install',directory],work)
    cmake_build('webp','libwebp-1.6.0',['-DWEBP_BUILD_ANIM_UTILS=OFF','-DWEBP_BUILD_CWEBP=OFF','-DWEBP_BUILD_DWEBP=OFF','-DWEBP_BUILD_GIF2WEBP=OFF','-DWEBP_BUILD_IMG2WEBP=OFF','-DWEBP_BUILD_VWEBP=OFF','-DWEBP_BUILD_WEBPINFO=OFF','-DWEBP_BUILD_EXTRAS=OFF','-DWEBP_BUILD_WEBPMUX=OFF','-DWEBP_USE_THREAD=ON','-DWEBP_ENABLE_SIMD=OFF'],'libwebp.a')
    cmake_build('ogg','libogg-1.3.6',['-DBUILD_TESTING=OFF','-DINSTALL_DOCS=OFF'],'libogg.a')
    cmake_build('vorbis','libvorbis-1.3.7',['-DBUILD_TESTING=OFF',f'-DOGG_INCLUDE_DIR={prefix}/include',f'-DOGG_LIBRARY={prefix}/lib/libogg.a'],'libvorbisenc.a')
    cmake_build('opus','opus-1.5.2',['-DOPUS_BUILD_PROGRAMS=OFF','-DOPUS_BUILD_TESTING=OFF','-DOPUS_INSTALL_PKG_CONFIG_MODULE=ON','-DOPUS_DRED=OFF','-DOPUS_OSCE=OFF'],'libopus.a')
    if not (prefix/'lib/libmp3lame.a').exists():
        folder=sources/'lame-3.100'
        run('lame-configure',['./configure','--host=aarch64-linux-musl',f'--prefix={prefix}','--enable-static','--disable-shared','--disable-frontend','--disable-analyzer-hooks','--disable-decoder','--with-pic'],folder)
        run('lame-make',['make',f'-j{jobs}'],folder);run('lame-install',['make','install'],folder)
    if not (prefix/'lib/libvpx.a').exists():
        directory=work/'vpx-build';directory.mkdir(exist_ok=True)
        # Keep the baseline scalar path: no unverified optional Arm ISA dispatch.
        run('vpx-configure',[sources/'libvpx-1.15.2/configure',f'--prefix={prefix}','--target=arm64-linux-gcc','--enable-static','--disable-shared','--enable-pic','--disable-examples','--disable-tools','--disable-docs','--disable-unit-tests','--disable-webm-io','--disable-libyuv','--disable-neon','--disable-neon-dotprod','--disable-neon-i8mm','--disable-sve','--disable-sve2','--disable-runtime-cpu-detect'],directory)
        run('vpx-make',['make',f'-j{jobs}'],directory);run('vpx-install',['make','install'],directory)
