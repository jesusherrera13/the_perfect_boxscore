"""Formato de los nombres de equipos y jugadores: capitalizados al salir del
campo ("PEPSI DURANGO" -> "Pepsi Durango", "josé peña" -> "José Peña"),
respetando acentos y la ñ (``str.upper()`` / ``str.lower()`` de Python ya
convierten bien los caracteres Unicode).
"""
from __future__ import annotations

import re

_WORD = re.compile(r"[^\W\d_]+")  # letras (con acentos); "O'Neil" y "Peña-Ruiz" por partes


def cap_name(text: str) -> str:
    """Primera letra de cada palabra en mayúscula y el resto en minúscula."""
    return _WORD.sub(lambda m: m[0][0].upper() + m[0][1:].lower(), text)
