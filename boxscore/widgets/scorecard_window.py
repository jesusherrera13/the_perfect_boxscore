"""Scorecard: barra de acciones y scorecard de cada equipo (lineups, jugadas
por entrada y estadísticas), en pestañas. Va en la columna derecha de la
ventana principal (``embedded=True``) o en su propia ventana.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QStackedWidget, QTabBar, QVBoxLayout, QWidget

from boxscore.widgets.lineup_table import LineupPanel


class ScorecardWindow(QWidget):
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
        self.stack = QStackedWidget(objectName="teamPanels")
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((0, 0, 0, 0) if embedded else (8, 4, 8, 8)))
        layout.addWidget(self.tabs)
        layout.addWidget(self.stack, 1)

    def set_panels(self, away: LineupPanel, home: LineupPanel) -> None:
        """Pone los paneles del partido (se llama otra vez tras "Nuevo juego")."""
        while self.stack.count():
            old = self.stack.widget(0)
            self.stack.removeWidget(old)
            old.deleteLater()
        self.stack.addWidget(away)
        self.stack.addWidget(home)
        self.stack.setCurrentIndex(self.tabs.currentIndex())
        # La vista (compacta / completa) es la misma para los dos equipos y, al
        # cambiarla, la ventana ajusta su ancho.
        away.slim_button.toggled.connect(home.slim_button.setChecked)
        home.slim_button.toggled.connect(away.slim_button.setChecked)
        away.slim_button.toggled.connect(lambda: QTimer.singleShot(0, self.fit_width))
        if not self.embedded:
            self.resize(self.sizeHint().width(), 900)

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

    def set_team_names(self, away: str, home: str) -> None:
        self.tabs.setTabText(0, away or "VISITANTE")
        self.tabs.setTabText(1, home or "LOCAL")
