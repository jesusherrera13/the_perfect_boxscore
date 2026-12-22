"""Barra «Torneo / Partido» (arriba del marcador) con el botón Terminar."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import GameInfo, Tournament

TOURNAMENT_PLACEHOLDER = "Selecciona un torneo"
GAME_PLACEHOLDER = "Selecciona un partido"


class GameSelector(QFrame):
    """Combos Torneo y Partido. Emite el id del elegido (None = ninguno)."""

    tournament_selected = Signal(object)
    game_selected = Signal(object)
    finish_requested = Signal()  # Terminar (o Reanudar, si ya se terminó)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("gameSelector")
        self.tournament_combo = QComboBox(objectName="tournamentCombo")
        self.game_combo = QComboBox(objectName="gameCombo")
        for combo in (self.tournament_combo, self.game_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            combo.setMinimumContentsLength(24)
            combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.finish_button = QPushButton(objectName="lineupAction")
        self.finish_button.clicked.connect(lambda *_: self.finish_requested.emit())
        self.set_finished(False, False)
        i18n.hub.changed.connect(lambda *_: self.set_finished(*self._finish_state))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Torneo", objectName="selectorLabel"))
        layout.addWidget(self.tournament_combo)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Partido", objectName="selectorLabel"))
        layout.addWidget(self.game_combo)
        layout.addWidget(self.finish_button)
        layout.addStretch(1)

        self.tournament_combo.activated.connect(
            lambda _: self.tournament_selected.emit(self.tournament_combo.currentData()))
        self.game_combo.activated.connect(
            lambda _: self.game_selected.emit(self.game_combo.currentData()))
        self.set_tournaments([])

    def set_tournaments(self, tournaments: list[Tournament], selected: int | None = None) -> None:
        self.tournament_combo.clear()
        self.tournament_combo.addItem(TOURNAMENT_PLACEHOLDER, None)
        for t in tournaments:
            self.tournament_combo.addItem(t.name, t.id)
        self.tournament_combo.setCurrentIndex(max(self.tournament_combo.findData(selected), 0))
        self.set_games([])

    def set_games(self, games: list[GameInfo], selected: int | None = None) -> None:
        self.game_combo.clear()
        self.game_combo.addItem(GAME_PLACEHOLDER if games or self.tournament_id() is None
                                else "Sin partidos en el torneo", None)
        for g in games:
            self.game_combo.addItem(g.label(), g.id)
        self.game_combo.setCurrentIndex(max(self.game_combo.findData(selected), 0))
        self.game_combo.setEnabled(bool(games))

    def tournament_id(self) -> int | None:
        return self.tournament_combo.currentData()

    def game_id(self) -> int | None:
        return self.game_combo.currentData()

    def select_game(self, game_id: int | None) -> None:
        self.game_combo.setCurrentIndex(max(self.game_combo.findData(game_id), 0))

    def set_finished(self, finished: bool, enabled: bool) -> None:
        """Terminar / Reanudar. ``enabled``: hay jugadas capturadas."""
        self._finish_state = (finished, enabled)
        self.finish_button.setText(i18n.tr("Reanudar" if finished else "Terminar"))
        self.finish_button.setToolTip(i18n.tr(
            "Vuelve a abrir el partido para seguir capturando" if finished
            else "Da por terminado el partido con las entradas jugadas (pactado a menos "
                 "entradas, por tiempo…)"))
        self.finish_button.setEnabled(enabled)
