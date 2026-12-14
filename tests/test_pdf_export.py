import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from boxscore.main_window import MainWindow
from boxscore.models import Batter, TeamGame
from boxscore.pdf_export import default_file_name, export_pdf


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def sample_game():
    away, home = TeamGame(name="SUTERM"), TeamGame(name="UAS")
    away.lineup[0][0].name = "Jesús Herrera"
    p = away.lineup[0][0].play(1)
    p.set_result("1B")
    p.stolen_bases = {2, 3}
    p.reached = 3
    away.lineup[1][0].play(1).set_result("K")
    away.lineup[2][0].play(1).set_result("HR")
    away.lineup[4].append(Batter(name="Sustituto", entered_inning=2))
    home.lineup[0][0].play(1).set_result("GO")
    return away, home


def page_count(path):
    from PySide6.QtPdf import QPdfDocument

    doc = QPdfDocument()
    doc.load(str(path))
    return doc.pageCount()


def test_export_pdf_one_page_per_team(app, tmp_path):
    away, home = sample_game()
    path = export_pdf(tmp_path / "juego.pdf", away, home)
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 2000
    assert page_count(path) == 2


def test_default_file_name():
    away, home = TeamGame(name="Los Tigres"), TeamGame(name="UAS")
    name = default_file_name(away, home)
    assert name.startswith("scorecard_Los_Tigres_vs_UAS_") and name.endswith(".pdf")


def test_export_saves_and_opens(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    target = tmp_path / "salida"           # sin extensión: se agrega .pdf
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), "PDF (*.pdf)"))
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    w = MainWindow()
    w.export_pdf(True)
    pdf = tmp_path / "salida.pdf"
    assert pdf.exists() and page_count(pdf) == 2
    assert opened and opened[0].endswith("salida.pdf")

    # Cancelar el diálogo no genera nada
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    opened.clear()
    w.export_pdf(True)
    assert opened == []


def test_export_buttons_open_preview_and_save(app, tmp_path, monkeypatch):
    """Fila "Exportar": Scoreboard / Scorecard abren la vista previa del PDF;
    "Guardar PDF..." copia ese mismo archivo (sin abrirlo)."""
    from PySide6.QtGui import QDesktopServices

    target = tmp_path / "board.pdf"
    seen = {}

    def fake_dialog(_parent, _title, default, _filter):
        seen["default"] = default
        return str(target), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", fake_dialog)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url))
    w = MainWindow()
    h = w.header
    # Solo icono; el nombre va en el tooltip.
    assert h.pdf_scoreboard_button.text() == "" and not h.pdf_scoreboard_button.icon().isNull()
    assert h.pdf_scoreboard_button.toolTip().startswith("Scoreboard")
    assert h.pdf_scorecard_button.toolTip().startswith("Scorecard")
    h.pdf_scoreboard_button.click()
    preview = w.pdf_preview
    assert preview is not None and preview.isVisible()
    assert preview.document.pageCount() == 2 and "scoreboard_" in preview.pdf_path.name
    preview.save_button.click()
    assert "scoreboard_" in seen["default"]
    assert target.read_bytes() == preview.pdf_path.read_bytes() and opened == []
    h.pdf_scorecard_button.click()                  # reemplaza la vista previa
    assert w.pdf_preview is not preview and "scorecard_" in w.pdf_preview.pdf_path.name
    w.close()


def test_scoreboard_rows_are_compact(app, tmp_path, monkeypatch):
    """En el Scoreboard las filas de los jugadores son más bajas que en el Scorecard."""
    from boxscore import pdf_export

    heights = {}
    original = pdf_export._cell_rect

    def spy(painter, rect, fill=None):
        heights.setdefault(current, set()).add(round(rect.height(), 1))
        return original(painter, rect, fill)

    monkeypatch.setattr(pdf_export, "_cell_rect", spy)
    away, home = sample_game()
    for current in (True, False):
        pdf_export.export_pdf(tmp_path / f"{current}.pdf", away, home, innings=current)
    # El 18 es el encabezado; las filas de jugadores son las más altas de la tabla.
    assert max(heights[False] - {18.0, 17.0}) == pdf_export.ROW_H_SCOREBOARD
    assert pdf_export.ROW_H_SCORECARD in heights[True]
    assert pdf_export.ROW_H_SCORECARD not in heights[False]


