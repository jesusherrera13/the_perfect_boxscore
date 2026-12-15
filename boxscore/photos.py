"""Fotos de los jugadores: recorte y tamaño con que se mandan al sitio."""
from __future__ import annotations

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

PHOTO_UPLOAD_SIZE = (540, 660)  # foto de perfil (ancho, alto)


def photo_bytes(path: str, size: tuple[int, int]) -> bytes | None:
    """Foto recortada al centro al tamaño ``size`` (vertical), en JPEG."""
    image = QImage(path)
    if image.isNull():
        return None
    width, height = size
    scaled = image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                          Qt.TransformationMode.SmoothTransformation)
    x, y = (scaled.width() - width) // 2, (scaled.height() - height) // 2
    cropped = scaled.copy(x, y, width, height)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    cropped.save(buffer, "JPEG", 90)
    return bytes(buffer.data())
