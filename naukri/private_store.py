"""Protect the app's own Naukri sign-in with the current Windows user's DPAPI."""
from __future__ import annotations
import base64
import ctypes
import json
import os

from .models import Blocked, LoginRequired
from .storage import LocalStore

_KEY = "session.json"
_ENVELOPE = "naukri_dpapi_v1"


def _windows(data: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise OSError("The sign-in belongs to a Windows account.")
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.c_void_p)]

    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    mem = ctypes.WinDLL("kernel32", use_last_error=True)
    free = mem.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    method = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    method.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    method.restype = wintypes.BOOL
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.addressof(buf))
    result = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN. Use the current user scope, never the machine flag.
    if not method(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        ctypes.memset(result.data, 0, result.length)
        free(result.data)


class PrivateStore(LocalStore):
    def session_version(self):
        # Renew-login can replace an inaccessible old session after a new sign-in.
        return super().get(_KEY)[1]

    def get(self, key):
        data, version = super().get(key)
        if key != _KEY or not data:
            return data, version
        try:
            doc = json.loads(data)
            if _ENVELOPE in doc:
                data = _windows(base64.b64decode(doc[_ENVELOPE], validate=True), protect=False)
            elif not isinstance(doc, dict) or "cookies" not in doc or "origins" not in doc:
                raise ValueError()
            return data, version
        except (ValueError, TypeError, OSError) as exc:
            raise LoginRequired("Cannot read the saved sign-in. Open Renew-login.cmd in your Windows account.") from exc

    def put(self, key, data, expected=None):
        if key == _KEY:
            sealed = _windows(data, protect=True)
            if _windows(sealed, protect=False) != data:
                raise Blocked("Windows could not verify the protected session.")
            data = json.dumps({_ENVELOPE: base64.b64encode(sealed).decode("ascii")}).encode()
        return super().put(key, data, expected=expected)

    def protect_session(self):
        current, version = self.get(_KEY)
        if not version:
            raise Blocked("Sign in once using Sign-in.cmd.")
        self.put(_KEY, current, expected=version)
        if self.get(_KEY)[0] != current:
            raise Blocked("Protected sign-in verification failed.")
