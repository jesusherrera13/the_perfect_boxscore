"""Scorecard: barra de acciones y scorecard de cada equipo (lineups, jugadas
por entrada y estadísticas), en pestañas. Va en la columna derecha de la
ventana principal (``embedded=True``) o en su propia ventana.

Arriba, una pestaña por equipo (con su número de jugadores); debajo, tres
subpestañas: Bateadores (el scorecard del lineup), Lanzadores (abridor y
relevistas, con lo que recibieron de los turnos del equipo contrario) y Roster
(los jugadores del equipo en el torneo de eljuegoperfecto.com, para editarlos o
quitarlos).
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QLabel, QStackedWidget, QTabBar, QVBoxLayout, QWidget

from boxscore import i18n
from boxscore.models import TeamGame
from boxscore.widgets.lineup_table import LineupPanel
from boxscore.widgets.pitching_table import PitchingPanel
from boxscore.widgets.roster_panel import RosterPanel

BATTING_VIEW, PITCHING_VIEW, ROSTER_VIEW = 0, 1, 2


def lineup_count(team: TeamGame) -> int:
    """Jugadores capturados en el lineup (titulares y sustitutos)."""
    return sum(1 for b in team.batters() if b.name.strip() or b.player_id is not None)


class ScorecardWindow(QWidget):
    view_changed = Signal(int)  # BATTING_VIEW / PITCHING_VIEW / ROSTER_VIEW

    def __init__(self, parent: QWidget | None = None, embedded: bool = False):
        flags = Qt.WindowType.Widget if embedded else Qt.WindowType.Window
        super().__init__(parent, flags)
        self.embedded = embedded
        self.setObjectName("scorecardWindow")
        self.setWindowTitle("Scorecard · The Perfect Boxscore")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.addTab("")
        self.tabs.addTab("")
        # Número de jugadores de cada equipo, junto a su nombre.
        self.team_counts = [QLabel("0", objectName="tabCount") for _ in range(2)]
        for i, label in enumerate(self.team_counts):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.tabs.setTabButton(i, QTabBar.ButtonPosition.RightSide, label)
        # Bateadores / Lanzadores / Roster del equipo de la pestaña.
        self.view_tabs = QTabBar(objectName="viewTabs")
        self.view_tabs.setDrawBase(False)
        self.view_tabs.setExpanding(False)
        for _ in range(3):
            self.view_tabs.addTab("")
        self.pitcher_count = QLabel("1", objectName="tabCount")
        self.pitcher_count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view_tabs.setTabButton(PITCHING_VIEW, QTabBar.ButtonPosition.RightSide,
                                    self.pitcher_count)
        # Jugadores del roster del equipo ("–" mientras no se consulta).
        self.roster_count = QLabel("–", objectName="tabCount")
        self.roster_count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view_tabs.setTabButton(ROSTER_VIEW, QTabBar.ButtonPosition.RightSide,
                                    self.roster_count)
        self.stack = QStackedWidget(objectName="teamPanels")
        self.pitching_stack = QStackedWidget(objectName="teamPanels")
        self.pitching_stack.hide()
        self.roster_stack = QStackedWidget(objectName="teamPanels")
        self.roster_stack.hide()
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        self.tabs.currentChanged.connect(self.pitching_stack.setCurrentIndex)
        self.tabs.currentChanged.connect(self.roster_stack.setCurrentIndex)
        self.tabs.currentChanged.connect(lambda *_: self.refresh_counts())
        self.view_tabs.currentChanged.connect(self._show_view)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((0, 0, 0, 0) if embedded else (8, 4, 8, 8)))
        layout.setSpacing(2)
        layout.addWidget(self.tabs)
        layout.addWidget(self.view_tabs)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.pitching_stack, 1)
        layout.addWidget(self.roster_stack, 1)
        self.teams: tuple[TeamGame, TeamGame] | None = None
        self._names = ("", "")
        self._retranslate()
        i18n.hub.changed.connect(self._retranslate)

    @property
    def view(self) -> int:
        return self.view_tabs.currentIndex()

    def _show_view(self, view: int) -> None:
        self.stack.setVisible(view == BATTING_VIEW)
        self.pitching_stack.setVisible(view == PITCHING_VIEW)
        self.roster_stack.setVisible(view == ROSTER_VIEW)
        self.view_changed.emit(view)

    def set_panels(self, away: LineupPanel, home: LineupPanel,
                   away_pitching: PitchingPanel | None = None,
                   home_pitching: PitchingPanel | None = None,
                   away_roster: RosterPanel | None = None,
                   home_roster: RosterPanel | None = None) -> None:
        """Pone los paneles del partido (se llama otra vez tras "Nuevo juego")."""
        for stack in (self.stack, self.pitching_stack, self.roster_stack):
            while stack.count():
                old = stack.widget(0)
                stack.removeWidget(old)
                old.deleteLater()
        self.stack.addWidget(away)
        self.stack.addWidget(home)
        self.stack.setCurrentIndex(self.tabs.currentIndex())
        self.teams = (away.table.team, home.table.team)
        for panel in (away_pitching, home_pitching):
            if panel is not None:
                self.pitching_stack.addWidget(panel)
                panel.pitchers_changed.connect(self.refresh_counts)
        self.pitching_stack.setCurrentIndex(self.tabs.currentIndex())
        for panel in (away_roster, home_roster):
            if panel is not None:
                self.roster_stack.addWidget(panel)
                panel.roster_changed.connect(self.refresh_counts)
        self.roster_stack.setCurrentIndex(self.tabs.currentIndex())
        for panel in (away, home):
            panel.table.data_changed.connect(self.refresh_counts)
        self.refresh_counts()
        # La vista (compacta / completa) es la misma para los dos equipos y, al
        # cambiarla, la ventana ajusta su ancho.
        away.slim_button.toggled.connect(home.slim_button.setChecked)
        home.slim_button.toggled.connect(away.slim_button.setChecked)
        away.slim_button.toggled.connect(lambda: QTimer.singleShot(0, self.fit_width))
        if not self.embedded:
            self.resize(self.sizeHint().width(), 900)

    def refresh_counts(self, *_) -> None:
        """Jugadores de cada equipo y lanzadores del equipo de la pestaña."""
        if self.teams is None:
            return
        for label, team in zip(self.team_counts, self.teams):
            label.setText(str(lineup_count(team)))
            label.adjustSize()
        index = self.tabs.currentIndex()
        team = self.teams[index if index in (0, 1) else 0]
        self.pitcher_count.setText(str(len(team.pitchers)))
        self.pitcher_count.adjustSize()
        roster = self.roster_stack.widget(index) if index < self.roster_stack.count() else None
        loaded = roster is not None and roster.roster is not None
        self.roster_count.setText(str(len(roster.entries)) if loaded else "–")
        self.roster_count.adjustSize()
        # Las pestañas se vuelven a medir (el número puede tener otro ancho).
        for bar in (self.tabs, self.view_tabs):
            for i in range(bar.count()):
                bar.setTabText(i, bar.tabText(i))

    def fit_width(self) -> None:
        """Ajusta el ancho de la ventana (la propia o la principal) a su
        contenido (tras cambiar la vista)."""
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        # Los tamaños mínimos quedan en caché (también en la pestaña oculta):
        # se recalculan antes de medir.
        for i in range(self.stack.count()):
            self.stack.widget(i).layout().invalidate()
            self.stack.widget(i).layout().activate()
        self.stack.updateGeometry()
        widget = self
        while widget is not None:
            if widget.layout() is not None:
                widget.layout().invalidate()
                widget.layout().activate()
            widget = widget.parentWidget()
        window.resize(window.minimumSizeHint().width(), window.height())

    def _retranslate(self, *_) -> None:
        for i, text in enumerate(("Bateadores", "Lanzadores", "Roster")):
            self.view_tabs.setTabText(i, i18n.tr(text))
        self.set_team_names(*self._names)

    def set_team_names(self, away: str, home: str) -> None:
        self._names = (away, home)
        away = away or i18n.tr("VISITANTE")
        home = home or i18n.tr("LOCAL")
        self.tabs.setTabText(0, away)
        self.tabs.setTabText(1, home)
        # La nota de cada equipo nombra al contrario (de sus turnos salen los números).
        for i, other in ((0, home), (1, away)):
            if i < self.pitching_stack.count():
                self.pitching_stack.widget(i).set_opponent_name(other)