def test_header_has_site_and_footer_print_time(app, tmp_path, monkeypatch):
    from datetime import datetime

    from boxscore import pdf_export

    drawn = []
    original = pdf_export._text

    def spy(painter, rect, text, *args, **kwargs):
        drawn.append(text)
        return original(painter, rect, text, *args, **kwargs)

    monkeypatch.setattr(pdf_export, "_text", spy)
    away, home = sample_game()
    export_pdf(tmp_path / "juego.pdf", away, home)
    today = f"{datetime.now():%d/%m/%Y}"
    # Encabezado (una vez por página): sitio, dirección y app.
    for text in ("El Juego Perfecto MX", "https://www.eljuegoperfecto.com", "The Perfect Boxscore"):
        assert drawn.count(text) == 2
    # Pie: solo la fecha y hora de impresión (la misma en las dos páginas).
    stamps = [t for t in drawn if t.startswith(f"Impreso el {today} a las ")]
    assert len(stamps) == 2 and stamps[0] == stamps[1]
    assert len(stamps[0]) == len(f"Impreso el {today} a las 00:00")


def test_line_score_dash_for_unplayed_innings(app, tmp_path, monkeypatch):
    from boxscore import pdf_export

    drawn = []
    original = pdf_export._text
    monkeypatch.setattr(pdf_export, "_text",
                        lambda p, r, text, *a, **k: (drawn.append(text), original(p, r, text, *a, **k)))
    away, home = sample_game()
    pdf_export.export_pdf(tmp_path / "juego.pdf", away, home)
    # Primera página, marcador: tras "SUTERM" vienen las 9 entradas y R, H, E.
    i = drawn.index("SUTERM", 1)
    assert drawn[i + 1:i + 10] == ["1"] + ["-"] * 8      # solo se jugó la 1ra (anotó el HR)
    j = drawn.index("UAS", i)
    assert drawn[j + 1:j + 10] == ["0"] + ["-"] * 8


def test_scoreboard_pdf_has_no_inning_cells(app, tmp_path, monkeypatch):
    from boxscore import pdf_export

    calls = []
    monkeypatch.setattr(pdf_export, "_draw_play_cell", lambda *a, **k: calls.append(a))
    away, home = sample_game()
    path = pdf_export.export_pdf(tmp_path / "board.pdf", away, home, innings=False)
    assert page_count(path) == 2 and calls == []
    pdf_export.export_pdf(tmp_path / "card.pdf", away, home)
    assert calls  # el Scorecard sí dibuja las casillas por entrada


def test_glossary_abbreviations_follow_language_descriptions_in_spanish(app, tmp_path,
                                                                       monkeypatch):
    """Glosario: la abreviatura en el idioma elegido; la descripción, en español."""
    from PySide6.QtGui import QPainter
    from PySide6.QtPdf import QPdfDocument

    from boxscore import i18n, pdf_export

    drawn = []
    original_text, original_draw = pdf_export._text, QPainter.drawText
    monkeypatch.setattr(pdf_export, "_text",
                        lambda p, r, text, *a, **k: (drawn.append(text), original_text(p, r, text, *a, **k)))
    monkeypatch.setattr(QPainter, "drawText",
                        lambda self, *a: (drawn.append(a[-1]) if isinstance(a[-1], str) else None,
                                          original_draw(self, *a))[1])

    def page(lang):
        drawn.clear()
        i18n.set_language(lang)
        path = pdf_export.export_glossary(tmp_path / pdf_export.glossary_file_name())
        doc = QPdfDocument()
        doc.load(str(path))
        assert doc.pageCount() == 1
        return path.name, set(drawn)

    try:
        name, es = page(i18n.ES)
        assert name == "glosario_jugadas_es.pdf"
        assert {"RO", "BBI", "BR", "QB", "CP", "BO②", "Rodado (rola) para out"} <= es
        assert any("BR2·3" in t for t in es) and "Abreviaturas en español" in es
        name, en = page(i18n.EN)
        assert name == "glosario_jugadas_en.pdf"
        assert {"GO", "IBB", "SB", "LOB", "RBI", "TU", "PR", "FC②"} <= en
        assert "Rodado (rola) para out" in en and "Ground out" not in en  # en español
        assert any("SB2·3" in t for t in en) and "Abreviaturas en inglés" in en
        assert any(t.startswith("Impreso el") for t in en)
    finally:
        i18n.set_language(i18n.ES)


def test_glossary_button_opens_preview_and_saves(app, tmp_path, monkeypatch):
    target = tmp_path / "glosario.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *_: (str(target), ""))
    w = MainWindow()
    h = w.header
    assert h.glossary_button.text() == "" and h.glossary_button.toolTip().startswith("Glosario")
    # En el grupo de los PDF, después de Scorecard.
    bar = h._buttons
    assert bar.indexOf(h.glossary_button) == bar.indexOf(h.pdf_scorecard_button) + 1
    h.glossary_button.click()
    preview = w.pdf_preview
    assert preview is not None and preview.document.pageCount() == 1
    assert preview.pdf_path.name.startswith("glosario_jugadas_")
    preview.save_button.click()
    assert target.read_bytes() == preview.pdf_path.read_bytes()
    w.close()
