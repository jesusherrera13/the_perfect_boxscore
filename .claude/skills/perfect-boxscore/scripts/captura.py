"""Capturas sin pantalla de The Perfect Boxscore, para revisar un cambio de interfaz.

Uso (desde la raíz del repo):
    .venv/Scripts/python .claude/skills/perfect-boxscore/scripts/captura.py SALIDA [--glosario]

Guarda en SALIDA:
- full.png     ventana principal en la vista completa (turno 1 de la visita seleccionado)
- compact.png  la misma en la vista compacta
- glosario_es.png / glosario_en.png  con --glosario, el PDF del glosario en cada idioma

Usa un partido vacío y datos en una carpeta temporal: no toca el partido del usuario.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # .claude/skills/perfect-boxscore/scripts -> repo
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = tempfile.mkdtemp()  # ni partido ni rosters del usuario

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def settle(app: QApplication) -> None:
    for _ in range(10):
        app.processEvents()


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    from boxscore.main_window import MainWindow
    from boxscore.storage import GameStorage
    from boxscore.style import load_fonts, load_stylesheet

    load_fonts()
    app.setStyle("Fusion")
    app.setStyleSheet(load_stylesheet())

    w = MainWindow(GameStorage(Path(tempfile.mkdtemp()) / "partido.json"))
    w.resize(1700, 900)
    w.show()
    w.away_table.set_current(w.away.lineup[0][0], 1)
    settle(app)
    w.grab().save(str(out / "full.png"))
    w.away_panel.slim_button.click()  # vista compacta
    settle(app)
    w.grab().save(str(out / "compact.png"))
    w.close()
    print(out / "full.png")
    print(out / "compact.png")

    if "--glosario" in sys.argv:
        from PySide6.QtPdf import QPdfDocument

        from boxscore import i18n
        from boxscore.pdf_export import export_glossary

        for lang in (i18n.ES, i18n.EN):
            i18n.set_language(lang)
            pdf = export_glossary(out / f"glosario_{lang}.pdf")
            doc = QPdfDocument()
            doc.load(str(pdf))
            png = out / f"glosario_{lang}.png"
            doc.render(0, QSize(1020, 1320)).save(str(png))
            print(png)
        i18n.set_language(i18n.ES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
