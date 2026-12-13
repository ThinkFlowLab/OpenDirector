"""Private ASSET master-key access through the public SDK 11+ native ABI.

No Web bridge, helper process, key in environment, or plaintext fallback.
The definitions mirror asset/asset_type.h from the pinned Harmony SDK.
"""
import ctypes as c
from threading import RLock

from opendirector_contracts import ContractError


class Blob(c.Structure):
    _fields_ = [('size', c.c_uint32), ('data', c.POINTER(c.c_uint8))]


class Value(c.Union):
    _fields_ = [('boolean', c.c_bool), ('u32', c.c_uint32), ('blob', Blob)]


class Attr(c.Structure):
    _fields_ = [('tag', c.c_uint32), ('value', Value)]


class Result(c.Structure):
    _fields_ = [('count', c.c_uint32), ('attrs', c.POINTER(Attr))]


class ResultSet(c.Structure):
    _fields_ = [('count', c.c_uint32), ('results', c.POINTER(Result))]


SECRET = 0x30000001
ALIAS = 0x30000002
ACCESSIBILITY = 0x20000003
SYNC_TYPE = 0x20000010
RETURN_TYPE = 0x20000040
CONFLICT = 0x20000044
NOT_FOUND = 24000002
DUPLICATED = 24000003


def unavailable(path=''):
    return ContractError('MODEL_CREDENTIAL_STORE_UNAVAILABLE',
                         '系统安全凭据暂不可用，请解锁设备后重试。原模型配置已保留。',path)


class NativeAssetVault:
    """One application-private 256-bit key, never overwritten or synced."""
    def __init__(self):
        self._library = None
        self._lock = RLock()

    def _load(self):
        with self._lock:
            if self._library is None:
                try:
                    lib = c.CDLL('libasset_ndk.z.so')
                    lib.OH_Asset_Query.argtypes = [c.POINTER(Attr), c.c_uint32, c.POINTER(ResultSet)]
                    lib.OH_Asset_Query.restype = c.c_int32
                    lib.OH_Asset_Add.argtypes = [c.POINTER(Attr), c.c_uint32]
                    lib.OH_Asset_Add.restype = c.c_int32
                    lib.OH_Asset_ParseAttr.argtypes = [c.POINTER(Result), c.c_uint32]
                    lib.OH_Asset_ParseAttr.restype = c.POINTER(Attr)
                    lib.OH_Asset_FreeResultSet.argtypes = [c.POINTER(ResultSet)]
                    lib.OH_Asset_FreeResultSet.restype = None
                except (OSError, AttributeError):
                    raise unavailable('/credentials/native-library') from None
                self._library = lib
            return self._library

    @staticmethod
    def _bytes(tag, value):
        # The ctypes pointer keeps this allocation alive until the call returns.
        data = (c.c_uint8 * len(value)).from_buffer_copy(value)
        return Attr(tag, Value(blob=Blob(len(value), data)))

    def read(self, alias):
        lib = self._load()
        query = (Attr * 2)(self._bytes(ALIAS, alias.encode('ascii')), Attr(RETURN_TYPE, Value(u32=0)))
        result = ResultSet()
        try:
            status = lib.OH_Asset_Query(query, len(query), c.byref(result))
            if status == NOT_FOUND:
                return None
            if status != 0:
                raise unavailable('/credentials/query/'+str(status))
            if result.count != 1 or not result.results:
                raise unavailable('/credentials/result-count')
            value = lib.OH_Asset_ParseAttr(result.results, SECRET)
            if not value or value.contents.value.blob.size != 32 or not value.contents.value.blob.data:
                raise unavailable('/credentials/secret')
            return c.string_at(value.contents.value.blob.data, 32)
        finally:
            if result.results:
                lib.OH_Asset_FreeResultSet(c.byref(result))

    def create(self, alias, key):
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError('Expected a 256-bit master key')
        lib = self._load()
        attrs = (Attr * 5)(self._bytes(ALIAS, alias.encode('ascii')), self._bytes(SECRET, key),
                           Attr(ACCESSIBILITY, Value(u32=1)),  # DEVICE_FIRST_UNLOCKED
                           Attr(SYNC_TYPE, Value(u32=0)),      # NEVER; no cross-device key transport
                           Attr(CONFLICT, Value(u32=1)))       # THROW_ERROR; never rotate on collision
        status = lib.OH_Asset_Add(attrs, len(attrs))
        if status not in (0, DUPLICATED):
            raise unavailable('/credentials/add/'+str(status))
        # Read back even after Add succeeded: SQLite never commits an envelope
        # unless the same application can retrieve its real stored master key.
        result = self.read(alias)
        if result is None:
            raise unavailable()
        return result
