"""Keeps a secret of this user: in the Credential Manager on Windows, elsewhere in a file only they can read."""

import os
import sys

from app.core.config import settings


class _WindowsStore:
    _GENERIC, _LOCAL_MACHINE, _NOT_FOUND = 1, 2, 1168

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        self._ctypes, self._Credential = ctypes, Credential
        self._api = ctypes.WinDLL("advapi32", use_last_error=True)
        pointer = ctypes.POINTER(Credential)
        self._api.CredWriteW.argtypes = [pointer, wintypes.DWORD]
        self._api.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(pointer),
        ]
        self._api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._api.CredFree.argtypes = [ctypes.c_void_p]
        self._pointer = pointer

    def _check(self, done: int) -> bool:
        """False if there is no such credential."""
        if done:
            return True
        code = self._ctypes.get_last_error()
        if code == self._NOT_FOUND:
            return False
        raise self._ctypes.WinError(code)

    def read(self, name: str) -> str | None:
        found = self._pointer()
        if not self._check(self._api.CredReadW(name, self._GENERIC, 0, self._ctypes.byref(found))):
            return None
        try:
            size = found.contents.CredentialBlobSize
            return self._ctypes.string_at(found.contents.CredentialBlob, size).decode("utf-8")
        finally:
            self._api.CredFree(found)

    def write(self, name: str, secret: str) -> None:
        data = secret.encode("utf-8")
        credential = self._Credential(
            Type=self._GENERIC,
            TargetName=name,
            CredentialBlobSize=len(data),
            CredentialBlob=self._ctypes.create_string_buffer(data, len(data)),
            Persist=self._LOCAL_MACHINE,
            UserName="AI-NO",
        )
        self._check(self._api.CredWriteW(self._ctypes.byref(credential), 0))

    def delete(self, name: str) -> None:
        self._check(self._api.CredDeleteW(name, self._GENERIC, 0))


class _FileStore:
    @staticmethod
    def _path(name: str) -> str:
        safe = "".join(c if c.isalnum() else "-" for c in name)
        return os.path.join(settings.local_data_dir, f"{safe}.secret")

    def read(self, name: str) -> str | None:
        try:
            with open(self._path(name), encoding="utf-8") as file:
                return file.read()
        except FileNotFoundError:
            return None

    def write(self, name: str, secret: str) -> None:
        path = self._path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        only_mine = os.open(f"{path}.tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(only_mine, "w", encoding="utf-8") as file:
            file.write(secret)
        os.replace(f"{path}.tmp", path)

    def delete(self, name: str) -> None:
        try:
            os.remove(self._path(name))
        except FileNotFoundError:
            pass


credentials = _WindowsStore() if sys.platform == "win32" else _FileStore()
