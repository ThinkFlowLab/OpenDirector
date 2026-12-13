"""Exercise ctypes ownership/ABI against compiled pinned-SDK struct definitions.

The compiled implementation is a test service, not the device ASSET service.
"""
import ctypes as c
from pathlib import Path
import shutil
import subprocess

import pytest
from opendirector_contracts import ContractError
from opendirector_local import harmony_asset as asset
from opendirector_local.harmony_credentials import ALIAS


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    root = tmp_path_factory.mktemp('asset-abi')
    header = Path('/mnt/d/program/Huawei/DevEco Studio/sdk/default/openharmony/native/sysroot/usr/include/asset/asset_type.h')
    assert header.exists(), 'Pinned Harmony SDK asset_type.h is required for ABI validation'
    source = root/'asset.c'
    source.write_text('#include "'+str(header)+'"\n'+r'''
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
static unsigned char key[32];
static int exists, status, raced, frees, adds;
void test_reset(void) { exists=status=raced=frees=adds=0; memset(key,0,32); }
void test_status(int value) { status=value; }
void test_race(void) { raced=1; }
int test_frees(void) { return frees; }
int test_adds(void) { return adds; }
size_t test_blob_size(void) { return sizeof(Asset_Blob); }
size_t test_attr_size(void) { return sizeof(Asset_Attr); }
size_t test_attr_value_offset(void) { return offsetof(Asset_Attr,value); }
size_t test_result_size(void) { return sizeof(Asset_Result); }
size_t test_results_size(void) { return sizeof(Asset_ResultSet); }
static const Asset_Attr *find(const Asset_Attr *a,uint32_t n,uint32_t tag) {
  for(uint32_t i=0;i<n;i++)if(a[i].tag==tag)return a+i;
  return NULL;
}
static int alias_ok(const Asset_Attr *a,uint32_t n) {
  const char *name="opendirector.model-settings.master-key.v1";
  const Asset_Attr *p=find(a,n,ASSET_TAG_ALIAS);
  return p && p->value.blob.size==strlen(name) && !memcmp(p->value.blob.data,name,strlen(name));
}
int32_t OH_Asset_Add(const Asset_Attr *a,uint32_t n) {
  adds++;
  if(status)return status;
  const Asset_Attr *s=find(a,n,ASSET_TAG_SECRET), *p=find(a,n,ASSET_TAG_ACCESSIBILITY);
  const Asset_Attr *conf=find(a,n,ASSET_TAG_CONFLICT_RESOLUTION), *sync=find(a,n,ASSET_TAG_SYNC_TYPE);
  if(!alias_ok(a,n) || !s || s->value.blob.size!=32 || !p || p->value.u32!=ASSET_ACCESSIBILITY_DEVICE_FIRST_UNLOCKED ||
      !conf || conf->value.u32!=ASSET_CONFLICT_THROW_ERROR || !sync || sync->value.u32!=ASSET_SYNC_TYPE_NEVER)return 401;
  if(raced) { memset(key,0xa7,32); exists=1; raced=0; return ASSET_DUPLICATED; }
  if(exists)return ASSET_DUPLICATED;
  memcpy(key,s->value.blob.data,32); exists=1; return ASSET_SUCCESS;
}
int32_t OH_Asset_Query(const Asset_Attr *a,uint32_t n,Asset_ResultSet *out) {
  if(status)return status;
  const Asset_Attr *ret=find(a,n,ASSET_TAG_RETURN_TYPE);
  if(!alias_ok(a,n)||!ret||ret->value.u32!=ASSET_RETURN_ALL)return 401;
  if(!exists)return ASSET_NOT_FOUND;
  out->count=1; out->results=calloc(1,sizeof(Asset_Result));
  out->results->count=1;out->results->attrs=calloc(1,sizeof(Asset_Attr));
  Asset_Attr *p=out->results->attrs;p->tag=ASSET_TAG_SECRET;
  p->value.blob.size=32;p->value.blob.data=malloc(32);memcpy(p->value.blob.data,key,32);
  return ASSET_SUCCESS;
}
Asset_Attr *OH_Asset_ParseAttr(const Asset_Result *r,Asset_Tag tag) {
  return (Asset_Attr*)find(r->attrs,r->count,tag);
}
void OH_Asset_FreeResultSet(Asset_ResultSet *out) {
  frees++;
  for(uint32_t i=0;i<out->count;i++) {
    Asset_Attr *p=out->results[i].attrs;
    memset(p->value.blob.data,0,p->value.blob.size);free(p->value.blob.data);free(p);
  }
  free(out->results);out->results=NULL;out->count=0;
}
''')
    output = root/'libasset_test.so'
    subprocess.run([shutil.which('cc'), '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(output)], check=True)
    lib = c.CDLL(str(output))
    for name in ['test_blob_size','test_attr_size','test_attr_value_offset','test_result_size','test_results_size']:
        getattr(lib,name).restype=c.c_size_t
    return lib


@pytest.fixture
def vault(native,monkeypatch):
    native.test_reset()
    def load(name):
        assert name=='libasset_ndk.z.so'
        return native
    monkeypatch.setattr(asset.c,'CDLL',load)
    return asset.NativeAssetVault()


def test_pinned_sdk_abi_layout(native):
    assert native.test_blob_size()==c.sizeof(asset.Blob)
    assert native.test_attr_size()==c.sizeof(asset.Attr)
    assert native.test_attr_value_offset()==asset.Attr.value.offset
    assert native.test_result_size()==c.sizeof(asset.Result)
    assert native.test_results_size()==c.sizeof(asset.ResultSet)


def test_native_roundtrip_is_exact_and_query_memory_is_freed(vault,native):
    key=bytes(range(32))
    assert vault.read(ALIAS) is None
    assert vault.create(ALIAS,key)==key
    assert vault.read(ALIAS)==key and native.test_frees()==2
    assert vault.create(ALIAS,b'x'*32)==key
    assert vault.read(ALIAS)==key and native.test_adds()==2


def test_duplicate_add_race_uses_actual_stored_key(vault,native):
    native.test_race()
    assert vault.create(ALIAS,b'n'*32)==b'\xa7'*32


@pytest.mark.parametrize('status',[201,401,24000001,24000004,24000005,24000007,24000013])
def test_native_denial_or_unavailability_is_not_missing_or_plaintext_fallback(vault,native,status):
    native.test_status(status)
    with pytest.raises(ContractError,match='MODEL_CREDENTIAL_STORE_UNAVAILABLE') as query_failure:
        vault.read(ALIAS)
    assert query_failure.value.path == '/credentials/query/'+str(status)
    with pytest.raises(ContractError,match='MODEL_CREDENTIAL_STORE_UNAVAILABLE') as add_failure:
        vault.create(ALIAS,b's'*32)
    assert add_failure.value.path == '/credentials/add/'+str(status)


def test_missing_system_library_does_not_choose_a_file_backend(monkeypatch):
    def absent(*args):raise OSError('sensitive simulated loader details')
    monkeypatch.setattr(asset.c,'CDLL',absent)
    with pytest.raises(ContractError,match='MODEL_CREDENTIAL_STORE_UNAVAILABLE') as failure:
        asset.NativeAssetVault().read(ALIAS)
    assert 'sensitive' not in str(failure.value)
    assert failure.value.path == '/credentials/native-library'
