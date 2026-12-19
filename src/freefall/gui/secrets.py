"""Claves de API guardadas en disco, cifradas para el usuario de Windows.

En Windows se usa DPAPI (CryptProtectData): solo la misma cuenta de Windows
en el mismo equipo puede descifrar el archivo. En otros sistemas (desarrollo
y pruebas) se guarda sin cifrar con permisos 0600, y la ventana lo indica.
Las claves nunca se escriben en el registro de la ejecución ni en la línea de
comandos: se pasan al proceso trabajador como variables de entorno.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

ENCRYPTED = sys.platform == "win32"


if sys.platform == "win32":  # pragma: no cover - solo Windows
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _ENTROPY = b"freefall-gui-keys-v1"

    def _blob(data: bytes) -> _Blob:
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))

    def _protect(data: bytes) -> bytes:
        out = _Blob()
        ent = _blob(_ENTROPY)
        if not _crypt32.CryptProtectData(
            ctypes.byref(_blob(data)), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)
        ):
            raise OSError("CryptProtectData falló")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def _unprotect(data: bytes) -> bytes:
        out = _Blob()
        ent = _blob(_ENTROPY)
        if not _crypt32.CryptUnprotectData(
            ctypes.byref(_blob(data)), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)
        ):
            raise OSError("CryptUnprotectData falló")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

else:

    def _protect(data: bytes) -> bytes:
        return data

    def _unprotect(data: bytes) -> bytes:
        return data


class KeyStore:
    """vendor -> clave. Archivo: <carpeta>/keys.dat."""

    def __init__(self, folder: Path):
        self.path = folder / "keys.dat"

    def load(self) -> dict[str, str]:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            data = json.loads(_unprotect(base64.b64decode(raw)).decode("utf-8"))
        except Exception:
            return {}  # otro usuario, archivo dañado: se vuelve a pedir la clave
        return {str(k): str(v) for k, v in data.items() if isinstance(v, str) and v}

    def save(self, keys: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        clean = {k: v.strip() for k, v in keys.items() if v and v.strip()}
        blob = base64.b64encode(_protect(json.dumps(clean).encode("utf-8")))
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
        os.replace(tmp, self.path)

    def set(self, vendor: str, key: str) -> None:
        keys = self.load()
        if key.strip():
            keys[vendor] = key.strip()
        else:
            keys.pop(vendor, None)
        self.save(keys)
