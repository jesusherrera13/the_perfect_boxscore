"""La ꓘ (K inversa, U+A4D8) se debe dibujar con una fuente que la tenga.

En Linux casi ninguna fuente del sistema la trae; la app registra Noto Sans Lisu
(boxscore/fonts) para que Qt la use de respaldo en vez de pintar un cuadro vacío."""
from PySide6.QtGui import QFont, QTextLayout
from PySide6.QtWidgets import QApplication

from boxscore.style import load_fonts

K_INVERSA = "ꓘ"


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_k_inversa_se_dibuja_con_una_fuente_que_la_tiene():
    _app()
    load_fonts()
    layout = QTextLayout(K_INVERSA + "+", QFont("Segoe UI"))
    layout.beginLayout()
    layout.createLine()
    layout.endLayout()
    runs = layout.glyphRuns()
    k_runs = [r for r in runs if r.rawFont().supportsCharacter(ord(K_INVERSA))]
    assert k_runs, [r.rawFont().familyName() for r in runs]
