"""Ventana principal: equipos (nombre, color y R/H/E), situación y acciones.

Aquí se capturan los nombres (se aplican al salir del campo) y el color de
cada equipo (se muestra en la ventana del marcador OBS); también se ven las
carreras, hits y errores de cada equipo, la entrada, las bases ocupadas y la
cuenta (bolas, strikes y outs).
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.models import DEFAULT_TEAM_COLORS, TeamGame
from boxscore.widgets.bases import BasesWidget
from boxscore.widgets.count_control import OUT_COLOR, Circles
from boxscore.widgets.icons import make_icon
from boxscore.widgets.play_editor import BALL_COLOR, STRIKE_COLOR
from boxscore.widgets.turn_bar import TurnBar
from boxscore.widgets.uppercase import cap_name

# Conteo apilado, como en la TV.
STACK_BALLS, STACK_STRIKES, STACK_OUTS = 3, 2, 2
STACK_DIAMETER = 14

# Modos del marcador compacto para OBS: (modo, texto del botón).
SCOREBOARD_MODES = [
    ("score", "Default"), ("linescore", "Linescore"), ("slim", "Slim"),
]
DEFAULT_SCOREBOARD_MODE = "score"  # el que se abre al iniciar la app
TEAM_CAPTIONS = {"away": "Visita", "home": "Local"}
NAME_PLACEHOLDERS = {"away": "Nombre de la visita", "home": "Nombre del local"}
TOTALS = ("R", "H", "E")
TOTAL_WIDTH = 26  # px por columna de R / H / E
NEW_GAME_COLOR = "#ff8a80"  # rojo, como antes el texto de "Nuevo juego"


def _separator() -> QFrame:
    """Línea vertical entre grupos de botones."""
    line = QFrame(objectName="toolSeparator")
    line.setFixedSize(1, 22)
    return line


def _icon_button(icon: str, tip: str, color: str = "#ffffff") -> QPushButton:
    """Botón solo con icono; el texto va en el tooltip. Mismo estilo y tamaño
    que "Limpiar jugada" (playButton, icono de 14 px)."""
    btn = QPushButton(toolTip=tip, objectName="playButton")
    btn.setIcon(make_icon(icon, color))
    btn.setIconSize(QSize(14, 14))
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return btn


NAME_MIN_WIDTH = 150  # px del campo del nombre del equipo

def team_color(team: TeamGame, key: str) -> str:
    """Color del equipo (o el de omisión del visitante / local)."""
    return team.color or DEFAULT_TEAM_COLORS[key]


class LineScoreHeader(QFrame):
    """Equipos (nombre, color y R/H/E), situación del juego, acciones y
    opciones del marcador OBS."""

    team_name_changed = Signal(str, str)  # (visitante, local), al salir del campo
    team_color_changed = Signal()
    errors_changed = Signal()
    new_game_requested = Signal()
    language_changed = Signal(str)  # "es" / "en", al elegirlo en el selector
    # Abrir la ventana compacta para OBS en un modo: "linescore", "score" o "slim".
    scoreboard_requested = Signal(str)
    # Vista previa del PDF: True = Scorecard (con entradas), False = Scoreboard (sin ellas).
    pdf_requested = Signal(bool)
    glossary_requested = Signal()

    def __init__(self, away: TeamGame, home: TeamGame, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("lineScore")
        self.away, self.home = away, home
        self.teams = {"away": away, "home": home}

        # --- Equipos: nombre · color · R · H · E ---------------------------------
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        # Idioma de las etiquetas y de la nomenclatura, arriba de los nombres.
        self.language_combo = QComboBox(objectName="languageCombo")
        for lang, text in i18n.LANGUAGES.items():
            self.language_combo.addItem(text, lang)
        self.language_combo.setCurrentIndex(self.language_combo.findData(i18n.language()))
        self.language_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        i18n.bind(self.language_combo,
                  "Idioma de las etiquetas y de la nomenclatura de las estadísticas", "setToolTip")
        self.language_combo.currentIndexChanged.connect(
            lambda _: self.language_changed.emit(self.language_combo.currentData()))
        grid.addWidget(self.language_combo, 0, 1, Qt.AlignmentFlag.AlignLeft)
        for i, text in enumerate(TOTALS):
            grid.addWidget(i18n.bind(self._total_cell("", "colHeader"), text, kind="code"),
                           0, 3 + i)
        self.rows: dict[str, dict] = {}
        for row, (key, team) in enumerate(self.teams.items(), start=1):
            caption = i18n.bind(QLabel(objectName="teamCaption"), TEAM_CAPTIONS[key])
            name = QLineEdit(team.name, objectName="teamName")
            i18n.bind(name, NAME_PLACEHOLDERS[key], "setPlaceholderText")
            # Sin mínimo, en la vista completa (columna angosta) se recorta el nombre.
            name.setMinimumWidth(NAME_MIN_WIDTH)
            name.setToolTip("Al salir del campo (o con Enter) el nombre se capitaliza y se aplica")
            name.editingFinished.connect(self._commit_names)
            color = QPushButton(objectName="colorButton")
            color.setFixedSize(30, 20)  # alto del campo del nombre
            color.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            color.setToolTip("Color del equipo en la ventana del marcador")
            color.clicked.connect(lambda _=False, k=key: self._pick_color(k))
            grid.addWidget(caption, row, 0)
            grid.addWidget(name, row, 1)
            grid.addWidget(color, row, 2)
            totals = [self._total_cell("0", "rheValue") for _ in TOTALS]
            for i, lbl in enumerate(totals):
                grid.addWidget(lbl, row, 3 + i)
            self.rows[key] = {"name": name, "color": color, "totals": totals}
            self._show_color(key)
        grid.setColumnStretch(1, 1)

        # --- Acciones -----------------------------------------------------------
        # Exportar: cada botón abre la vista previa del PDF (desde ahí se guarda).
        # Solo icono (el texto va en el tooltip).
        self.pdf_scoreboard_button = _icon_button(
            "pdf_scoreboard",
            "Scoreboard: vista previa del PDF con jugadores y estadísticas, sin las entradas")
        self.pdf_scoreboard_button.clicked.connect(lambda: self.pdf_requested.emit(False))
        self.pdf_scorecard_button = _icon_button(
            "pdf_scorecard", "Scorecard: vista previa del PDF con la casilla de cada entrada")
        self.pdf_scorecard_button.clicked.connect(lambda: self.pdf_requested.emit(True))
        self.glossary_button = _icon_button(
            "glossary", "Glosario: vista previa del PDF con las abreviaturas de las jugadas")
        self.glossary_button.clicked.connect(self.glossary_requested)
        self.new_game_button = _icon_button(
            "new_game", "Nuevo juego: borrar el partido actual y empezar uno en blanco",
            NEW_GAME_COLOR)
        self.new_game_button.clicked.connect(self.new_game_requested)
        # A la derecha del diamante, el conteo apilado (como en el marcador de
        # OBS): bolas (3), strikes (2) y outs (2).
        self.balls = Circles(STACK_BALLS, BALL_COLOR, diameter=STACK_DIAMETER)
        self.strikes = Circles(STACK_STRIKES, STRIKE_COLOR, diameter=STACK_DIAMETER)
        self.outs = Circles(STACK_OUTS, OUT_COLOR, diameter=STACK_DIAMETER)
        self.count_stack = QWidget(objectName="lsCountStack")
        stack = QGridLayout(self.count_stack)
        stack.setContentsMargins(6, 0, 0, 0)
        stack.setHorizontalSpacing(8)
        stack.setVerticalSpacing(0)
        for row, (caption, circles) in enumerate(
                (("B", self.balls), ("S", self.strikes), ("O", self.outs))):
            stack.addWidget(QLabel(caption, objectName="lsStackCaption"), row, 0)
            stack.addWidget(circles, row, 1, Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(self.count_stack, 0, 7, 3, 1, Qt.AlignmentFlag.AlignVCenter)
        # La entrada (en la fila de R / H / E) y, debajo, las bases ocupadas a
        # la altura de los dos equipos.
        self.inning_label = QLabel(objectName="lsSituation")
        self.bases = BasesWidget()
        grid.setColumnMinimumWidth(6, self.bases.width() + 4)
        grid.addWidget(self.inning_label, 0, 6, Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(self.bases, 1, 6, 2, 1, Qt.AlignmentFlag.AlignCenter)

        # --- Barra: marcador OBS │ exportar PDF │ nuevo juego ----------------
        # Elegir un modo abre (o cambia) la ventana del marcador para capturarla en OBS.
        self.obs_group = QButtonGroup(self)
        # Un botón con icono por modo; el del modo abierto queda marcado.
        self.obs_buttons: dict[str, QPushButton] = {}
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        for mode, text in SCOREBOARD_MODES:
            btn = _icon_button(f"obs_{mode}",
                               f"{text}: abrir el marcador en su propia ventana (para OBS)")
            btn.setCheckable(True)
            self.obs_group.addButton(btn)
            self.obs_buttons[mode] = btn
            buttons.addWidget(btn)
        # buttonClicked también llega si ya estaba elegido: reabre la ventana cerrada.
        self.obs_group.buttonClicked.connect(
            lambda btn: self.scoreboard_requested.emit(
                next(m for m, b in self.obs_buttons.items() if b is btn)
            )
        )
        for group in ((self.pdf_scoreboard_button, self.pdf_scorecard_button,
                       self.glossary_button),
                      (self.new_game_button,)):
            buttons.addSpacing(4)
            buttons.addWidget(_separator())
            buttons.addSpacing(4)
            for btn in group:
                buttons.addWidget(btn)
        buttons.addStretch(1)
        self._buttons = buttons

        # Vista completa, una sola fila: equipos y R/H/E │ cuenta sobre los
        # botones (OBS, PDF). Vista compacta: los botones, debajo del marcador.
        controls = QVBoxLayout()
        controls.setSpacing(8)
        controls.addStretch(1)
        controls.addLayout(buttons)
        controls.addStretch(1)
        self._controls = controls
        self._divider = QFrame(objectName="toolSeparator")
        self._divider.setFixedWidth(1)
        layout = QGridLayout(self)
        self._layout = layout
        layout.setContentsMargins(8, 4, 8, 6)  # padding mínimo del recuadro
        layout.setHorizontalSpacing(24)
        layout.setVerticalSpacing(4)
        layout.addLayout(grid, 1, 0)
        layout.addWidget(self._divider, 1, 1)
        layout.addLayout(controls, 1, 2)
        # Pitcher y próximos bateadores: a la derecha; en la vista compacta, arriba.
        self.turn_bar = TurnBar(self)
        layout.addWidget(self.turn_bar, 1, 3)  # set_compact la acomoda
        layout.setColumnStretch(4, 1)

    # ------------------------------------------------------------------ API
    def set_team_name(self, key: str, name: str) -> None:
        """Escribe el nombre y lo aplica (como al salir del campo)."""
        self.rows[key]["name"].setText(name)
        self._commit_names()

    def show_game(
        self,
        totals: dict[str, tuple[int, int, int]],
        inning: str,
        bases: frozenset[int],
        balls: int,
        strikes: int,
        outs: int,
    ) -> None:
        """R/H/E de cada equipo ({"away": (r, h, e), ...}), entrada ("▲ 6ª",
        "Final"), bases ocupadas y cuenta."""
        for key, values in totals.items():
            for lbl, value in zip(self.rows[key]["totals"], values):
                lbl.setText(str(value))
        self.inning_label.setText(inning)
        self.bases.set_bases(bases)
        for circles, value in ((self.balls, balls), (self.strikes, strikes), (self.outs, outs)):
            circles.value = value
            circles.update()

    def set_language(self, lang: str) -> None:
        """Marca el idioma en el selector (sin avisar)."""
        self.language_combo.blockSignals(True)
        self.language_combo.setCurrentIndex(max(self.language_combo.findData(lang), 0))
        self.language_combo.blockSignals(False)

    def set_compact(self, compact: bool) -> None:
        """Vista compacta: los botones (OBS, PDF, nuevo juego) en una fila
        debajo del marcador; completa: a la derecha."""
        self._layout.removeItem(self._controls)
        self._layout.removeWidget(self.turn_bar)
        left = Qt.AlignmentFlag.AlignLeft
        if compact:
            self._layout.addWidget(self.turn_bar, 0, 0, left)
            self._layout.addLayout(self._controls, 2, 0)
        else:
            self._layout.addWidget(self.turn_bar, 1, 3, left | Qt.AlignmentFlag.AlignVCenter)
            self._layout.addLayout(self._controls, 1, 2)
        self._divider.setVisible(not compact)

    def add_view_button(self, button: QPushButton) -> None:
        """Pone el botón de vista compacta / completa enseguida de "Nuevo juego",
        separado por una línea."""
        at = self._buttons.indexOf(self.new_game_button) + 1
        for item in (button, _separator()):
            self._buttons.insertWidget(at, item)
        self._buttons.insertSpacing(at + 1, 4)
        self._buttons.insertSpacing(at, 4)

    def set_team_color(self, key: str, color: str) -> None:
        self.teams[key].color = QColor(color).name()
        self._show_color(key)
        self.team_color_changed.emit()

    # -------------------------------------------------------------- privados
    @staticmethod
    def _total_cell(text: str, name: str) -> QLabel:
        lbl = QLabel(text, objectName=name, alignment=Qt.AlignmentFlag.AlignCenter)
        lbl.setFixedWidth(TOTAL_WIDTH)
        return lbl

    def _commit_names(self) -> None:
        """Al salir del campo: capitaliza los nombres y los aplica si cambiaron."""
        names = []
        for key in ("away", "home"):
            line = self.rows[key]["name"]
            name = cap_name(line.text().strip())
            if line.text() != name:
                line.setText(name)
            names.append(name)
        away, home = names
        if (away, home) == (self.away.name, self.home.name):
            return
        self.away.name, self.home.name = away, home
        self.team_name_changed.emit(away, home)

    def _pick_color(self, key: str) -> None:
        team = self.teams[key]
        name = team.name or i18n.tr(TEAM_CAPTIONS[key])
        color = QColorDialog.getColor(QColor(team_color(team, key)), self, f"Color de {name}")
        if color.isValid():
            self.set_team_color(key, color.name())

    def _show_color(self, key: str) -> None:
        color = team_color(self.teams[key], key)
        self.rows[key]["color"].setStyleSheet(
            f"QPushButton#colorButton {{ background: {color}; border: 2px solid #3d4855; "
            f"border-radius: 4px; }} QPushButton#colorButton:hover {{ border-color: #e6e8eb; }}"
        )
