import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from boxscore import i18n
from boxscore.main_window import MainWindow
from boxscore.storage import GameStorage
from boxscore.widgets.lineup_table import FIRST_STAT_COL, STATS


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def spanish():
    i18n.set_language(i18n.ES)
    yield
    i18n.set_language(i18n.ES)


def test_play_text_uses_spanish_abbreviations():
    assert i18n.play_text("GO") == "RO"
    assert i18n.play_text("SF9") == "FS9"
    assert i18n.play_text("ROE-6") == "E-6"
    assert i18n.play_text("1B\nSB2·3 LOB") == "1B\nBR2·3 QB"
    assert i18n.play_text("4-6-3 DP") == "4-6-3 DP"   # secuencias y DP iguales
    assert i18n.play_text("F8") == "F8"
    i18n.set_language(i18n.EN)
    assert i18n.play_text("GO") == "GO"
    assert i18n.play_text("CE\nPC 7-2") == "PR\nTU 7-2"
    assert i18n.inning(1) == "1st" and i18n.inning(12) == "12th" and i18n.inning(23) == "23rd"


def stat_headers(table):
    return [table.horizontalHeaderItem(FIRST_STAT_COL + i).text() for i in range(len(STATS))]


def test_selector_changes_labels_and_is_saved(app, tmp_path):
    storage = GameStorage(tmp_path / "partido.json")
    window = MainWindow(storage)
    header = window.header
    assert header.language_combo.currentData() == "es"
    assert stat_headers(window.away_table)[:4] == ["VB", "C", "H", "CP"]
    assert window.scorecard.view_tabs.tabText(0) == "Bateadores"
    codes = {b.property("code"): b.text() for b in window.away_panel.editor.result_group.buttons()}
    assert codes["GO"] == "RO" and codes["HBP"] == "GP" and codes["K"] == "K"

    header.language_combo.setCurrentIndex(header.language_combo.findData("en"))
    assert i18n.language() == "en"
    assert stat_headers(window.away_table)[:4] == ["AB", "R", "H", "RBI"]
    assert window.scorecard.view_tabs.tabText(0) == "Batters"
    assert window.away_panel.editor.balls_count.caption.text() == "Balls"
    codes = {b.property("code"): b.text() for b in window.away_panel.editor.result_group.buttons()}
    assert codes["GO"] == "GO" and codes["HBP"] == "HBP"
    # Los nombres por omisión también cambian.
    assert (window.away.name, window.home.name) == ("AWAY", "HOME")

    window.save()
    assert storage.load().language == "en"
    window.close()
    reopened = MainWindow(storage)
    assert reopened.header.language_combo.currentData() == "en"
    assert stat_headers(reopened.away_table)[-1] == "AVG"
    reopened.new_game()  # el juego nuevo sigue en inglés
    assert i18n.language() == "en" and reopened.away.name == "AWAY"
    reopened.close()


def test_play_codes_are_not_translated_in_the_model(app):
    window = MainWindow()
    play = window.away.lineup[0][0].play(1)
    play.set_result("GO")
    window.away_table.refresh()
    assert play.result == "GO"                       # se guarda el código
    assert play.label() == "GO"
    window.close()
