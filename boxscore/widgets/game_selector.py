"""Barra «Torneo / Partido» (arriba del marcador) y ventana con las
estadísticas del partido que vienen de eljuegoperfecto.com."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from boxscore.ejp_api import GameDetail, GameInfo, GameSide, Tournament

TOURNAMENT_PLACEHOLDER = "Selecciona un torneo"
GAME_PLACEHOLDER = "Selecciona un partido"


class GameSelector(QFrame):
    """Combos Torneo y Partido. Emite el id del elegido (None = ninguno)."""

    tournament_selected = Signal(object)
    game_selected = Signal(object)
    stats_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("gameSelector")
        self.tournament_combo = QComboBox(objectName="tournamentCombo")
        self.game_combo = QComboBox(objectName="gameCombo")
        for combo in (self.tournament_combo, self.game_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            combo.setMinimumContentsLength(24)
            combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.stats_button = QPushButton("Estadísticas", objectName="lineupAction")
        self.stats_button.setToolTip("Estadísticas del partido en eljuegoperfecto.com")
        self.stats_button.setEnabled(False)
        self.stats_button.clicked.connect(self.stats_requested)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Torneo", objectName="selectorLabel"))
        layout.addWidget(self.tournament_combo)
        layout.addSpacing(12)
        layout.addWidget(QLabel("Partido", objectName="selectorLabel"))
        layout.addWidget(self.game_combo)
        layout.addWidget(self.stats_button)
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
        self.stats_button.setEnabled(self.game_id() is not None)

    def tournament_id(self) -> int | None:
        return self.tournament_combo.currentData()

    def game_id(self) -> int | None:
        return self.game_combo.currentData()

    def select_game(self, game_id: int | None) -> None:
        self.game_combo.setCurrentIndex(max(self.game_combo.findData(game_id), 0))
        self.stats_button.setEnabled(self.game_id() is not None)


# ------------------------------------------------------------------ stats
STAT_COLUMNS = [("#", "number"), ("Jugador", "name"), ("Pos", "position"),
                ("PA", "pa"), ("AB", "ab"), ("R", "r"), ("H", "h"), ("2B", "doubles"),
                ("3B", "triples"), ("HR", "hr"), ("RBI", "rbi"), ("BB", "bb"), ("K", "k"),
                ("HBP", "hbp"), ("SF", "sf"), ("SH", "sh"), ("SB", "sb"), ("LOB", "lob"),
                ("AVG", "avg")]


def side_table(side: GameSide) -> QTableWidget:
    rows = side.batting
    table = QTableWidget(len(rows) + 1, len(STAT_COLUMNS))
    table.setHorizontalHeaderLabels([c for c, _ in STAT_COLUMNS])
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    totals: dict[str, int] = {}
    for r, line in enumerate(rows):
        for c, (_, key) in enumerate(STAT_COLUMNS):
            if key == "name":
                text = ("└ " if line.sub_order else "") + line.name
            elif key in ("number", "position"):
                text = getattr(line, key)
            elif key == "avg":
                ab, h = line.stats.get("ab", 0), line.stats.get("h", 0)
                text = f"{h / ab:.3f}".lstrip("0") if ab else ".000"
            else:
                value = line.stats.get(key, 0)
                totals[key] = totals.get(key, 0) + value
                text = str(value)
            item = QTableWidgetItem(text)
            if key != "name":
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(r, c, item)
    last = len(rows)
    for c, (_, key) in enumerate(STAT_COLUMNS):
        text = "Totales" if key == "name" else (str(totals.get(key, 0)) if key in totals else "")
        item = QTableWidgetItem(text)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        if key != "name":
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        table.setItem(last, c, item)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    return table


class GameStatsDialog(QDialog):
    """Estadísticas de bateo del partido en eljuegoperfecto.com, por equipo."""

    def __init__(self, detail: GameDetail, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"Estadísticas · {detail.info.label()}")
        tabs = QTabWidget()
        for side in (detail.away, detail.home):
            if side.batting:
                tabs.addTab(side_table(side), side.team.name)
            else:
                empty = QLabel("Sin estadísticas capturadas para este equipo.",
                               alignment=Qt.AlignmentFlag.AlignCenter)
                tabs.addTab(empty, side.team.name)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        self.resize(820, 420)
