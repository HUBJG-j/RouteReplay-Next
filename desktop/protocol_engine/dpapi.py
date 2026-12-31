"""Windows DPAPI wrapper used for locally stored protocol sessions."""
import ctypes
from ctypes import wintypes
import sys

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _crypt(data, entropy, protect):
    if sys.platform != "win32":
        raise RuntimeError("协议会话加密仅支持 Windows DPAPI")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, in_buf = _blob(data)
    entropy_blob, entropy_buf = _blob(entropy) if entropy else (None, None)
    out_blob = _Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if protect:
        ok = function(ctypes.byref(in_blob), None, ctypes.byref(entropy_blob) if entropy_blob else None,
                      None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob))
    else:
        ok = function(ctypes.byref(in_blob), None, ctypes.byref(entropy_blob) if entropy_blob else None,
                      None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob))
    if not ok:
        raise OSError("DPAPI 操作失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect(data, entropy=None):
    return _crypt(bytes(data), entropy, True)


def unprotect(data, entropy=None):
    return _crypt(bytes(data), entropy, False)
