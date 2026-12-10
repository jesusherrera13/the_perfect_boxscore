"""Búsqueda de jugadores por nombre: encuentra cualquier parte del nombre y no
distingue mayúsculas ni acentos («alejandro» encuentra a Antonio Alejandro
Hernández; «jesus», a Jesús)."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QAbstractItemModel, QModelIndex, QObject, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QComboBox, QCompleter

# Rol con el texto «plano» (sin acentos y en minúsculas) contra el que se busca.
SEARCH_ROLE = Qt.ItemDataRole.UserRole + 77


def fold(text: str) -> str:
    """Texto sin acentos ni diéresis y en minúsculas: «Jesús» → «jesus»."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


class NameCompleter(QCompleter):
    """Autocompletado que busca el texto en cualquier parte del nombre, sin
    acentos. Busca en ``SEARCH_ROLE`` pero muestra y escribe la etiqueta."""

    def __init__(self, model: QAbstractItemModel, parent: QObject | None = None):
        super().__init__(model, parent)
        self.setCompletionRole(SEARCH_ROLE)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterMode(Qt.MatchFlag.MatchContains)
        self.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.setMaxVisibleItems(12)

    def splitPath(self, path: str) -> list[str]:  # noqa: N802 (API de Qt)
        return [fold(path)]

    def pathFromIndex(self, index: QModelIndex) -> str:  # noqa: N802 (API de Qt)
        return index.data(Qt.ItemDataRole.DisplayRole) or ""


def name_model(labels: list[str], parent: QObject | None = None) -> QStandardItemModel:
    """Modelo para ``NameCompleter`` con las etiquetas dadas."""
    model = QStandardItemModel(parent)
    set_labels(model, labels)
    return model


def set_labels(model: QStandardItemModel, labels: list[str]) -> None:
    model.clear()
    for label in labels:
        item = QStandardItem(label)
        item.setData(fold(label), SEARCH_ROLE)
        model.appendRow(item)


def search_in_combo(combo: QComboBox) -> NameCompleter:
    """Cambia el autocompletado de un QComboBox editable (que por omisión sólo
    busca al inicio y con acentos) por ``NameCompleter``. Llamarlo después de
    llenar el combo."""
    for row in range(combo.count()):
        combo.setItemData(row, fold(combo.itemText(row)), SEARCH_ROLE)
    completer = NameCompleter(combo.model(), combo)
    combo.setCompleter(completer)
    return completer
