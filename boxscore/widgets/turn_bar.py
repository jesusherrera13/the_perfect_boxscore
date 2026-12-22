"""Quién lanza y los tres próximos bateadores: en turno, en espera y en dugout.

Va arriba del marcador para OBS y en los datos del juego de la ventana principal.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from boxscore import i18n
from boxscore.scorecard import Matchup

CAPTIONS = ("Pitcher", "En turno", "En espera", "En dugout")
NAME_WIDTH = 160  # px fijos: la ventana de OBS no cambia de ancho con cada bateador
NO_NAME = "—"


class _Name(QLabel):
    """Nombre de ancho fijo: si no cabe se corta con … (completo en el tooltip)."""

    def __init__(self, name: str):
        super().__init__(objectName=name)
        self.setFixedWidth(NAME_WIDTH)
        self.full = ""

    def set_name(self, text: str) -> None:
        self.full = text
        self.setToolTip(text)
        self._elide()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._elide()  # ya con la letra del estilo

    def _elide(self) -> None:
        self.ensurePolished()
        self.setText(self.fontMetrics().elidedText(
            self.full, Qt.TextElideMode.ElideRight, self.contentsRect().width()))


class TurnBar(QWidget):
    """Dos filas: Pitcher | En turno y, abajo, En espera | En dugout."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)
        self.names: list[_Name] = []
        for i, caption in enumerate(CAPTIONS):
            name = _Name("turnAtBat" if i == 1 else "turnName")
            grid.addWidget(i18n.bind(QLabel(objectName="turnCaption"), caption), i // 2, i % 2 * 2)
            grid.addWidget(name, i // 2, i % 2 * 2 + 1)
            self.names.append(name)
        self.hide()

    def show_matchup(self, matchup: Matchup | None) -> None:
        """None = juego terminado: no se muestra."""
        if matchup is not None:
            pitcher = matchup.pitcher.name.strip() if matchup.pitcher is not None else ""
            batters = [b.name.strip() or f"{i18n.tr('Bateador')} {slot + 1}"
                       for slot, b in matchup.batters]
            for label, text in zip(self.names, [pitcher or NO_NAME, *batters]):
                label.set_name(text)
        self.setVisible(matchup is not None)
