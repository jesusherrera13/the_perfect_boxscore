"""Scorecard del lineup: una casilla por entrada y estadísticas calculadas.

Columnas: Jugador, Pos, entradas 1-9, AB, R, H, RBI, BB, K, LOB (etiquetas).
Al hacer clic en una casilla de entrada se abre su jugada en el ``PlayEditor``
de arriba; "Siguiente" pasa al siguiente bateador y, al 3er out, a quien abre
la siguiente entrada.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QToolTip,
    QWidget,
)
from shiboken6 import isValid

from boxscore.ejp_api import RosterPlayer
from boxscore.widgets.uppercase import cap_name
from boxscore import i18n
from boxscore.models import (
    BASE_NAMES,
    INNINGS,
    STEAL_NAMES,
    LINEUP_SIZE,
    POSITIONS,
    RUNNER_OUT_RESULTS,
    Batter,
    BatterLine,
    TeamGame,
    format_rate,
    team_totals,
)
from boxscore.scorecard import (
    CELL_EMPTY,
    CELL_INACTIVE,
    CELL_NEXT_INNING,
    CELL_NOT_NEEDED,
    CELL_PINCH_RUN,
    CELL_PLAYED,
    CELL_SKIPPED,
    InningState,
    apply_walk,
    batter_line,
    cell_state,
    compute_innings,
    dp_batter_for,
    dp_candidates,
    fc_out_already_marked,
    inning_texts,
    mark_finished,
    mark_game_over,
    next_cell,
    pinch_run_play,
    missing_continuation,
    previous_cell,
    runs_by_inning,
    unused_continuations,
)
from boxscore.storage import play_from_dict, play_to_dict
from boxscore.widgets.diamond import CURRENT_ROLE, DIAMOND_ROLE, DiamondDelegate, DiamondInfo
from boxscore.widgets.icons import make_icon
from boxscore.widgets.name_search import NameCompleter, name_model, set_labels
from boxscore.widgets.play_editor import PlayEditor
from boxscore.widgets.player_stats_window import PlayerStatsWindow

STATS = [
    ("AB", "ab"), ("R", "r"), ("H", "h"), ("RBI", "rbi"), ("BB", "bb"), ("K", "k"),
    ("SB", "sb"), ("PK", "pk"), ("DP", "dp"), ("LOB", "lob"), ("AVG", "avg"),
]
RATE_STATS = {"avg"}  # se muestran como .333
COL_NAME, COL_POS = 0, 1
# Columnas AB … AVG (ocultas) antes de las entradas: las de entrada van al
# final porque cambian de número (vuelta al orden: "6 (2)").
FIRST_STAT_COL = 2
FIRST_INNING_COL = FIRST_STAT_COL + len(STATS)
HEADERS = ["Jugador", "Pos"] + [h for h, _ in STATS] + [str(i) for i in range(1, INNINGS + 1)]

# Anchos de columna (px)
NAME_COL_WIDTH = 220  # nombre + botón Game Stats
SLIM_NAME_COL_WIDTH = 185  # vista compacta: sin botón Game Stats, más angosta
POS_COL_WIDTH = 50   # combo de 2 caracteres ("SS", "LF") + flecha
INNING_COL_WIDTH = 80
# Con muchas entradas (extra innings) se angostan para no salirse de la pantalla.
INNINGS_MAX_WIDTH, INNING_COL_MIN = 11 * INNING_COL_WIDTH, 60
STAT_COL_WIDTH = 40
RATE_COL_WIDTH = 50  # AVG: ".333" / "1.000"
ROW_HEIGHT = 30
# Botón de vista del scorecard: el tooltip dice a qué vista se cambia.
COMPACT_TIP = "Vista compacta: solo la entrada en juego"
FULL_TIP = "Vista completa: todas las entradas"
GAME_STATS_TEXT = "Game Stats"  # abre la ventana con foto y estadísticas del jugador
REMOVE_COLOR = "#ff8a80"  # quitar sustituto (rojo, como antes el texto)
UNDO_LIMIT = 200  # cambios de jugada que se pueden deshacer
SUMMARY_ROW_HEIGHT = 26  # Totales y LOB
SUB_PREFIX = "└"
STEAL_SHORT = {2: "2", 3: "3", 4: "H"}  # "SB2·3" en la casilla
SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
PINCH_MARK = "CE"  # corredor emergente (en la casilla del bateador y en la del corredor)

# Colores de las casillas (fondo, texto)
COLORS = {
    "hit": ("#1b2a3f", "#8fc1ff"),
    "scored": ("#1d3527", "#7ee2a8"),
    "out": ("#1a2027", "#e6e8eb"),
    "on_base": ("#1b2a3f", "#c5ccd4"),
    "out_on_base": ("#3a1f22", "#ff8a80"),
    "current": ("#22324a", "#ffffff"),
    CELL_EMPTY: ("#1a2027", "#e6e8eb"),
    CELL_NEXT_INNING: ("#4a3b14", "#f5c46b"),
    CELL_SKIPPED: ("#14191e", "#4a5563"),
    CELL_INACTIVE: ("#101418", "#4a5563"),
    CELL_NOT_NEEDED: ("#14191e", "#4a5563"),
}
# Casillas rayadas (no se usan).
HATCHED = (CELL_SKIPPED, CELL_INACTIVE, CELL_NOT_NEEDED)
GAME_OVER_TIP = "El juego terminó: el local ya va ganando y no batea la baja de la última entrada"
UNPLAYED_TIP = "El partido se dio por terminado antes de esta entrada"


def stat_text(line: BatterLine, attr: str) -> str:
    """Texto de la estadística: conteos tal cual; AVG como .333 (sin AB: .000)."""
    value = getattr(line, attr)
    return format_rate(value) if attr in RATE_STATS else str(value)


@dataclass
class TeamLine:
    """Lo que el marcador necesita de un equipo."""

    runs_by_inning: list[int | None]
    innings_text: list[str]  # carreras por entrada; "X" = el local no bateó la 9ª
    runs: int
    hits: int
    lob: int


class _FocusRefresh(QObject):
    """Llama ``callback`` cada vez que el campo recibe el foco."""

    def __init__(self, parent: QObject, callback: Callable[[], None]):
        super().__init__(parent)
        self.callback = callback

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self.callback()
        return False


class LineupTable(QTableWidget):
    stats_changed = Signal()
    selection_changed = Signal()
    current_changed = Signal()   # cambió la casilla (bateador, entrada) activa
    data_changed = Signal()      # cambió nombre/posición (para guardar el partido)
    slim_changed = Signal()      # cambió el modo Slim o la entrada que muestra
    stats_requested = Signal(object)  # botón Game Stats de un registro (Batter)
    photo_changed = Signal(object, str)  # se cambió o quitó una foto: (Batter, "photo" o "card")

    def __init__(self, team: TeamGame, parent: QWidget | None = None):
        super().__init__(0, FIRST_INNING_COL + team.n_columns, parent)
        self.setObjectName("lineupTable")
        self.team = team
        self._selected: Batter | None = None
        self._current: tuple[Batter, int] | None = None
        self.states: list[InningState] = compute_innings(team)
        # Slim: solo una columna de entrada (la del turno activo), con ◀ ▶ para
        # ver las ya jugadas. ``_followed`` = entrada del turno activo la última
        # vez (si cambia, la vista la sigue).
        self.slim = False
        self.view_inning = 1
        self._followed: int | None = None
        # Deshacer: fotos de las jugadas antes de cada cambio, con la casilla
        # donde se hizo. ``_plays_snapshot`` es la foto del estado actual.
        self._undo: list[tuple[list, tuple[Batter, int] | None]] = []
        self._redo: list[tuple[list, tuple[Batter, int] | None]] = []  # lo deshecho
        self._plays_snapshot = self._snapshot_plays()
        # Turno al bat: entrada -> motivo por el que este equipo aún no puede
        # capturar jugadas nuevas en ella ("" = sí puede). None = sin restricción.
        # Outs de la media entrada en juego (los del marcador). None = sin partido.
        self.game_outs: Callable[[], int] | None = None
        # Solo en la tabla del local: entradas del visitante, para saber si el
        # juego terminó sin la baja de la 9ª (el local ya va ganando).
        self.rival_states: Callable[[], list[InningState]] | None = None
        # Partido terminado (botón Terminar): última entrada jugada; None = sigue.
        self.final_inning: Callable[[], int | None] | None = None
        # Roster del equipo (eljuegoperfecto.com): se ofrece al escribir el nombre.
        self.roster: list[RosterPlayer] = []

        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWordWrap(True)

        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setStretchLastSection(False)
        header.setHighlightSections(False)
        header.setDefaultSectionSize(STAT_COL_WIDTH)
        header.resizeSection(COL_NAME, NAME_COL_WIDTH)
        header.resizeSection(COL_POS, POS_COL_WIDTH)
        self._diamond_delegate = DiamondDelegate(self)
        for i, (_, attr) in enumerate(STATS):
            if attr in RATE_STATS:
                header.resizeSection(FIRST_STAT_COL + i, RATE_COL_WIDTH)
        # Filas de alto fijo: no se pueden redimensionar arrastrando.
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.verticalHeader().setMinimumSectionSize(SUMMARY_ROW_HEIGHT)
        self.verticalHeader().setMinimumWidth(24)
        self.verticalHeader().sectionClicked.connect(self._select_row)
        self.cellClicked.connect(self._on_cell_clicked)
        QApplication.instance().focusChanged.connect(self._on_focus_changed)

        # Columnas AB … AVG ocultas: van en la fila del turno y en "Game Stats".
        for i in range(len(STATS)):
            self.setColumnHidden(FIRST_STAT_COL + i, True)

        self.rebuild()
        self._fit_width()
        i18n.hub.changed.connect(self._on_language_changed)

    def _on_language_changed(self, *_) -> None:
        """Encabezados, Totales / LOB y anotación de las casillas en el idioma nuevo."""
        self.rebuild()
        if self.slim:
            self._apply_slim()

    # ------------------------------------------------------------ construcción
    def _rows(self) -> list[tuple[int, int, Batter]]:
        return [
            (slot_idx, sub_idx, batter)
            for slot_idx, slot in enumerate(self.team.lineup)
            for sub_idx, batter in enumerate(slot)
        ]

    def _sync_columns(self) -> None:
        """Columnas de entrada según ``team.columns`` (una más en cada vuelta al orden)."""
        n = self.team.n_columns
        self.setColumnCount(FIRST_INNING_COL + n)
        self.setHorizontalHeaderLabels(
            [i18n.tr("Jugador"), i18n.tr("Pos")] + [i18n.code(h) for h, _ in STATS]
            + [self.team.column_label(c) for c in range(1, n + 1)])
        for i, (h, _) in enumerate(STATS):
            self.horizontalHeaderItem(FIRST_STAT_COL + i).setToolTip(i18n.stat_name(h))
        header = self.horizontalHeader()
        width = min(INNING_COL_WIDTH, max(INNING_COL_MIN, INNINGS_MAX_WIDTH // n))
        for c in range(1, n + 1):
            col = FIRST_INNING_COL + c - 1
            header.resizeSection(col, width)
            self.setItemDelegateForColumn(col, self._diamond_delegate)
            if self.team.is_continuation(c):
                inning = self.team.inning_of(c)
                self.horizontalHeaderItem(col).setToolTip(
                    f"Sigue la {inning}ª entrada: el orden al bat dio la vuelta "
                    f"({self.team.column_round(c)}ª vuelta)")

    def rebuild(self) -> None:
        """Reconstruye las filas a partir del modelo (tras mover/agregar/quitar)."""
        self._sync_columns()
        self.clearSpans()
        self.clearContents()
        self._inning_combos: list[tuple[Batter, QComboBox]] = []
        rows = self._rows()
        self.setRowCount(len(rows) + 2)  # + Totales + LOB
        labels = []
        for row, (slot_idx, sub_idx, batter) in enumerate(rows):
            self._build_row(row, slot_idx, sub_idx, batter)
            labels.append(str(slot_idx + 1) if sub_idx == 0 else "")
        self.setVerticalHeaderLabels(labels + ["", ""])
        self._build_summary_rows(len(rows))
        self.refresh()

    def _build_row(self, row: int, slot_idx: int, sub_idx: int, batter: Batter) -> None:
        is_sub = sub_idx > 0
        batter.name = cap_name(batter.name)  # partidos guardados en mayúsculas
        name = QLineEdit(batter.name)
        name.setPlaceholderText(i18n.tr("Sustituto") if is_sub
                                else f"{i18n.tr('Bateador')} {slot_idx + 1}")
        name.textChanged.connect(lambda text, b=batter: self._on_name_changed(b, text))
        # Se capitaliza al salir del campo (o con Enter), no mientras se escribe.
        name.editingFinished.connect(
            lambda n=name: n.text() != cap_name(n.text()) and n.setText(cap_name(n.text())))
        # Si el nombre no cabe, se ve su inicio (no el final) fuera de edición.
        name.setCursorPosition(0)
        name.editingFinished.connect(lambda n=name: n.setCursorPosition(0))
        # Celda: [└] nombre [entrada del cambio] · botón Game Stats del jugador.
        cell = QWidget(objectName="subCell")
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(6 if is_sub else 0, 0, 2, 0)
        layout.setSpacing(4)
        if is_sub:
            layout.addWidget(QLabel(SUB_PREFIX, objectName="subArrow"))
        if not is_sub:  # el titular llena el alto de la fila (como antes, sin botón)
            name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(name, 1)
        if is_sub:
            combo = self._inning_combo(batter)
            self._inning_combos.append((batter, combo))
            layout.addWidget(combo)
        stats = QPushButton(objectName="rowStatsButton")
        stats.setIcon(make_icon("stats", "#ffffff"))
        stats.setIconSize(QSize(12, 12))
        stats.setFixedSize(22, 22)
        stats.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        stats.setToolTip(f"{GAME_STATS_TEXT}: foto y estadísticas del jugador en el partido")
        stats.clicked.connect(lambda _=False, b=batter: self.stats_requested.emit(b))
        layout.addWidget(stats)
        # Después de agregarlo a la celda: sin padre, setVisible(True) lo abriría
        # un instante como ventana propia (parpadeo al abrir la app).
        stats.setVisible(not self.slim)  # en la vista compacta no se muestra
        self.setCellWidget(row, COL_NAME, cell)

        pos = QComboBox()
        pos.addItems([""] + POSITIONS)
        pos.setCurrentText(batter.position)
        pos.currentTextChanged.connect(lambda text, b=batter: self._on_position_changed(b, text))
        self.setCellWidget(row, COL_POS, pos)
        if self.roster:
            self._attach_roster(name, pos, batter)

        for i in range(self.team.n_columns):
            item = QTableWidgetItem()
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.setItem(row, FIRST_INNING_COL + i, item)
        for i in range(len(STATS)):
            self.setItem(row, FIRST_STAT_COL + i, self._label_item())

    # ------------------------------------------------------------------ roster
    def set_roster(self, players: list[RosterPlayer]) -> None:
        """Jugadores que se ofrecen al escribir el nombre de un bateador."""
        self.roster = list(players)
        self.rebuild()

    def in_lineup(self, player: RosterPlayer, except_batter: Batter | None = None) -> Batter | None:
        """Bateador del lineup (titular o sustituto) que ya es ``player``, sin
        contar a ``except_batter``. Se reconoce por su id del servidor o, si se
        capturó a mano, por el nombre."""
        wanted = cap_name(player.name).casefold()
        for b in self.team.batters():
            if b is except_batter:
                continue
            if b.player_id == player.player_id or (
                    b.player_id is None and wanted and cap_name(b.name).casefold() == wanted):
                return b
        return None

    def available_roster(self, batter: Batter) -> list[RosterPlayer]:
        """Jugadores del roster que ``batter`` puede ser: los que no están ya en
        el lineup (él mismo sí cuenta como disponible)."""
        return [p for p in self.roster if self.in_lineup(p, batter) is None]

    def _attach_roster(self, name: QLineEdit, pos: QComboBox, batter: Batter) -> None:
        """Autocompletado con el roster: al escoger un jugador se ponen su
        nombre, su posición (si el turno no tenía) y su id del servidor.
        No se ofrecen (ni se aceptan) los jugadores que ya están en el lineup."""
        model = name_model([], name)
        completer = NameCompleter(model, name)
        name.setCompleter(completer)
        name.setToolTip("Escribe para buscar en el roster del equipo")

        def refresh() -> None:  # el lineup cambia al capturar los otros turnos
            set_labels(model, [p.label() for p in self.available_roster(batter)])

        refresh()
        name.installEventFilter(_FocusRefresh(name, refresh))

        def reject(player: RosterPlayer, holder: Batter) -> None:
            slot = self.slot_of(holder)
            where = f"en el turno {slot + 1}" if slot is not None else "en el lineup"
            name.setText("")
            batter.player_id = None
            QToolTip.showText(name.mapToGlobal(name.rect().bottomLeft()),
                              f"{cap_name(player.name)} ya está {where}.", name)

        def chosen(label: str) -> None:
            player = next((p for p in self.roster if p.label() == label), None)
            if player is None or not isValid(name):
                return
            holder = self.in_lineup(player, batter)
            if holder is not None:
                reject(player, holder)
                return
            # QCompleter escribe la etiqueta completa: se cambia por el nombre.
            name.setText(cap_name(player.name))
            name.setCursorPosition(0)
            batter.player_id = player.player_id
            if player.position in POSITIONS and not batter.position:
                pos.setCurrentText(player.position)
            self.data_changed.emit()
            refresh()

        def typed() -> None:
            """Escribir a mano el nombre de un jugador del roster que ya está
            en el lineup tampoco se permite."""
            text = cap_name(name.text()).casefold()
            if not text or not isValid(name):
                return
            for player in self.roster:
                if cap_name(player.name).casefold() == text:
                    holder = self.in_lineup(player, batter)
                    if holder is not None:
                        reject(player, holder)
                    return

        completer.activated[str].connect(lambda label: QTimer.singleShot(0, lambda: chosen(label)))
        name.editingFinished.connect(typed)

    def _roster_player(self, player_id: int | None) -> RosterPlayer | None:
        return next((p for p in self.roster if p.player_id == player_id), None)

    def _inning_combo(self, batter: Batter) -> QComboBox:
        """Selector de la entrada en que se hizo el cambio."""
        combo = QComboBox(objectName="inningCombo")
        combo.setToolTip("Entrada en que entró el sustituto")
        combo.addItem("", None)
        for column in range(1, self.team.n_columns + 1):  # "6 (2)": vuelta al orden
            combo.addItem(self.team.column_label(column), column)
        combo.setCurrentIndex(max(combo.findData(batter.entered_inning), 0))
        combo.currentIndexChanged.connect(
            lambda _, c=combo, b=batter: self._on_entered_changed(b, c.currentData())
        )
        combo.setFixedWidth(44)
        return combo

    def _build_summary_rows(self, first: int) -> None:
        bold = QFont()
        bold.setBold(True)
        for row, caption in ((first, i18n.tr("Totales")), (first + 1, i18n.code("LOB"))):
            for col in range(self.columnCount()):
                item = QTableWidgetItem()
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setFont(bold)
                self.setItem(row, col, item)
            self.item(row, COL_NAME).setText(caption)
        self.setSpan(first + 1, FIRST_STAT_COL, 1, len(STATS))
        self.setRowHeight(first, SUMMARY_ROW_HEIGHT)
        self.setRowHeight(first + 1, SUMMARY_ROW_HEIGHT)

    @staticmethod
    def _label_item() -> QTableWidgetItem:
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return item

    def _fit_width(self) -> None:
        """Ancho fijo = suma de columnas, sin espacio vacío a la derecha."""
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        # Números de fila: su sizeHint se queda corto frente al ancho real con el
        # estilo (19 vs 24 px), y la barra tapaba la última columna.
        vheader = self.verticalHeader()
        width = (
            max(vheader.sizeHint().width(), vheader.width())
            + self.horizontalHeader().length()
            + self.verticalScrollBar().sizeHint().width()
            + 2 * self.frameWidth()
            + 8  # holgura para que la barra no se encime
        )
        self.setFixedWidth(width)

    # ------------------------------------------------------------------ Slim
    def current_inning(self) -> int:
        """Entrada que se está capturando (la del turno activo)."""
        cur = self.current()
        if cur is not None:
            return cur[2]
        started = [s.column for s in self.states if s.started]
        return max(started, default=1)

    def last_inning(self) -> int:
        """Última columna jugada o en juego (hasta ahí llega ▶)."""
        started = [s.column for s in self.states if s.started]
        return max([self.current_inning(), *started])

    def set_slim(self, slim: bool) -> None:
        """Slim: oculta las columnas de entradas menos la que está en juego."""
        self.slim = slim
        self.view_inning = self.current_inning()
        self._apply_slim()

    def show_inning(self, inning: int) -> None:
        """En Slim, muestra otra entrada (solo las ya jugadas)."""
        self.view_inning = inning
        self._apply_slim()

    def _apply_slim(self) -> None:
        self.view_inning = min(max(self.view_inning, 1), self.last_inning())
        for i in range(self.team.n_columns):
            self.setColumnHidden(FIRST_INNING_COL + i, self.slim and i + 1 != self.view_inning)
        self.setColumnHidden(COL_POS, self.slim)  # vista compacta: sin la columna Pos
        # Vista compacta: sin los botones de Game Stats (y Jugador sin su espacio).
        for btn in self.viewport().findChildren(QPushButton, "rowStatsButton"):
            btn.setVisible(not self.slim)
        self.horizontalHeader().resizeSection(
            COL_NAME, SLIM_NAME_COL_WIDTH if self.slim else NAME_COL_WIDTH)
        self._fit_width()
        self.slim_changed.emit()

    # -------------------------------------------------------------- refresco
    def refresh(self) -> None:
        """Recalcula entradas, casillas y estadísticas a partir de las jugadas."""
        self.states = self._compute_states()
        if self._fix_continuations():
            self.rebuild()  # cambió el número de columnas (vuelve a llamar a refresh)
            if self.slim:
                self._apply_slim()
            return
        rows = self._rows()
        lines = []
        for row, (slot_idx, _, batter) in enumerate(rows):
            for i in range(self.team.n_columns):
                self._paint_cell(self.item(row, FIRST_INNING_COL + i), batter, slot_idx, i + 1)
            line = batter_line(batter, self.states, self.team)
            lines.append(line)
            for i, (_, attr) in enumerate(STATS):
                self.item(row, FIRST_STAT_COL + i).setText(stat_text(line, attr))

        totals_row, lob_row = len(rows), len(rows) + 1
        totals = team_totals(lines)
        for i, state in enumerate(self.states):
            text = "X" if state.not_needed else str(state.runs) if state.started else ""
            self.item(totals_row, FIRST_INNING_COL + i).setText(text)
            self.item(lob_row, FIRST_INNING_COL + i).setText(str(state.lob) if state.closes else "")
        for i, (_, attr) in enumerate(STATS):
            self.item(totals_row, FIRST_STAT_COL + i).setText(stat_text(totals, attr))
        self.item(lob_row, FIRST_STAT_COL).setText(
            f"{sum(s.lob for s in self.states)} en el juego"
        )
        self._sync_inning_combos()
        self._apply_selection()
        inning = self.current_inning()
        if inning != self._followed:  # cambió la entrada en juego: Slim la sigue
            self._followed = inning
            if self.slim:
                self.view_inning = inning
                self._apply_slim()

    def _compute_states(self) -> list[InningState]:
        states = compute_innings(self.team)
        final = self.final_inning() if self.final_inning is not None else None
        if self.rival_states is not None:
            mark_game_over(self.rival_states(), states, final)
        if final is not None:
            mark_finished(states, final)
        return states

    def innings_changed(self) -> None:
        """Se agregó o quitó un extra inning (ya aplicado en ``team``): rehace
        las columnas. Lo quitado no se puede deshacer."""
        if self._current is not None and self._current[1] > self.team.n_columns:
            self._current = None
        if self._plays_snapshot[-1][2][-1] > self.team.innings:
            self._undo.clear()
            self._redo.clear()
        self._plays_snapshot = self._snapshot_plays()
        self.rebuild()
        self._apply_slim()

    def _fix_continuations(self) -> bool:
        """Vuelta al orden: si en una entrada batearon los 9 sin 3 outs, agrega
        la columna donde sigue la entrada; quita las que quedaron vacías y ya
        no hacen falta (p. ej. al corregir una jugada). True si cambió algo."""
        changed = False
        for column in unused_continuations(self.team, self.states):
            self._move_current(column, -1)
            self.team.remove_column(column)
            changed = True
        if changed:
            self.states = self._compute_states()
        column = missing_continuation(self.states)
        while column is not None:
            self._move_current(column + 1, +1)
            self.team.insert_column(column)
            self.states = self._compute_states()
            changed = True
            column = missing_continuation(self.states)
        if changed:
            self._plays_snapshot = self._snapshot_plays()
            self._fit_width()
        return changed

    def _move_current(self, start: int, delta: int) -> None:
        """La casilla activa sigue a su columna al agregar / quitar columnas."""
        if self._current is not None and self._current[1] >= start:
            batter, column = self._current
            self._current = (batter, max(column + delta, 1))

    def _sync_inning_combos(self) -> None:
        """Entrada del cambio de cada sustituto (cambia sola al asignar un
        corredor emergente o al deshacer)."""
        for batter, combo in getattr(self, "_inning_combos", []):
            if not isValid(combo):
                continue
            index = max(combo.findData(batter.entered_inning), 0)
            if combo.currentIndex() != index:
                combo.blockSignals(True)
                combo.setCurrentIndex(index)
                combo.blockSignals(False)

    def _paint_cell(self, item: QTableWidgetItem, batter: Batter, slot: int, inning: int) -> None:
        state = cell_state(self.team, self.states, batter, slot, inning)
        text, style, diamond, detail = "", state, None, ""
        is_runner = state == CELL_PINCH_RUN
        play = (pinch_run_play(self.team, batter, slot, inning) if is_runner
                else batter.plays.get(inning))
        runner = (self.team.pinch_runner_of(slot, play)
                  if state == CELL_PLAYED and play is not None else None)
        if runner is not None:
            # Bateador con corredor emergente: su jugada y el corrido hasta la
            # base donde entró el corredor; sin carrera ni LOB (son del corredor).
            text = play.label() + (str(play.rbi).translate(SUPERSCRIPT) if play.rbi else "")
            steals = play.batter_steals()
            diamond = DiamondInfo(play.pinch_base, False, False, False, frozenset(steals))
            extra = ["SB" + "·".join(STEAL_SHORT[b] for b in sorted(steals))] if steals else []
            extra.append(PINCH_MARK)
            text = f"{text}\n{' '.join(extra)}"
            style = "hit" if play.is_hit else "on_base"
            detail = (f"Corredor emergente: {runner.name or 'Sustituto'} "
                      f"(entró en {BASE_NAMES[play.pinch_base]})")
        elif state in (CELL_PLAYED, CELL_PINCH_RUN):
            if is_runner:
                # Corredor emergente: sin turno al bat; su corrido desde la base
                # donde entró (lo que pasó después: robos, carrera, out, LOB).
                text = PINCH_MARK
                steals = play.runner_steals()
                start = play.pinch_base
            else:
                text = play.label() + (str(play.rbi).translate(SUPERSCRIPT) if play.rbi else "")
                steals = play.stolen_bases
                start = 0
            stranded = play.on_base and self.states[inning - 1].complete
            # Out del bateador: no hubo avance de bases, solo se muestra la jugada.
            diamond = None if play.batter_out else DiamondInfo(
                play.reached, play.scored, play.out_on_base or play.dp_out, stranded,
                frozenset(steals), start
            )
            extra = []  # segunda línea de la casilla: robos y LOB
            if steals:
                extra.append("SB" + "·".join(STEAL_SHORT[b] for b in sorted(steals)))
            if play.dp_out:
                dp = play.dp_label(self.states[inning - 1].dp_outs.get(slot))
                extra.append(dp)
                kind = "doble play" if play.dp_out_in == "DP" else "bola ocupada"
                style, detail = "out_on_base", f"Out en {kind} ({dp})"
            elif play.pickoff_label():
                extra.append(play.pickoff_label())
                style, detail = "out_on_base", f"Out por revire ({play.pickoff_label()})"
            elif play.tag_out_label():
                extra.append(play.tag_out_label())
                style, detail = "out_on_base", f"Out en pisa y corre ({play.tag_out_notation})"
            elif play.out_on_base:
                style, detail = "out_on_base", "Out en base"
            elif play.scored:
                style, detail = "scored", "Anotó"
            elif stranded:
                extra.append("LOB")
                style, detail = "on_base", "Quedó en base (LOB)"
            elif play.on_base:
                style, detail = "on_base", f"En {BASE_NAMES[play.reached]}"
            else:
                style, detail = "out", "Out"
                runner_slot = play.dp_runner if play.result == "DP" else None
                if runner_slot in self.states[inning - 1].dp_outs:
                    who = self.team.runner_name(runner_slot, inning)
                    detail = f"Doble play: también fue out {who}"
            if play.is_hit and style == "on_base" and not is_runner:
                style = "hit"
            if extra:
                text = f"{text}\n{' '.join(extra)}"
            if steals:
                names = ", ".join(STEAL_NAMES[b] for b in sorted(steals))
                detail = f"{detail} · {names}"
            if is_runner:
                hitter = self.team.active_batter(slot, inning)
                detail = (f"Corredor emergente por {hitter.name or f'Bateador {slot + 1}'} "
                          f"(entró en {BASE_NAMES[play.pinch_base]}) · {detail}")
        elif state == CELL_NEXT_INNING:
            text = f"→ {i18n.inning(self.states[inning - 1].inning + 1)}"

        is_current = self._is_current(batter, inning)
        if is_current:
            style = "current"
        bg, fg = COLORS[style]
        item.setText(i18n.play_text(text))
        if style in HATCHED:
            # Rayado diagonal: casilla que no se usa.
            item.setBackground(QBrush(QColor("#2f3843"), Qt.BrushStyle.BDiagPattern))
        else:
            item.setBackground(QBrush(QColor(bg)))
        item.setForeground(QBrush(QColor(fg)))
        # Captura libre: solo se bloquea si el jugador no estaba en el juego.
        # Tampoco las de la baja de la 9ª si el local ganó sin batearla.
        enabled = state not in (CELL_INACTIVE, CELL_NOT_NEEDED)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled if enabled else Qt.ItemFlag.NoItemFlags)
        tips = {
            CELL_NEXT_INNING: f"Se terminó la entrada; abre la entrada {self.states[inning - 1].inning + 1}",
            CELL_SKIPPED: "Se terminó la entrada antes de su turno",
            CELL_INACTIVE: "No estaba en el juego en esta entrada",
            CELL_NOT_NEEDED: UNPLAYED_TIP if self.states[inning - 1].unplayed else GAME_OVER_TIP,
        }
        item.setToolTip(tips.get(state, detail))
        item.setData(DIAMOND_ROLE, diamond)
        item.setData(CURRENT_ROLE, is_current)

    def _is_current(self, batter: Batter, inning: int) -> bool:
        return self._current is not None and self._current[0] is batter and self._current[1] == inning

    def line(self) -> TeamLine:
        return TeamLine(
            runs_by_inning=runs_by_inning(self.states),
            innings_text=inning_texts(self.states),
            runs=sum(s.runs for s in self.states),
            hits=sum(s.hits for s in self.states),
            lob=sum(s.lob for s in self.states),
        )

    def totals(self) -> BatterLine:
        return team_totals([batter_line(b, self.states, self.team) for b in self.team.batters()])

    # ------------------------------------------------------- casilla actual
    def slot_of(self, batter: Batter) -> int | None:
        for slot_idx, slot in enumerate(self.team.lineup):
            if any(b is batter for b in slot):
                return slot_idx
        return None

    def current(self) -> tuple[Batter, int, int] | None:
        """(bateador, turno, entrada) de la casilla activa."""
        if self._current is None:
            return None
        batter, inning = self._current
        slot = self.slot_of(batter)
        return None if slot is None else (batter, slot, inning)

    def set_current(self, batter: Batter, inning: int) -> None:
        self._current = (batter, inning)
        self._selected = batter
        self.refresh()
        self.selection_changed.emit()
        self.current_changed.emit()
        row = next(r for r, (_, _, b) in enumerate(self._rows()) if b is batter)
        self.scrollToItem(self.item(row, FIRST_INNING_COL + inning - 1))

    def capture_lock(self) -> str:
        """Captura libre: solo se bloquea la baja de la 9ª cuando el local ganó
        sin batearla y las entradas que no se jugaron de un partido terminado (antes se esperaba a que terminara la media entrada del
        otro equipo). "" = se puede capturar."""
        cur = self.current()
        if cur is None or not self.states[cur[2] - 1].blocked:
            return ""
        return UNPLAYED_TIP if self.states[cur[2] - 1].unplayed else GAME_OVER_TIP

    def current_pending(self) -> bool:
        """La casilla activa se puede capturar pero aún no tiene jugada válida."""
        cur = self.current()
        if cur is None:
            return False
        batter, slot, inning = cur
        return cell_state(self.team, self.states, batter, slot, inning) == CELL_EMPTY

    def go(self, delta: int) -> None:
        """Mueve la casilla activa al bateador siguiente (+1) o anterior (-1)."""
        if not self.can_go(delta):
            return
        _, slot, inning = self.current()
        slot, inning = (next_cell if delta > 0 else previous_cell)(self.states, slot, inning)
        self.set_current(self.team.active_batter(slot, inning), inning)

    def can_go(self, delta: int) -> bool:
        cur = self.current()
        if cur is None:
            return False
        _, slot, inning = cur
        return (next_cell if delta > 0 else previous_cell)(self.states, slot, inning) is not None

    def _on_cell_clicked(self, row: int, col: int) -> None:
        rows = self._rows()
        if row >= len(rows):
            return
        batter = rows[row][2]
        inning = col - FIRST_INNING_COL + 1
        if 1 <= inning <= self.team.n_columns and self.item(row, col).flags() & Qt.ItemFlag.ItemIsEnabled:
            slot = rows[row][0]
            if pinch_run_play(self.team, batter, slot, inning) is not None:
                # Corredor emergente: su corrido se captura en la jugada del bateador.
                batter = self.team.active_batter(slot, inning)
            if self._is_current(batter, inning):
                return
            self.set_current(batter, inning)
        else:
            self.select_batter(batter)

    # ------------------------------------------------------------- selección
    def selected_position(self) -> tuple[int, int] | None:
        """(turno, índice dentro del turno) del registro seleccionado; 0 = titular."""
        for slot_idx, slot in enumerate(self.team.lineup):
            for sub_idx, batter in enumerate(slot):
                if batter is self._selected:
                    return slot_idx, sub_idx
        return None

    def selected_batter(self) -> Batter | None:
        return self._selected if self.selected_position() else None

    def select_batter(self, batter: Batter | None) -> None:
        if batter is self._selected:
            return
        self._selected = batter
        self._apply_selection()
        self.selection_changed.emit()

    def _select_row(self, row: int) -> None:
        rows = self._rows()
        if 0 <= row < len(rows):
            self.select_batter(rows[row][2])

    def _apply_selection(self) -> None:
        self.clearSelection()
        for row, (_, _, batter) in enumerate(self._rows()):
            if batter is self._selected:
                self.selectRow(row)
                return

    def _on_focus_changed(self, _old: QWidget | None, new: QWidget | None) -> None:
        """Al hacer clic en el nombre o la posición, esa fila queda seleccionada."""
        if new is None or not isValid(self):
            return
        viewport = self.viewport()
        widget = new
        while widget is not None and widget.parentWidget() is not viewport:
            widget = widget.parentWidget()
        if widget is not None:
            self._select_row(self.indexAt(widget.geometry().center()).row())

    # -------------------------------------------------------------- acciones
    def can_move(self, delta: int) -> bool:
        pos = self.selected_position()
        if pos is None:
            return False
        slot_idx, sub_idx = pos
        if sub_idx == 0:
            return 0 <= slot_idx + delta < len(self.team.lineup)
        return 1 <= sub_idx + delta < len(self.team.lineup[slot_idx])

    def can_remove(self) -> bool:
        pos = self.selected_position()
        return pos is not None and pos[1] > 0  # los titulares no se quitan

    def move_selected(self, delta: int) -> None:
        if not self.can_move(delta):
            return
        slot_idx, sub_idx = self.selected_position()
        if sub_idx == 0:
            seq, i = self.team.lineup, slot_idx
        else:
            seq, i = self.team.lineup[slot_idx], sub_idx
            # El corredor emergente se guarda por su lugar dentro del turno.
            self.team.reindex_pinch_runners(slot_idx, {i: i + delta, i + delta: i})
        seq[i], seq[i + delta] = seq[i + delta], seq[i]
        self._structure_changed()

    def add_sub_to_selected(self) -> None:
        pos = self.selected_position()
        if pos is None:
            return
        slot_idx, sub_idx = pos
        new = Batter()
        self.team.lineup[slot_idx].insert(sub_idx + 1, new)
        self._selected = new
        self._structure_changed()

    def remove_selected(self) -> None:
        if not self.can_remove():
            return
        slot_idx, sub_idx = self.selected_position()
        self.team.reindex_pinch_runners(slot_idx, {
            i: (None if i == sub_idx else i - 1)
            for i in range(sub_idx, len(self.team.lineup[slot_idx]))
        })
        removed = self.team.lineup[slot_idx].pop(sub_idx)
        if self._current and self._current[0] is removed:
            self._current = None
        self._selected = self.team.lineup[slot_idx][sub_idx - 1]
        self._structure_changed()

    def _structure_changed(self) -> None:
        # Se difiere para no destruir widgets mientras procesan un evento.
        QTimer.singleShot(0, self._rebuild_and_notify)

    def _rebuild_and_notify(self) -> None:
        self.rebuild()
        self.stats_changed.emit()
        self.selection_changed.emit()
        self.current_changed.emit()

    # ------------------------------------------------------------- edición
    def play_changed(self, merge: bool = False) -> None:
        """La jugada de la casilla activa cambió. ``merge``: el cambio es
        automático y se deshace junto con el anterior (no es un paso propio)."""
        self._sync_pinch_runners()
        snapshot = self._snapshot_plays()
        if snapshot != self._plays_snapshot:
            if not merge or not self._undo:
                self._undo.append((self._plays_snapshot, self._current))
                del self._undo[:-UNDO_LIMIT]
            self._redo.clear()  # un cambio nuevo descarta lo que se podía rehacer
            self._plays_snapshot = snapshot
        self.refresh()
        self.stats_changed.emit()
        self.current_changed.emit()

    def _sync_pinch_runners(self) -> None:
        """Corredores emergentes: la base no pasa de donde llegó el bateador (sin
        embasarse no hay corredor) y la entrada del cambio del sustituto sigue
        a la jugada: entra en esa entrada al asignarlo y se quita al quitarlo."""
        old = {id(b): plays for b, _, plays in self._plays_snapshot if b is not None}
        for slot in self.team.lineup:
            for batter in slot:
                for inning, play in batter.plays.items():
                    if not play.is_set:
                        play.set_pinch_runner(None)
                    else:
                        play.fix_pinch_runner()
                    before = old.get(id(batter), {}).get(inning, {}).get("pinch_runner")
                    now = play.pinch_runner
                    if before == now:
                        continue
                    if before is not None and before < len(slot):
                        sub = slot[before]
                        if sub.entered_inning == inning:
                            sub.entered_inning = None
                    if now is not None and now < len(slot):
                        slot[now].entered_inning = inning

    # ----------------------------------------------------------- deshacer
    def _snapshot_plays(self) -> list:
        """Jugadas (y entrada del cambio de cada jugador, que sigue al corredor
        emergente) para deshacer / rehacer."""
        return [
            (batter, batter.entered_inning,
             {i: play_to_dict(p) for i, p in batter.plays.items() if p.is_set})
            for batter in self.team.batters()
        ] + [(None, None, list(self.team.columns))]  # columnas (vuelta al orden)

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        """Regresa las jugadas a como estaban antes del último cambio."""
        if self._undo:
            snapshot, current = self._undo.pop()
            self._redo.append((self._plays_snapshot, current))
            self._restore(snapshot, current)

    def redo(self) -> None:
        """Vuelve a aplicar el último cambio deshecho."""
        if self._redo:
            snapshot, current = self._redo.pop()
            self._undo.append((self._plays_snapshot, current))
            self._restore(snapshot, current)

    def _restore(self, snapshot: list, current: tuple[Batter, int] | None) -> None:
        saved = {id(b): (entered, plays) for b, entered, plays in snapshot if b is not None}
        columns = next((c for b, _, c in snapshot if b is None), None)
        if columns is not None:  # los extra innings no se deshacen: los tienen los dos equipos
            columns = columns + list(range(columns[-1] + 1, self.team.innings + 1))
        columns_changed = columns is not None and columns != self.team.columns
        if columns_changed:
            self.team.columns = list(columns)
        for batter in self.team.batters():
            entered, plays = saved.get(id(batter), (batter.entered_inning, {}))
            batter.entered_inning = entered
            batter.plays = {i: play_from_dict(d) for i, d in plays.items()}
        self._plays_snapshot = self._snapshot_plays()
        if columns_changed:
            self.rebuild()
            self._fit_width()
            if self.slim:
                self._apply_slim()
        if current is not None and self.slot_of(current[0]) is not None:
            self.set_current(*current)  # vuelve a la casilla donde se hizo el cambio
        else:
            self.refresh()
            self.current_changed.emit()
        self.stats_changed.emit()

    def can_clear(self) -> bool:
        """Se puede limpiar cualquier casilla con jugada (captura libre)."""
        cur = self.current()
        if cur is None:
            return False
        play = cur[0].plays.get(cur[2])
        return play is not None and play.is_set

    def _on_position_changed(self, batter: Batter, text: str) -> None:
        batter.position = text
        self.data_changed.emit()

    def apply_count(self, result: str) -> None:
        """Se completó la cuenta del turno activo: "BB" (4 bolas) o "K" (3 strikes)."""
        cur = self.current()
        if cur is None or self.capture_lock():
            return
        batter, slot, inning = cur
        if result == "BB":
            apply_walk(self.team, self.states, slot, inning)
        else:
            batter.play(inning).set_result("K")
        self.play_changed()
        # Pasa solo al siguiente bateador (o a quien abre la siguiente entrada
        # si fue el 3er out); en el último out del juego se queda donde está.
        self.go(+1)

    def _on_name_changed(self, batter: Batter, text: str) -> None:
        batter.name = text  # se capitaliza al salir del campo (editingFinished)
        # Si se escribe otro nombre, ya no es el jugador del roster.
        player = self._roster_player(batter.player_id)
        if batter.player_id is not None and (
                player is None or cap_name(player.name).casefold() != cap_name(text).casefold()):
            if player is not None or self.roster:
                batter.player_id = None
        self.data_changed.emit()
        if batter is self._selected:
            self.selection_changed.emit()
        if self._current and self._current[0] is batter:
            self.current_changed.emit()

    def _on_entered_changed(self, batter: Batter, inning: int | None) -> None:
        batter.entered_inning = inning
        QTimer.singleShot(0, self.play_changed)


PLAY_GAP = 12  # px mínimos entre − Extra y los botones de la jugada


class LineupPanel(QWidget):
    """Captura de jugada + barra de acciones + scorecard del lineup."""

    # Extra innings: van en los dos equipos, así que los aplica la ventana principal.
    add_inning_requested = Signal()
    remove_inning_requested = Signal()

    def __init__(self, team: TeamGame, embed_editor: bool = True,
                 parent: QWidget | None = None):
        """``embed_editor=False``: el panel de captura (``self.editor``) no se
        coloca aquí; quien crea el panel lo pone donde quiera."""
        super().__init__(parent)
        self.table = LineupTable(team)
        self.editor = PlayEditor()

        # Solo icono (el texto va en el tooltip).
        self.up_button = self._button("up", "Subir el registro seleccionado")
        self.down_button = self._button("down", "Bajar el registro seleccionado")
        self.add_button = self._button("swap", "Agregar un sustituto en este turno (entra / sale)")
        self.remove_button = self._button("remove", "Quitar el sustituto seleccionado", REMOVE_COLOR)
        self.remove_button.setObjectName("removeSubButton")
        self.add_inning_button = self._extra_button("+ Extra", self.add_inning_requested)
        self.remove_inning_button = self._extra_button("− Extra", self.remove_inning_requested)
        # Vista compacta: solo la entrada en juego en el scorecard; ◀ ▶ entre las jugadas.
        # Solo icono: el de la vista a la que se cambia (→|← compacta, ←|→ completa).
        self.slim_button = self._button("compact", COMPACT_TIP)
        self.slim_button.setCheckable(True)
        self.slim_button.toggled.connect(self.table.set_slim)
        self.slim_button.toggled.connect(self._refresh_slim_button)
        # Con todas las entradas a la vista el scorecard es ancho: el panel de
        # captura va en columna (angosto); en la vista compacta, en renglones.
        # Fuera del panel (columna izquierda de la principal) siempre va en columna.
        self.editor.set_tall(True)
        if embed_editor:
            self.slim_button.toggled.connect(lambda on: self.editor.set_tall(not on))
        # Game Stats: cada registro del lineup tiene su botón; abre la ventana
        # con la foto y las estadísticas de ese jugador en el partido.
        self.stats_window: PlayerStatsWindow | None = None
        self.stats_batter: Batter | None = None  # jugador que muestra la ventana
        # Vista Temporada: bateo del torneo por jugador (lo consulta la ventana
        # principal en eljuegoperfecto.com) y un aviso mientras no hay datos.
        self.season: dict = {}
        self.season_note = "Inicia sesión y elige un partido de eljuegoperfecto.com para ver la temporada."
        self.season_requested: Callable[[], None] | None = None
        self.table.stats_requested.connect(self.show_stats_window)
        self.prev_inning_button = self._button("left", "Entrada anterior")
        self.next_inning_button = self._button("right", "Entrada siguiente")
        self.prev_inning_button.clicked.connect(
            lambda: self.table.show_inning(self.table.view_inning - 1))
        self.next_inning_button.clicked.connect(
            lambda: self.table.show_inning(self.table.view_inning + 1))
        self.up_button.clicked.connect(lambda: self.table.move_selected(-1))
        self.down_button.clicked.connect(lambda: self.table.move_selected(+1))
        self.add_button.clicked.connect(self.table.add_sub_to_selected)
        self.remove_button.clicked.connect(self.table.remove_selected)

        # Barra: Vista compacta · Subir · Bajar · Sustituto (entra/sale) · Quitar ·
        # + Extra · − Extra (innings) y,
        # encima de la captura, Anterior · Siguiente · Limpiar · Deshacer · Rehacer.
        # Los botones de la jugada y ◀ ▶ van en sus propios widgets.
        self.embed_editor = embed_editor
        ed = self.editor
        self.play_buttons = QWidget(objectName="notationPage")
        play_row = QHBoxLayout(self.play_buttons)
        play_row.setContentsMargins(0, 0, 0, 0)
        play_row.setSpacing(6)
        for btn in (ed.prev_button, ed.next_button, ed.clear_button, ed.undo_button,
                    ed.redo_button):
            play_row.addWidget(btn)
        self.inning_nav = QWidget(objectName="notationPage")
        nav_row = QHBoxLayout(self.inning_nav)
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.setSpacing(4)
        nav_row.addWidget(self.prev_inning_button)
        nav_row.addWidget(self.next_inning_button)
        bar = QHBoxLayout()
        self._bar = bar
        bar.setContentsMargins(4, 6, 4, 2)
        bar.setSpacing(6)
        bar.addWidget(self.slim_button)
        bar.addSpacing(12)
        for btn in (self.up_button, self.down_button, self.add_button, self.remove_button,
                    self.add_inning_button, self.remove_inning_button):
            bar.addWidget(btn)
        # Hueco que deja los botones de la jugada justo encima de la captura
        # (_align_play_buttons); sin la captura junto a la tabla queda en 12 px.
        self._play_gap = QSpacerItem(PLAY_GAP, 0, QSizePolicy.Policy.Fixed,
                                     QSizePolicy.Policy.Minimum)
        bar.addItem(self._play_gap)
        bar.addWidget(self.play_buttons)
        bar.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        # Cuenta, debajo de Limpiar, en una sola fila: Bolas · Strikes · Outs y
        # el aviso de la espera.
        self.count_bar = QWidget(objectName="notationPage")
        count_row = QHBoxLayout(self.count_bar)
        count_row.setContentsMargins(4, 2, 4, 2)
        count_row.setSpacing(0)
        count_row.addWidget(ed.balls_count)
        count_row.addSpacing(14)
        count_row.addWidget(ed.strikes_count)
        count_row.addSpacing(14)
        # ◀ ▶ entre entradas (solo en vista compacta): después de los strikes.
        count_row.addWidget(self.inning_nav)
        self._nav_gap = QSpacerItem(0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        count_row.addItem(self._nav_gap)
        count_row.addWidget(ed.outs_display)
        count_row.addSpacing(12)
        count_row.addWidget(ed.count_status)
        count_row.addStretch(1)
        self._count_slot = QVBoxLayout()
        self._count_slot.setContentsMargins(0, 0, 0, 0)
        self._count_slot.addWidget(self.count_bar)
        layout.addLayout(self._count_slot)
        # Fila de avisos (y de ◀ ▶ en la vista compacta, que flotan aquí).
        turn_row = QHBoxLayout()
        turn_row.setContentsMargins(6, 0, 4, 0)
        ed.title.setContentsMargins(0, 2, 0, 6)  # margen solo cuando hay aviso
        turn_row.setSpacing(0)
        # La etiqueta del editor solo muestra avisos ("🔒 Batea ...", "Haz clic ..."), partidos en líneas
        # para no imponer el ancho de la ventana en la vista compacta.
        ed.title.setWordWrap(True)
        turn_row.addWidget(ed.title, 1)
        layout.addLayout(turn_row)
        # Fila con 2 columnas: lineup / scorecard · captura de la jugada del turno.
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        body.addWidget(self.table)
        self._body = body
        if embed_editor:
            body.addWidget(self.editor, 1, Qt.AlignmentFlag.AlignTop)
        else:
            body.addStretch(1)
        layout.addLayout(body, 1)

        self.table.selection_changed.connect(self._refresh_bar)
        self.table.current_changed.connect(self._refresh_editor)
        self.editor.changed.connect(self.table.play_changed)
        self.editor.navigate.connect(self.table.go)
        self.editor.count_complete.connect(self.table.apply_count)
        self.editor.dp_out_toggled.connect(self._on_dp_out_toggled)
        self.editor.undo_button.clicked.connect(self.table.undo)
        self.editor.redo_button.clicked.connect(self.table.redo)
        self.table.slim_changed.connect(self._refresh_slim)
        # Al cambiar el ancho de los números de fila o de las columnas, ◀ ▶ se realinean.
        self.table.stats_changed.connect(self._refresh_stats)
        self.table.current_changed.connect(self._refresh_stats)
        self.table.data_changed.connect(self._refresh_stats)  # nombre / posición
        self._refresh_bar()
        self._refresh_stats()
        self._refresh_editor()
        self._refresh_slim()
        for widget in (self.editor, self.table, self.remove_inning_button):
            widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        # La captura puede sobrevivir al panel (queda en la columna de la ventana).
        if not (isValid(self) and isValid(self.play_buttons)):
            return False
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show,
                            QEvent.Type.Hide):
            self._align_play_buttons()
        return super().eventFilter(obj, event)

    def _align_play_buttons(self) -> None:
        """Con la captura junto a la tabla, los botones de la jugada empiezan a
        su altura en x (encima de ella), en la fila de Subir · Bajar."""
        gap = PLAY_GAP
        if (self.play_buttons.parent() is self and self.editor.parent() is self
                and self.editor.isVisible()):
            # El layout no pone espaciado junto al hueco: solo uno, antes de los botones.
            start = self.remove_inning_button.geometry().right() + 1 + self._bar.spacing()
            gap = max(PLAY_GAP, self.editor.geometry().x() - start)
        if self._play_gap.sizeHint().width() != gap:
            self._play_gap.changeSize(gap, 0, QSizePolicy.Policy.Fixed,
                                      QSizePolicy.Policy.Minimum)
            self._bar.invalidate()

    def dock_play_buttons(self) -> None:
        """Regresa los botones de la jugada a la barra (encima de la captura);
        para sacarlos basta con agregarlos a otro layout."""
        self._bar.insertWidget(self._bar.indexOf(self.remove_inning_button) + 2, self.play_buttons)
        self.play_buttons.show()
        self._align_play_buttons()

    def dock_editor(self) -> None:
        """Pone la captura justo a la derecha de la tabla (vista compacta); para
        sacarla basta con agregarla a otro layout."""
        self._body.insertWidget(1, self.editor, 0, Qt.AlignmentFlag.AlignTop)
        self.editor.show()
        self.dock_play_buttons()

    @staticmethod
    def _button(icon: str, tip: str, color: str = "#ffffff") -> QPushButton:
        btn = QPushButton(toolTip=tip, objectName="lineupAction")
        btn.setIcon(make_icon(icon, color))
        btn.setIconSize(QSize(13, 13))
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return btn

    @staticmethod
    def _extra_button(text: str, requested) -> QPushButton:
        btn = i18n.bind(QPushButton(objectName="lineupAction"), text)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Con texto sería más alto que los de icono y descuadraría la fila.
        btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        btn.setEnabled(False)
        btn.clicked.connect(lambda *_: requested.emit())
        return btn

    def set_extra_innings(self, add_problem: str, add_tip: str, remove_tip: str,
                          can_remove: bool) -> None:
        """Habilita + / − Extra; si no se puede agregar, el tooltip dice por qué."""
        self.add_inning_button.setEnabled(not add_problem)
        self.add_inning_button.setToolTip(add_problem or add_tip)
        self.remove_inning_button.setEnabled(can_remove)
        self.remove_inning_button.setToolTip(remove_tip)

    def take_slim_button(self) -> QPushButton:
        """Saca de la barra el botón de vista compacta / completa (con su espacio)
        para ponerlo en otro lugar; sigue manejando la vista de este panel."""
        i = self._bar.indexOf(self.slim_button)
        if i >= 0:
            self._bar.takeAt(i + 1)  # el espacio que lo separaba de Subir
            self._bar.takeAt(i)
        return self.slim_button

    def _refresh_slim_button(self, slim: bool) -> None:
        """Icono y tooltip de la vista que se mostrará al presionar."""
        self.slim_button.setIcon(make_icon("expand" if slim else "compact", "#ffffff"))
        self.slim_button.setToolTip(FULL_TIP if slim else COMPACT_TIP)

    def _photo_changed(self, kind: str = "photo") -> None:
        self.table.data_changed.emit()
        if self.stats_window is not None and self.stats_window.batter is not None:
            self.table.photo_changed.emit(self.stats_window.batter, kind)

    def _view_changed(self, view: str) -> None:
        if view == "season" and self.season_requested is not None:
            self.season_requested()

    def set_season(self, season: dict, note: str = "") -> None:
        """Bateo de la temporada (player_id -> SeasonLine) y aviso para la vista Temporada."""
        self.season, self.season_note = season, note
        self._refresh_stats()

    def show_stats_window(self, batter: Batter) -> None:
        """Abre (o trae al frente) la ventana Game Stats con ``batter``."""
        self.stats_batter = batter
        if self.stats_window is None:
            # Hija del panel: se cierra con él (p. ej. al empezar un juego nuevo).
            self.stats_window = PlayerStatsWindow(STATS, stat_text, self)
            self.stats_window.on_photo_changed = self._photo_changed
            self.stats_window.on_view_changed = self._view_changed
        self._refresh_stats()
        if self.stats_window.view == "season":
            self._view_changed("season")
        self.stats_window.show()
        self.stats_window.raise_()
        self.stats_window.activateWindow()

    def _refresh_stats(self) -> None:
        if self.stats_window is None:
            return
        batter = self.stats_batter
        slot = next((i for i, s in enumerate(self.table.team.lineup)
                     if any(b is batter for b in s)), None)
        if slot is None:  # se quitó del lineup (sustituto)
            self.stats_window.set_player(None)
            self.stats_window.set_season(None)
            return
        team = self.table.team.name
        info = "  ·  ".join(x for x in (batter.position, f"Turno {slot + 1}", team) if x)
        self.stats_window.set_player(batter, batter_line(batter, self.table.states, self.table.team),
                                     info, team)
        season = self.season.get(batter.player_id) if batter.player_id is not None else None
        note = self.season_note
        if not note and batter.player_id is None:
            note = "Jugador capturado a mano: elígelo del roster para ver su temporada."
        self.stats_window.set_season(season, note)

    def _refresh_slim(self) -> None:
        table = self.table
        self.inning_nav.setVisible(table.slim)
        self._nav_gap.changeSize(14 if table.slim else 0, 0, QSizePolicy.Policy.Fixed,
                                 QSizePolicy.Policy.Minimum)
        self.count_bar.layout().invalidate()
        self.prev_inning_button.setEnabled(table.view_inning > 1)
        self.next_inning_button.setEnabled(table.view_inning < table.last_inning())
        viewing = table.team.column_label(table.view_inning)
        self.prev_inning_button.setToolTip(f"Entrada anterior (viendo la {viewing})")
        self.next_inning_button.setToolTip(f"Entrada siguiente (viendo la {viewing})")

    def _refresh_bar(self) -> None:
        pos = self.table.selected_position()
        self.up_button.setEnabled(self.table.can_move(-1))
        self.down_button.setEnabled(self.table.can_move(+1))
        self.add_button.setEnabled(pos is not None)
        self.remove_button.setEnabled(self.table.can_remove())

    def _on_dp_out_toggled(self, checked: bool) -> None:
        """Botón DP en el turno del corredor: lo enlaza (o desenlaza) como el
        otro out del DP del bateador posterior. Si fue el forzado en una bola
        ocupada, al apagarlo deja de ser el out de esa jugada."""
        cur = self.table.current()
        if cur is None:
            return
        _, slot, inning = cur
        team, states = self.table.team, self.table.states
        if checked:
            found = dp_batter_for(team, states, slot, inning)
            if found is not None:
                dp_slot, column = found
                team.active_batter(dp_slot, column).play(column).dp_runner = slot
        else:
            # El DP (o la bola ocupada) pudo ser en esta columna o, en una vuelta al orden, en la siguiente.
            columns = [st.column for st in states[inning - 1:]
                       if st.inning == states[inning - 1].inning]
            for column in columns:
                for s in range(LINEUP_SIZE):
                    play = team.active_batter(s, column).plays.get(column)
                    if (play is not None and play.result in RUNNER_OUT_RESULTS
                            and play.dp_runner == slot):
                        play.dp_runner = None
        self.table.play_changed()

    def _pinch_runner_options(self, batter: Batter, slot: int,
                              inning: int) -> list[tuple[int, str]]:
        """Sustitutos del turno que pueden correr de emergente por ``batter`` en
        esa entrada: los que van después de él y aún no entraban al juego (o
        entraron justo ahí de corredor)."""
        subs = self.table.team.lineup[slot]
        own = next(i for i, b in enumerate(subs) if b is batter)
        play = batter.plays.get(inning)
        current = play.pinch_runner if play is not None else None
        return [
            (i, sub.name or f"Sustituto {i}")
            for i, sub in enumerate(subs) if i > own and (
                i == current or sub.entered_inning is None or sub.entered_inning > inning)
        ]

    def _refresh_editor(self) -> None:
        cur = self.table.current()
        if cur is None:
            self.editor.set_target(None)
            self.editor.undo_button.setEnabled(self.table.can_undo())
            self.editor.redo_button.setEnabled(self.table.can_redo())
            return
        batter, slot, inning = cur
        title = ""  # turno, nombre y entrada se ven en la tabla de estadísticas
        play = batter.play(inning)
        dp_runners = []
        if play.result in RUNNER_OUT_RESULTS:
            team = self.table.team
            candidates = dp_candidates(team, self.table.states, slot, inning)
            # En un FC con el corredor ya marcado "Out en base", ese fue el out: el que
            # queda en base no se toca.
            marked = play.result == "FC" and fc_out_already_marked(
                team, self.table.states, slot, inning)
            if play.dp_runner is None and len(candidates) == 1 and not marked:
                # Un solo corredor en base: él fue el otro out (o el forzado en el FC).
                play.dp_runner = next(iter(candidates))
                self.table.play_changed(merge=True)  # vuelve a llamar a _refresh_editor
                return
            for s, base in candidates.items():
                dp_runners.append((s, f"{i18n.tr(BASE_NAMES[base])} · {team.runner_name(s, inning)}"))
        locked = self.table.capture_lock()
        if locked and self.table.game_outs is not None:
            # No batea este equipo: los outs del juego, igual que el marcador.
            outs = self.table.game_outs()
        else:
            # Outs de la entrada tras la jugada de la casilla (sin jugada = los que hay).
            state = self.table.states[inning - 1]
            runner_out = play.result in RUNNER_OUT_RESULTS and play.dp_runner in state.dp_outs
            outs = min(state.outs_before(slot) + play.outs + runner_out, 3)
        self.editor.set_target(
            play,
            title,
            outs_before=outs,
            can_prev=self.table.can_go(-1),
            can_next=self.table.can_go(+1),
            locked=locked,
            dp_runners=dp_runners,
            dp_available=dp_batter_for(self.table.team, self.table.states, slot, inning) is not None,
            can_clear=self.table.can_clear(),
            pinch_runners=self._pinch_runner_options(batter, slot, inning),
        )
        self.editor.undo_button.setEnabled(self.table.can_undo())
        self.editor.redo_button.setEnabled(self.table.can_redo())
