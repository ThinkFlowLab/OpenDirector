cmake_minimum_required(VERSION 3.16)
project(PythonProbeZlib C)
set(CMAKE_C_STANDARD 11)
set(ZLIB_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../third_party/zlib")
add_library(z SHARED
  ${ZLIB_ROOT}/adler32.c ${ZLIB_ROOT}/compress.c ${ZLIB_ROOT}/crc32.c
  ${ZLIB_ROOT}/deflate.c ${ZLIB_ROOT}/gzclose.c ${ZLIB_ROOT}/gzlib.c
  ${ZLIB_ROOT}/gzread.c ${ZLIB_ROOT}/gzwrite.c ${ZLIB_ROOT}/infback.c
  ${ZLIB_ROOT}/inffast.c ${ZLIB_ROOT}/inflate.c ${ZLIB_ROOT}/inftrees.c
  ${ZLIB_ROOT}/trees.c ${ZLIB_ROOT}/uncompr.c ${ZLIB_ROOT}/zutil.c)
target_include_directories(z PRIVATE ${ZLIB_ROOT})
target_compile_definitions(z PRIVATE Z_HAVE_UNISTD_H)
# The required runtime SONAME is libz.so, so do not introduce VERSION/SOVERSION symlinks.
set_target_properties(z PROPERTIES OUTPUT_NAME z)
install(TARGETS z LIBRARY DESTINATION lib)
