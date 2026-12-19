"""設定はWindowsのユーザーごとに暗号化して保存する。"""

import ctypes as ct
import json
import os
from pathlib import Path


FOLDER = Path(os.environ["LOCALAPPDATA"]) / "LoLResult"
CONFIG = FOLDER / "riot-settings.dat"


class Blob(ct.Structure):
    _fields_ = [("length", ct.c_uint32), ("buffer", ct.c_void_p)]


def protect(data, *, decrypt=False):
    crypt = ct.WinDLL("crypt32", use_last_error=True)
    convert = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    buf = ct.create_string_buffer(data)
    src = Blob(len(data), ct.addressof(buf))
    dst = Blob()
    if not convert(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(dst.buffer, dst.length)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.buffer))


def save(values):
    FOLDER.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(protect(json.dumps(values, ensure_ascii=False).encode("utf-8")))
    tmp.replace(CONFIG)


def load():
    for config in (CONFIG, FOLDER / "settings.dat"):
        if config.is_file():
            return json.loads(protect(config.read_bytes(), decrypt=True))
    return {}


def default_install():
    choices = [Path(d + r":\Riot Games\League of Legends") for d in "CDEF"]
    return str(next((d for d in choices if (d / "LeagueClient.exe").is_file()), choices[0]))
