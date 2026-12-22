"""Scorecard de lanzadores de un equipo: el abridor y sus relevistas.

Columnas: #, Lanzador, IN, H, 1B, 2B, 3B, HR, R, ER, K, BB, HBP, NP, BK.
IN, H, 1B, 2B, 3B, HR, R, K, BB y HBP salen de los turnos del equipo contrario
en el scorecard (``scorecard.pitching_lines``), repartidos según la entrada y
los outs en que entró cada relevista. ER (igual a R mientras no se corrija),
NP y BK se capturan a mano.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtGui import QFont, QIntValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import RosterPlayer
from boxscore.models import Pitcher, PitcherLine, TeamGame
from boxscore.scorecard import pitcher_er, pitching_lines, pitching_totals
from boxscore.widgets.icons import make_icon
from boxscore.widgets.name_search import search_in_combo
from boxscore.widgets.stat_spin import StatSpinBox

RELIEF_ARROW = "↳"
OUTS_OPTIONS = ["0 outs", "1 out", "2 outs"]
# (encabezado, atributo, tooltip); los capturados a mano van en INPUTS.
COLUMNS = [
    ("IP", "ip", "Entradas lanzadas (5.1 = 5 entradas y 1 out)"),
    ("H", "h", "Hits recibidos"),
    ("1B", "singles", "Sencillos recibidos"),
    ("2B", "doubles", "Dobles recibidos"),
    ("3B", "triples", "Triples recibidos"),
    ("HR", "hr", "Home runs recibidos"),
    ("R", "r", "Carreras recibidas"),
    ("ER", "er", "Carreras limpias: iguales a R; corrígelas si alguna fue por error"),
    ("K", "k", "Ponches"),
    ("BB", "bb", "Bases por bolas"),
    ("HBP", "hbp", "Bateadores golpeados"),
    ("NP", "pitches", "Número de lanzamientos"),
    ("BK", "balks", "Balks"),
]
INPUTS = {"er", "pitches", "balks"}
COL_ORDER, COL_NAME = 0, 1
FIRST_STAT_COL = 2
COL_REMOVE = FIRST_STAT_COL + len(COLUMNS)
NAME_COL_WIDTH = 330
STAT_COL_WIDTH = 42
INPUT_COL_WIDTH = 58
ROW_HEIGHT = 34
REMOVE_COLOR = "#ff8a80"


def placeholder(index: int) -> str:
    """Nombre provisional: 'Abridor' o 'Relevista N (provisional)'."""
    if index == 0:
        return i18n.tr("Abridor")
    return f"{i18n.tr('Relevista')} {index} ({i18n.tr('provisional')})"


class PitchingPanel(QWidget):
    """Lanzadores de ``team``; lo que recibieron sale de los turnos de ``opponent``."""

    data_changed = Signal()   # jugador, entrada, outs, ER, NP o BK
    pitchers_changed = Signal()  # se agregó o quitó un relevista

    def __init__(self, team: TeamGame, opponent: TeamGame, parent: QWidget | None = None):
        super().__init__(parent)
        self.team = team
        self.opponent = opponent
        self.roster: list[RosterPlayer] = []
        self.lines: list[PitcherLine] = []
        self.table = QTableWidget(objectName="pitchingTable")
        self.table.setColumnCount(COL_REMOVE + 1)
        self._set_headers()
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(10)
        self.table.setColumnWidth(COL_ORDER, 30)
        self.table.setColumnWidth(COL_NAME, NAME_COL_WIDTH)
        for col, (_, attr, _) in enumerate(COLUMNS, start=FIRST_STAT_COL):
            self.table.setColumnWidth(col, INPUT_COL_WIDTH if attr in INPUTS else STAT_COL_WIDTH)
        self.table.setColumnWidth(COL_REMOVE, 34)

        self.add_button = i18n.bind(QPushButton(objectName="addRelieverButton"), "Agregar relevista")
        self.add_button.setIcon(make_icon("swap", "#7ee2a8"))
        i18n.bind(self.add_button, "El relevista lanza desde la entrada y los outs que indiques",
                  "setToolTip")
        self.add_button.clicked.connect(self.add_reliever)
        self.note = QLabel(objectName="pitchingNote")
        self.note.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        buttons.addWidget(self.add_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addWidget(self.note)
        layout.addStretch(1)
        self.rebuild()
        self._opponent_name = ""
        i18n.hub.changed.connect(self._on_language_changed)

    def _set_headers(self) -> None:
        self.table.setHorizontalHeaderLabels(
            ["#", i18n.tr("Lanzador")] + [i18n.code(h) for h, _, _ in COLUMNS] + [""])
        for col, (_, _, tip) in enumerate(COLUMNS, start=FIRST_STAT_COL):
            self.table.horizontalHeaderItem(col).setToolTip(i18n.tr(tip))

    def _on_language_changed(self, *_) -> None:
        self._set_headers()
        self.rebuild()
        self.set_opponent_name(self._opponent_name)

    # ------------------------------------------------------------------ datos
    @property
    def pitchers(self) -> list[Pitcher]:
        return self.team.pitchers

    def set_roster(self, players: list[RosterPlayer]) -> None:
        if list(players) != self.roster:
            self.roster = list(players)
            self.rebuild()

    def set_opponent_name(self, name: str) -> None:
        self._opponent_name = name
        c = i18n.code
        computed = ", ".join(c(h) for h in ("H", "1B", "2B", "3B", "HR", "R", "K", "BB", "HBP"))
        if i18n.language() == i18n.EN:
            self.note.setText(
                f"{computed} and {c('IP')} come from the at bats of "
                f"{name or 'the other team'} in the scorecard. "
                f"{c('ER')} equals {c('R')} until you correct it.")
        else:
            self.note.setText(
                f"{computed} y {c('IP')} salen de los turnos de "
                f"{name or 'el equipo contrario'} en el scorecard. "
                f"{c('ER')} es igual a {c('R')} mientras no la corrijas.")

    def add_reliever(self) -> None:
        last = self.pitchers[-1] if self.pitchers else None
        inning = max(last.entered_inning or 1, 1) if last is not None else 1
        self.pitchers.append(Pitcher(entered_inning=inning, entered_outs=0))
        self.rebuild()
        self.pitchers_changed.emit()
        self.data_changed.emit()

    def remove_pitcher(self, pitcher: Pitcher) -> None:
        if pitcher in self.pitchers[1:]:  # el abridor no se quita
            self.pitchers.remove(pitcher)
            self.rebuild()
            self.pitchers_changed.emit()
            self.data_changed.emit()

    def available_roster(self, pitcher: Pitcher) -> list[RosterPlayer]:
        """Un jugador una sola vez entre los lanzadores del equipo."""
        used = {p.player_id for p in self.pitchers if p is not pitcher and p.player_id is not None}
        return [p for p in self.roster if p.player_id not in used]

    # ------------------------------------------------------------------ tabla
    def rebuild(self) -> None:
        """Vuelve a armar los renglones (al agregar o quitar relevistas)."""
        if not self.team.pitchers:
            self.team.pitchers.append(Pitcher())
        self.table.clearSpans()
        self.table.setRowCount(0)  # sin widgets viejos (el renglón de Totales cambia de lugar)
        self.table.setRowCount(len(self.pitchers) + 1)
        for row, pitcher in enumerate(self.pitchers):
            self._build_row(row, pitcher)
        total_row = len(self.pitchers)
        self.table.setSpan(total_row, COL_ORDER, 1, 2)
        item = QTableWidgetItem(i18n.tr("Totales"))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setFont(self._bold())
        self.table.setItem(total_row, COL_ORDER, item)
        self.table.setCellWidget(total_row, COL_REMOVE, None)
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, ROW_HEIGHT)
        self._fit_height()
        self.refresh_stats()

    def _fit_height(self) -> None:
        height = self.table.horizontalHeader().height() or 30
        height += ROW_HEIGHT * self.table.rowCount() + 2
        self.table.setFixedHeight(height)
        width = sum(self.table.columnWidth(c) for c in range(self.table.columnCount())) + 2
        self.table.setMinimumWidth(width)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(max(hint.width(), self.table.minimumWidth()), hint.height())

    @staticmethod
    def _bold() -> QFont:
        font = QFont()
        font.setBold(True)
        return font

    def _build_row(self, row: int, pitcher: Pitcher) -> None:
        order = QTableWidgetItem(str(row + 1))
        order.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, COL_ORDER, order)

        cell = QWidget(objectName="subCell")
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(4 if row else 2, 0, 2, 0)
        layout.setSpacing(4)
        if row:
            layout.addWidget(QLabel(RELIEF_ARROW, objectName="reliefArrow"))
        name = QComboBox(objectName="pitcherName")
        name.setEditable(True)
        name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        name.setToolTip("Escribe el nombre o elígelo del roster del equipo")
        roster = self.available_roster(pitcher)
        name.addItems([p.label() for p in roster])
        search_in_combo(name)  # cualquier parte del nombre, sin acentos
        current = next((p for p in self.roster if p.player_id == pitcher.player_id), None)
        name.setCurrentIndex(-1)
        name.setEditText(current.label() if current is not None else pitcher.name)
        name.lineEdit().setPlaceholderText(placeholder(row))
        name.setProperty("reliever", row > 0)  # el abridor sin nombre no es "provisional"
        self._mark_provisional(name, pitcher)
        name.currentTextChanged.connect(lambda text, p=pitcher, n=name: self._on_name(p, n, text))
        name.activated.connect(lambda *_: QTimer.singleShot(0, self.rebuild))  # sale de las listas de los demás
        layout.addWidget(name, 1)
        if row:
            inning = QComboBox(objectName="enteredInning")
            inning.addItems([str(i) for i in range(1, self.team.innings + 1)])
            inning.setToolTip("Entrada en que entró a lanzar")
            inning.setCurrentIndex(min(max((pitcher.entered_inning or 1) - 1, 0),
                                       self.team.innings - 1))
            inning.currentIndexChanged.connect(lambda i, p=pitcher: self._set_entry(p, inning=i + 1))
            outs = QComboBox(objectName="enteredOuts")
            outs.addItems([i18n.tr(o) for o in OUTS_OPTIONS])
            outs.setToolTip("Outs que había en la entrada cuando entró")
            outs.setCurrentIndex(min(max(pitcher.entered_outs, 0), 2))
            outs.currentIndexChanged.connect(lambda i, p=pitcher: self._set_entry(p, outs=i))
            layout.addWidget(inning)
            layout.addWidget(outs)
            if pitcher.entered_inning is None:  # partidos guardados sin la entrada
                pitcher.entered_inning = inning.currentIndex() + 1
        self.table.setCellWidget(row, COL_NAME, cell)

        for col, (_, attr, tip) in enumerate(COLUMNS, start=FIRST_STAT_COL):
            if attr == "er":
                field = QLineEdit(objectName="erInput")
                field.setValidator(QIntValidator(0, 99, field))
                field.setAlignment(Qt.AlignmentFlag.AlignCenter)
                field.setToolTip(tip)
                field.setText("" if pitcher.er is None else str(pitcher.er))
                field.textEdited.connect(lambda text, p=pitcher: self._set_er(p, text))
                self.table.setCellWidget(row, col, field)
            elif attr in INPUTS:
                spin = StatSpinBox()
                spin.setRange(0, 999 if attr == "pitches" else 99)
                spin.setToolTip(tip)
                spin.setValue(getattr(pitcher, attr))
                spin.valueChanged.connect(lambda v, p=pitcher, a=attr: self._set_input(p, a, v))
                self.table.setCellWidget(row, col, spin)
            else:
                item = QTableWidgetItem()
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setFont(self._bold())
                item.setToolTip(tip)
                self.table.setItem(row, col, item)

        if row:
            remove = QPushButton(objectName="removeSubButton")
            remove.setIcon(make_icon("remove", REMOVE_COLOR))
            remove.setToolTip("Quitar al relevista")
            remove.clicked.connect(lambda *_, p=pitcher: QTimer.singleShot(0, lambda: self.remove_pitcher(p)))
            self.table.setCellWidget(row, COL_REMOVE, remove)
        else:
            self.table.setCellWidget(row, COL_REMOVE, None)

    def _mark_provisional(self, combo: QComboBox, pitcher: Pitcher) -> None:
        provisional = (bool(combo.property("reliever")) and not pitcher.name.strip()
                       and pitcher.player_id is None)
        if combo.property("provisional") != provisional:
            combo.setProperty("provisional", provisional)
            combo.style().unpolish(combo)
            combo.style().polish(combo)

    # -------------------------------------------------------------- captura
    def _on_name(self, pitcher: Pitcher, combo: QComboBox, text: str) -> None:
        player = next((p for p in self.roster if p.label() == text), None)
        if player is not None:
            pitcher.player_id, pitcher.name = player.player_id, player.name
        else:
            pitcher.player_id, pitcher.name = None, text.strip()
        self._mark_provisional(combo, pitcher)
        self.data_changed.emit()

    def _set_entry(self, pitcher: Pitcher, inning: int | None = None, outs: int | None = None) -> None:
        if inning is not None:
            pitcher.entered_inning = inning
        if outs is not None:
            pitcher.entered_outs = outs
        self.refresh_stats()
        self.data_changed.emit()

    def _set_er(self, pitcher: Pitcher, text: str) -> None:
        pitcher.er = int(text) if text.strip() else None
        self._refresh_totals()
        self.data_changed.emit()

    def _set_input(self, pitcher: Pitcher, attr: str, value: int) -> None:
        setattr(pitcher, attr, value)
        self._refresh_totals()
        self.data_changed.emit()

    # --------------------------------------------------------- estadísticas
    def refresh_stats(self, *_) -> None:
        """Recalcula lo que recibió cada lanzador con los turnos del contrario."""
        self.lines = pitching_lines(self.pitchers, self.opponent)
        for row, (pitcher, line) in enumerate(zip(self.pitchers, self.lines)):
            for col, (_, attr, _) in enumerate(COLUMNS, start=FIRST_STAT_COL):
                if attr == "er":
                    field = self.table.cellWidget(row, col)
                    if isinstance(field, QLineEdit):
                        field.setPlaceholderText(str(line.r))
                elif attr not in INPUTS:
                    item = self.table.item(row, col)
                    if item is not None:
                        item.setText(str(getattr(line, attr)))
        self._refresh_totals()

    def _refresh_totals(self) -> None:
        row = len(self.pitchers)
        if row >= self.table.rowCount():
            return
        total, typed = pitching_totals(self.pitchers, self.lines)
        for col, (_, attr, _) in enumerate(COLUMNS, start=FIRST_STAT_COL):
            value = typed[attr] if attr in typed else getattr(total, attr)
            item = self.table.item(row, col)
            if item is None:
                item = QTableWidgetItem()
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setFont(self._bold())
                self.table.setItem(row, col, item)
            item.setText(str(value))

    def er_of(self, index: int) -> int:
        """ER del lanzador (capturada o la de R)."""
        return pitcher_er(self.pitchers[index], self.lines[index])
