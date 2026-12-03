"""Carga la hoja de estilos con rutas absolutas a los íconos, y las fuentes propias."""
from pathlib import Path

from PySide6.QtGui import QFontDatabase

_HERE = Path(__file__).parent


def load_stylesheet() -> str:
    qss = (_HERE / "style.qss").read_text(encoding="utf-8")
    return qss.replace("{ICONS}", (_HERE / "icons").as_posix())


def load_fonts() -> None:
    """Registra las fuentes de ``boxscore/fonts`` (requiere QApplication).

    Noto Sans Lisu trae la ꓘ (K inversa, U+A4D8): en Windows la dibuja Segoe UI,
    pero en Linux casi ninguna fuente instalada la tiene y salía un cuadro vacío.
    Al registrarla, Qt la usa como respaldo para ese carácter (pantalla y PDF)."""
    for path in sorted((_HERE / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))
