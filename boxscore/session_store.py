"""Sesión recordada de eljuegoperfecto.com (casilla «Recordar» del login).

Se guarda el token de la sesión (nunca la contraseña) con el último torneo y
partido usados, para entrar solo la siguiente vez que se abre la app. En Windows
el archivo va cifrado con la cuenta del usuario (DPAPI): copiado a otra
computadora no sirve. En Linux y macOS sólo lo puede leer su dueño.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from boxscore.ejp_api import Session

FILE_NAME = "sesion.dat"


@dataclass
class SavedSession:
    session: Session
    usuario: str = ""   # lo que se escribió en el login
    base_url: str = ""  # sitio que dio el token (no se manda a otro)
    tournament_id: int | None = None
    game_id: int | None = None


def _dpapi(name: str, data: bytes) -> bytes:
    """``CryptProtectData`` / ``CryptUnprotectData`` de Windows."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    ui_forbidden = 0x1
    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    if not getattr(crypt32, name)(ctypes.byref(source), None, None, None, None,
                                  ui_forbidden, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.WinDLL("kernel32").LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def _protect(data: bytes) -> bytes:
    return _dpapi("CryptProtectData", data) if sys.platform == "win32" else data


def _unprotect(data: bytes) -> bytes:
    return _dpapi("CryptUnprotectData", data) if sys.platform == "win32" else data


class SessionStore:
    """Lee, escribe y borra la sesión recordada."""

    def __init__(self, path: Path | str):
        self.path = Path(path)

    def load(self) -> SavedSession | None:
        """Sesión recordada, o None si no hay o no se puede leer."""
        try:
            data = json.loads(_unprotect(self.path.read_bytes()).decode("utf-8"))
            saved = SavedSession(**{**data, "session": Session(**data["session"])})
        except (OSError, ValueError, TypeError, KeyError):
            return None
        return saved if saved.session.token else None

    def save(self, saved: SavedSession) -> None:
        """Escritura atómica: primero a un temporal y luego se reemplaza."""
        content = _protect(json.dumps(asdict(saved), ensure_ascii=False).encode("utf-8"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                               0o600), "wb") as file:
            file.write(content)
        tmp.replace(self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
