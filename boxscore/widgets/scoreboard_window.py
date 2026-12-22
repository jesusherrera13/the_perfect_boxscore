"""Ventana compacta del marcador para capturarla en OBS (captura de ventana).

Muestra las carreras por entrada, R/H/E y la situación del juego: entrada
(▲ alta / ▼ baja), bases ocupadas, bolas, strikes y outs. Se ajusta a su
contenido (no se redimensiona) y se actualiza sola mientras se captura.

Modos:
- "Linescore": carreras por entrada y R/H/E.
- "Score" (default): solo R/H/E.
- "Slim": una sola línea "VISITANTE 3 - 3 LOCAL".
En todos, arriba van el pitcher y los tres próximos bateadores, y a la derecha
del marcador, dos columnas: la entrada con el diamante de bases, y el conteo en
círculos, una fila por bolas (3), strikes (2) y outs (2).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.models import INNINGS, MAX_INNINGS
from boxscore.scorecard import Situation, current_matchup, game_situation
from boxscore.widgets.bases import BasesWidget
from boxscore.widgets.count_control import OUT_COLOR, Circles
from boxscore.widgets.line_score import team_color
from boxscore.widgets.play_editor import BALL_COLOR, STRIKE_COLOR
from boxscore.widgets.turn_bar import TurnBar

if TYPE_CHECKING:
    from boxscore.main_window import MainWindow

STACK_BALLS, STACK_STRIKES, STACK_OUTS = 3, 2, 2
STACK_DIAMETER = 14

LINESCORE, SCORE, SLIM = "linescore", "score", "slim"
MODES = (LINESCORE, SCORE, SLIM)
# Columnas: marcador ▶, equipo, entradas (con lugar para extra innings), separación, R, H, E.
GAP_COL, TOTALS_COL = MAX_INNINGS + 2, MAX_INNINGS + 3

class ScoreboardWindow(QWidget):
    """Marcador compacto en ventana propia (para OBS)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("scoreboard")
        self.setWindowTitle("Marcador · The Perfect Boxscore")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.main: MainWindow | None = None
        self.mode = LINESCORE
        i18n.hub.changed.connect(self.refresh)

        # --- Línea por entradas ------------------------------------------------
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(0)
        self.inning_headers: list[QLabel] = []
        self.innings = 0  # entradas que se ven (las agrega _set_innings)
        for i, text in enumerate(("R", "H", "E")):  # C / H / E en español
            grid.addWidget(i18n.bind(self._cell("", "sbHeader"), text, kind="code"),
                           0, TOTALS_COL + i)
        self._grid = grid
        self.rows: dict[str, dict] = {}
        for row, key in enumerate(("away", "home"), start=1):
            marker = QLabel(objectName="sbMarker", alignment=Qt.AlignmentFlag.AlignCenter)
            marker.setFixedWidth(18)
            name = QLabel(objectName="sbTeam")
            name.setMinimumWidth(110)
            totals = [self._cell("0", "sbRuns"), self._cell("0", "sbTotal"), self._cell("0", "sbTotal")]
            grid.addWidget(marker, row, 0)
            grid.addWidget(name, row, 1)
            for i, lbl in enumerate(totals):
                grid.addWidget(lbl, row, TOTALS_COL + i)
            self.rows[key] = {"marker": marker, "name": name, "innings": [], "totals": totals}

        # --- Situación a la derecha de E: entrada y diamante | conteo ----------
        # Conteo como en la TV, una fila por cuenta: 3 bolas, 2 strikes, 2 outs
        # (la 4ª bola / 3er strike / 3er out ya cambian la jugada).
        self.balls = Circles(STACK_BALLS, BALL_COLOR, diameter=STACK_DIAMETER)
        self.strikes = Circles(STACK_STRIKES, STRIKE_COLOR, diameter=STACK_DIAMETER)
        self.outs = Circles(STACK_OUTS, OUT_COLOR, diameter=STACK_DIAMETER)
        self.count_stack = QWidget()
        stack = QGridLayout(self.count_stack)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setHorizontalSpacing(6)
        stack.setVerticalSpacing(0)
        for row, (caption, circles) in enumerate(
                (("B", self.balls), ("S", self.strikes), ("O", self.outs))):
            stack.addWidget(QLabel(caption, objectName="sbStackCaption"), row, 0)
            stack.addWidget(circles, row, 1, Qt.AlignmentFlag.AlignLeft)

        self.side_line = QFrame(objectName="sbLine")
        self.side_line.setFixedWidth(1)
        self.situation_panel = QWidget()
        panel = QHBoxLayout(self.situation_panel)
        panel.setContentsMargins(0, 0, 0, 0)
        panel.setSpacing(14)
        situation = QVBoxLayout()
        situation.setSpacing(2)
        self.inning_label = QLabel(objectName="sbSituation", alignment=Qt.AlignmentFlag.AlignCenter)
        self.bases = BasesWidget()
        situation.addWidget(self.inning_label, 0, Qt.AlignmentFlag.AlignHCenter)
        situation.addWidget(self.bases, 0, Qt.AlignmentFlag.AlignHCenter)
        panel.addLayout(situation)
        panel.addWidget(self.count_stack, 0, Qt.AlignmentFlag.AlignVCenter)

        self.grid_panel = QWidget()
        self.grid_panel.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)

        # --- Slim: una sola línea "SUTERM 3 - 3 UAS | ▼ 3ª ◇ | B S O" -------------
        self.slim_panel = QWidget()
        slim = QGridLayout(self.slim_panel)
        slim.setContentsMargins(0, 0, 0, 0)
        slim.setHorizontalSpacing(10)
        slim.setVerticalSpacing(0)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        center = Qt.AlignmentFlag.AlignCenter
        slim.addWidget(i18n.bind(QLabel(objectName="sbSlimCaption"), "VISITANTE"), 0, 0, right)
        slim.addWidget(i18n.bind(QLabel(objectName="sbSlimCaption"), "LOCAL"), 0, 4, left)
        self.slim_names = {"away": QLabel(objectName="sbTeam"), "home": QLabel(objectName="sbTeam")}
        self.slim_runs = {"away": QLabel(objectName="sbRuns"), "home": QLabel(objectName="sbRuns")}
        slim.addWidget(self.slim_names["away"], 1, 0, right)
        slim.addWidget(self.slim_runs["away"], 1, 1, center)
        slim.addWidget(QLabel("-", objectName="sbRuns"), 1, 2, center)
        slim.addWidget(self.slim_runs["home"], 1, 3, center)
        slim.addWidget(self.slim_names["home"], 1, 4, left)

        # Marcador (Linescore / Score o Slim) | entrada y diamante | conteo.
        self.top = QWidget()
        top = QHBoxLayout(self.top)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        top.addWidget(self.grid_panel)
        top.addWidget(self.slim_panel)
        top.addWidget(self.side_line)
        top.addWidget(self.situation_panel)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(4)
        self.turn_bar = TurnBar()
        layout.addWidget(self.turn_bar, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.top)
        # "Pack": la ventana toma el tamaño justo de su contenido y no se estira.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self._set_innings(INNINGS)

    @staticmethod
    def _cell(text: str, name: str) -> QLabel:
        lbl = QLabel(text, objectName=name, alignment=Qt.AlignmentFlag.AlignCenter)
        lbl.setFixedWidth(30)
        return lbl

    def _set_innings(self, innings: int) -> None:
        """Columnas de entrada que se ven: 9, o más con extra innings."""
        for i in range(len(self.inning_headers), innings):
            header = self._cell(str(i + 1), "sbHeader")
            self.inning_headers.append(header)
            self._grid.addWidget(header, 0, i + 2)
            for row, key in enumerate(("away", "home"), start=1):
                lbl = self._cell("", "sbInning")
                self.rows[key]["innings"].append(lbl)
                self._grid.addWidget(lbl, row, i + 2)
        self.innings = innings
        self.set_mode(self.mode)

    # ------------------------------------------------------------------ API
    def set_mode(self, mode: str) -> None:
        """Cambia entre Linescore, Score (default) y Slim."""
        if mode not in MODES:
            raise ValueError(f"Modo de marcador desconocido: {mode}")
        show = mode == LINESCORE
        slim = mode == SLIM
        self.grid_panel.setVisible(not slim)
        self.slim_panel.setVisible(slim)
        for cells in (self.inning_headers, *(row["innings"] for row in self.rows.values())):
            for i, lbl in enumerate(cells):
                lbl.setVisible(show and i < self.innings)
        self._grid.setColumnMinimumWidth(GAP_COL, 14 if show else 0)
        self.mode = mode
        # La ventana se encoge / crece al quitar o poner entradas.
        self.grid_panel.layout().activate()
        self.grid_panel.updateGeometry()
        self.top.layout().activate()
        self.top.updateGeometry()
        self.layout().activate()

    def bind(self, main: MainWindow) -> None:
        """Conecta la ventana al partido (se llama otra vez tras "Nuevo juego")."""
        self.main = main
        for table in (main.away_table, main.home_table):
            table.stats_changed.connect(self.refresh)
            table.current_changed.connect(self.refresh)
            table.data_changed.connect(self.refresh)  # nombres
        for pitching in (main.away_pitching, main.home_pitching):
            pitching.data_changed.connect(self.refresh)
        for panel in (main.away_panel, main.home_panel):
            panel.editor.balls_count.valueChanged.connect(self.refresh)
            panel.editor.strikes_count.valueChanged.connect(self.refresh)
        main.header.team_name_changed.connect(self.refresh)
        main.header.errors_changed.connect(self.refresh)
        main.header.team_color_changed.connect(self.refresh)
        self.refresh()

    def situation(self) -> Situation | None:
        m = self.main
        return game_situation(m.away, m.away_table.states, m.home, m.home_table.states)

    def refresh(self, *_) -> None:
        m = self.main
        if m is None:
            return
        sit = self.situation()
        if self.innings != m.away.innings:
            self._set_innings(m.away.innings)
        self.turn_bar.show_matchup(
            current_matchup(m.away, m.away_table.states, m.home, m.home_table.states))
        for key, team, table in (("away", m.away, m.away_table), ("home", m.home, m.home_table)):
            row = self.rows[key]
            line = table.line()
            row["name"].setText(team.name or i18n.tr("VISITANTE" if key == "away" else "LOCAL"))
            self.slim_names[key].setText(row["name"].text())
            self.slim_runs[key].setText(str(line.runs))
            for lbl, text in zip(row["innings"], line.innings_text):  # "X": el local no bateó la 9ª
                lbl.setText(text)
            for lbl, value in zip(row["totals"], (line.runs, line.hits, team.errors)):
                lbl.setText(str(value))
            row["marker"].setText("▶" if sit and sit.batting == key else "")
            # Franja del color del equipo junto al nombre (en Slim, del lado del marcador).
            color = team_color(team, key)
            row["name"].setStyleSheet(f"border-left: 5px solid {color}; padding-left: 8px;")
            side = "right" if key == "away" else "left"
            self.slim_names[key].setStyleSheet(
                f"border-{side}: 5px solid {color}; padding-{side}: 8px;")

        for i, lbl in enumerate(self.inning_headers):
            lbl.setProperty("current", bool(sit and sit.inning == i + 1))
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

        if sit is None:
            inning_text = i18n.tr("Final")
            balls = strikes = outs = 0
            bases: frozenset[int] = frozenset()
        else:
            arrow = "▲" if sit.batting == "away" else "▼"
            inning_text = f"{arrow} {i18n.inning(sit.inning)}"
            editor = (m.away_panel if sit.batting == "away" else m.home_panel).editor
            balls, strikes = editor.balls_count.value(), editor.strikes_count.value()
            outs, bases = sit.outs, sit.bases
        for circles, value in ((self.balls, balls), (self.strikes, strikes), (self.outs, outs)):
            circles.value = value
            circles.update()
        self.inning_label.setText(inning_text)
        self.bases.set_bases(bases)
