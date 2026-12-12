"""Saved logins: Moodle tokens in the OS keychain, and the optional
remembered password encrypted with Windows DPAPI."""

import json
import os
from pathlib import Path

from .config import app_home, site_url
from .constants import KEYRING_SERVICE


try:
    import keyring
except ImportError:  # pragma: no cover
    keyring = None


def keyring_ok() -> bool:
    if keyring is None:
        return False
    try:
        from keyring.backends import fail
        if isinstance(keyring.get_keyring(), fail.Keyring) and os.name == "nt":
            # Inside a PyInstaller .exe the backend auto-discovery can miss;
            # use Windows Credential Manager directly.
            from keyring.backends import Windows as _win
            keyring.set_keyring(_win.WinVaultKeyring())
        return not isinstance(keyring.get_keyring(), fail.Keyring)
    except Exception:
        return True


def load_login(site: str):
    """Return {'token':..., 'username':..., 'fullname':...} or None."""
    if not keyring_ok():
        return None
    try:
        raw = keyring.get_password(KEYRING_SERVICE, site_url(site))
        return json.loads(raw) if raw else None
    except Exception:
        return None


def save_login(site: str, data: dict) -> None:
    if not keyring_ok():
        raise RuntimeError(
            "No secure keychain found on this computer, so the login can't be saved.\n"
            "On Windows, Credential Manager should work out of the box; "
            "try: pip install --upgrade keyring")
    keyring.set_password(KEYRING_SERVICE, site_url(site), json.dumps(data))


def delete_login(site: str) -> None:
    if keyring_ok():
        try:
            keyring.delete_password(KEYRING_SERVICE, site_url(site))
        except Exception:
            pass


# ---- Optional "Remember password" (Windows DPAPI, this PC + this Windows user only)
#
# The password is encrypted with Windows' Data Protection API (the same thing
# Edge/Chrome use for saved passwords). The key is tied to your Windows login
# on this PC, so the file is useless on another computer or another account.
# It's stored in %LOCALAPPDATA% (never synced/roamed) and only used to log in
# again automatically when the LMS token expires.

_DPAPI_ENTROPY = b"uitlms-downloader/v1/local-only"


def password_store_supported() -> bool:
    return os.name == "nt"


def _secret_dir() -> Path:
    base = os.environ.get("UITLMS_SECRET_DIR") or (
        Path(os.environ["LOCALAPPDATA"]) / "uitlms" if os.environ.get("LOCALAPPDATA")
        else app_home())
    return Path(base)


def _secret_file(site: str) -> Path:
    return _secret_dir() / f"password-{site}.dpapi"


def _dpapi(data: bytes, encrypt: bool) -> bytes:  # pragma: no cover (Windows only)
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(BLOB), ctypes.c_void_p, ctypes.POINTER(BLOB), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(BLOB)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    inp, _keep1 = blob(data)
    ent, _keep2 = blob(_DPAPI_ENTROPY)
    out = BLOB()
    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None,
              CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def save_password(site: str, username: str, password: str) -> None:
    if not password_store_supported():
        raise RuntimeError("Remembering the password is only available on Windows.")
    d = _secret_dir()
    d.mkdir(parents=True, exist_ok=True)
    blob = _dpapi(json.dumps({"u": username, "p": password}).encode("utf-8"), True)
    tmp = _secret_file(site).with_suffix(".tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, _secret_file(site))


def load_password(site: str):
    """Return (username, password) or None."""
    f = _secret_file(site)
    if not password_store_supported() or not f.exists():
        return None
    try:
        j = json.loads(_dpapi(f.read_bytes(), False).decode("utf-8"))
        return j["u"], j["p"]
    except Exception:
        return None


def delete_password(site: str) -> None:
    try:
        _secret_file(site).unlink()
    except FileNotFoundError:
        pass
