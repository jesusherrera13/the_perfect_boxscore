import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox

from boxscore.widgets.name_search import NameCompleter, fold, name_model, search_in_combo

LABELS = [
    "Ángel Gael Osuna Mellado",
    "Antonio Alejandro Hernández Segura",
    "Jesús Adrián Guerra Barret",
    "#7 Hugo Mendoza (2B)",
]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def matches(completer, text):
    completer.setCompletionPrefix(text)
    model = completer.completionModel()
    return [model.index(r, 0).data() for r in range(model.rowCount())]


def test_fold_drops_accents_and_case():
    assert fold("Jesús ÁNGEL Peña") == "jesus angel pena"


def test_finds_any_part_of_the_name_without_accents(app):
    model = name_model(LABELS)
    completer = NameCompleter(model)
    assert matches(completer, "alejandro") == ["Antonio Alejandro Hernández Segura"]
    assert matches(completer, "jesus") == ["Jesús Adrián Guerra Barret"]
    assert matches(completer, "ADRIAN") == ["Jesús Adrián Guerra Barret"]
    assert matches(completer, "angel") == ["Ángel Gael Osuna Mellado"]
    assert matches(completer, "hernández") == ["Antonio Alejandro Hernández Segura"]
    assert matches(completer, "mendoza") == ["#7 Hugo Mendoza (2B)"]
    # Muestra y escribe la etiqueta original, con acentos.
    index = completer.completionModel().index(0, 0)
    assert completer.pathFromIndex(index) == "#7 Hugo Mendoza (2B)"


def test_typing_in_the_combo_picks_the_player(app):
    combo = QComboBox()
    combo.setEditable(True)
    combo.addItems(LABELS)
    combo.setCurrentIndex(-1)
    search_in_combo(combo)
    combo.show()
    combo.lineEdit().setFocus()
    QTest.keyClicks(combo.lineEdit(), "jesus")
    popup = combo.completer().popup()
    assert popup.isVisible() and popup.model().rowCount() == 1
    QTest.keyClick(popup, Qt.Key.Key_Down)
    QTest.keyClick(popup, Qt.Key.Key_Return)
    assert combo.currentText() == "Jesús Adrián Guerra Barret"
    assert combo.currentIndex() == 2
