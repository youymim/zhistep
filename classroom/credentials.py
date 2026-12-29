"""Local DeepSeek credentials, separate from study records and their backups."""
import os
from functools import lru_cache
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .engine import Invalid, require


DATABASE = Path(os.getenv("ZHISTEP_DB", Path(__file__).parents[1] / "data" / "classroom.sqlite3"))


def valid_key(key):
    return (isinstance(key, str) and 8 <= len(key) <= 512 and key.isascii()
            and key.isprintable() and " " not in key)


def _dpapi(value, *, decrypt=False):
    """Windows Data Protection API, current user, no system prompts."""
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("ptr", c.c_void_p)]

    crypt = c.WinDLL("crypt32", use_last_error=True)
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    transform.argtypes = [c.POINTER(Blob), c.c_void_p, c.c_void_p, c.c_void_p,
                          c.c_void_p, w.DWORD, c.POINTER(Blob)]
    transform.restype = w.BOOL
    release = c.WinDLL("kernel32").LocalFree
    release.argtypes, release.restype = [c.c_void_p], c.c_void_p
    buffer = c.create_string_buffer(value)
    source = Blob(len(value), c.addressof(buffer))
    output = Blob()
    if not transform(c.byref(source), None, None, None, None, 1, c.byref(output)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(output.ptr, output.size)
    finally:
        c.memset(output.ptr, 0, output.size)
        release(output.ptr)


class KeyStore:
    can_remember = os.name == "nt"

    def __init__(self, directory):
        self.path = directory / "deepseek.key"
        self.lock = RLock()
        self.revision = 0
        self.mode = None  # May use an existing environment configuration.
        self.key = None
        if self.can_remember:
            try:
                with self.path.open("rb") as stream:
                    encrypted = stream.read(8193)
                if len(encrypted) > 8192:
                    raise ValueError()
                key = _dpapi(encrypted, decrypt=True).decode("ascii")
                if not valid_key(key):
                    raise ValueError()
                self.key, self.mode = key, "saved"
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                self.mode = "locked"

    def replace(self, revision, key=None, remember=False):
        with self.lock:
            require(revision == self.revision, "模型设置已更新，请重新打开核对。")
            require(not remember or self.can_remember, "此设备仅支持本次运行使用。")
            try:
                if remember:
                    encrypted = _dpapi(key.encode("ascii"))
                    self.path.parent.mkdir(exist_ok=True, parents=True)
                    temp = self.path.with_suffix(f".{uuid4()}.tmp")
                    try:
                        temp.write_bytes(encrypted)
                        temp.replace(self.path)
                    finally:
                        temp.unlink(missing_ok=True)
                elif self.can_remember:
                    self.path.unlink(missing_ok=True)
            except OSError:
                raise Invalid("无法更新本机密钥，请检查数据目录权限。原设置未改变。") from None
            self.key = key
            self.mode = "saved" if remember else "session" if key else "off"
            self.revision += 1


@lru_cache(maxsize=1)
def key_store(directory):
    """Use the active local database profile, including for isolated test sessions."""
    return KeyStore(directory)
