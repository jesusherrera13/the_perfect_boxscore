"""Panel superior para capturar la jugada de la casilla seleccionada."""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.models import (
    BASE_NAMES,
    HITS,
    ON_BASE,
    OTHER,
    OUTS,
    OUTS_BY_RESULT,
    RUNNER_OUT_RESULTS,
    STEAL_NAMES,
    PlateAppearance,
)
from boxscore.widgets.count_control import CountControl, OutsDisplay
from boxscore.widgets.icons import make_icon

MAX_BALLS, MAX_STRIKES = 4, 3
COUNT_SECONDS = 5  # espera antes de aplicar la base por bolas / el ponche
BALL_COLOR, STRIKE_COLOR = "#7ee2a8", "#f5c46b"
ICON_LIGHT, ICON_DARK = "#ffffff", "#0f1419"
COUNT_RESULTS = {"BB": "Base por bolas", "K": "Ponche"}

LINE_OUT_FIELDERS = {"1", "3", "4", "5", "6"}  # quienes pueden atrapar un LO

NOTATION_BUTTONS = ["1", "2", "3", "4", "5", "6", "7", "78", "8", "89", "9"]

# Quién fildea y a quién tira. "U" = desatendido (el mismo fildeador hace el out).
FIELDERS = {
    "1": "pitcher", "2": "catcher", "3": "primera base",
    "4": "segunda base", "5": "tercera base", "6": "shortstop",
    "7": "jardinero izquierdo", "8": "jardinero central", "9": "jardinero derecho",
}
# Rodado (GO, y la parte del bateador en un DP): el bateador solo puede ser
# out en 1ra, con el tiro de cualquier posición a primera (1-3 ... 9-3) o con
# el pitcher / segunda cubriendo la base, o desatendido (el fildeador pisa 1ra).
GROUND_OUT_GROUPS = [
    [("Out en 1ra", ["1-3", "2-3", "4-3", "5-3", "6-3", "7-3", "8-3", "9-3"])],
    [("Cubriendo 1ra", ["3-1", "4-1", "3-4"])],
    [("Desatendido (U)", ["1U", "2U", "3U", "4U", "5U", "6U"])],
]
# Out del corredor en un doble play (en su propio turno): forzado en otra base.
DP_RUNNER_GROUPS = [
    [("Forzado en 2da", ["1-4", "1-6", "2-4", "2-6", "3-6", "4-6", "5-4", "5-6", "6-4"])],
    [("en 3ra", ["1-5", "2-5", "3-5", "4-5", "6-5"])],
    # En home: p. ej. DP 3-2-3 (el corredor de 3ra es out 3-2; el bateador, 2-3).
    [("en home", ["1-2", "3-2", "4-2", "5-2", "6-2"]),
     ("Desatendido (U)", ["1U", "2U", "4U", "5U", "6U"])],
]
# Out en base en pisa y corre: tiro de un jardinero (7, 8, 9) a una posición
# del cuadro del 1 al 4 (p. ej. 7-2: el izquierdo tira a home).
TAG_OUT_CODES = [f"{of}-{inf}" for of in "789" for inf in "1234"]
POSITIONS = [str(p) for p in range(1, 10)]


def parse_ground_out(notation: str) -> tuple[str, str]:
    """``"6-3"`` -> ("6", "3"); ``"3U"`` -> ("3", "3"); ``"6"`` -> ("6", "");
    cualquier otra cosa (p. ej. "6-4-3") -> ("", "")."""
    n = notation.strip().upper()
    if len(n) == 1 and n in POSITIONS:
        return n, ""
    if len(n) == 2 and n[0] in POSITIONS and n[1] == "U":
        return n[0], n[0]
    if len(n) == 3 and n[0] in POSITIONS and n[1] == "-" and n[2] in POSITIONS:
        return n[0], n[2]
    return "", ""


def build_ground_out(fielder: str, receiver: str) -> str:
    """Arma la anotación del rodado: quien fildea y a quien tira (misma
    posición = out desatendido, "3U")."""
    if not receiver:
        return fielder
    return f"{fielder}U" if receiver == fielder else f"{fielder}-{receiver}"


BASE_OF_GROUP = {
    "Out en 1ra": "1ra", "Cubriendo 1ra": "1ra", "Forzado en 2da": "2da", "en 3ra": "3ra",
    "en home": "home",
}


def ground_out_tip(code: str, group: str) -> str:
    fielder = FIELDERS[code[0]]
    if code.endswith("U"):
        return f"Rodado a {fielder}, out desatendido"
    return f"Rodado a {fielder}, tira a {FIELDERS[code[-1]]}: out en {BASE_OF_GROUP[group]}"
# En estas jugadas la anotación es una secuencia (6-3, 4-6-3); en las demás, una ubicación.
# Botón del corredor puesto out en la jugada de un bateador posterior.
DP_OUT_TIP = "Out en doble play: lo forzaron en la jugada de un bateador posterior"
FC_OUT_TIP = ("Out en bola ocupada: lo forzaron en la jugada de un bateador posterior.\n"
              "Apágalo si el out fue otro corredor")
SEQUENCE_RESULTS = {"GO", "DP", "FC", "SH", "ROE"}
# Jugadas con anotación de fildeo (a dónde fue la bola o quién la jugó). Sin
# anotación: bases por bolas, golpe y ponches.
NOTATION_RESULTS = {"1B", "IH", "2B", "3B", "HR", "GO", "FO", "LO", "DP", "FC", "ROE", "SF", "SH"}
# Jugadas que pueden impulsar carreras. Sin CP: ponches, elevado y línea para
# out (la carrera en un fly es FS) y doble play (regla 9.04(b)).
RBI_RESULTS = {"1B", "IH", "2B", "3B", "HR", "BB", "IBB", "HBP", "GO", "FC", "ROE", "SF", "SH"}


BUTTONS_PER_ROW = 6  # en columna (vista angosta): tope de botones por renglón

def _caption(text: str, name: str = "groupCaption") -> QLabel:
    # Cambia con el idioma; "RBI" es una abreviatura (CP en español).
    lbl = i18n.bind(QLabel(objectName=name), text, kind="code" if text == "RBI" else "text")
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
    return lbl


def _code_button(code: str, tip: str) -> QPushButton:
    """Botón de una secuencia de fildeo. En los desatendidos ("1U") se muestra
    solo la posición; la etiqueta del grupo ya dice "(U)". El código completo
    va en la propiedad ``code``."""
    btn = _button(code[:-1] if code.endswith("U") else code, tip=tip)
    btn.setProperty("code", code)
    return btn


def _button(text: str, checkable: bool = True, tip: str = "") -> QPushButton:
    btn = QPushButton(text, objectName="playButton", toolTip=tip)
    btn.setCheckable(checkable)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return btn


def _row(items) -> QHBoxLayout:
    """Renglón: ``str`` = etiqueta de grupo, ``int`` = espacio, si no un widget."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    for item in items:
        if isinstance(item, str):
            row.addWidget(_caption(item))
        elif isinstance(item, int):
            row.addSpacing(item)
        else:
            row.addWidget(item)
    row.addStretch()
    return row


def _labeled(rows, label_width: int = 0) -> QGridLayout:
    """Columna de etiqueta + columna de botones: [(etiqueta, [widgets...]), ...].
    Etiqueta "" = continúa el grupo del renglón anterior. ``label_width``: ancho
    mínimo de la etiqueta (para alinear los botones de varias secciones)."""
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(4)
    grid.setColumnMinimumWidth(0, label_width)
    for i, (caption, items) in enumerate(rows):
        if caption:
            grid.addWidget(_caption(caption), i, 0)
        grid.addLayout(_row(items), i, 1)
    grid.setColumnStretch(1, 1)
    return grid


def _stacked(rows) -> QVBoxLayout:
    """Etiqueta arriba y botones debajo: [(etiqueta, [widgets...]), ...].
    Etiqueta "" = continúa el grupo del renglón anterior."""
    box = QVBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(4)
    for caption, items in rows:
        if caption:
            box.addWidget(_caption(caption))
        box.addLayout(_row(items))
    return box


def _page(layout) -> QWidget:
    page = QWidget(objectName="notationPage")
    layout.setContentsMargins(0, 0, 0, 0)
    page.setLayout(layout)
    return page


def _split(items: list, size: int) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)]


class PlayEditor(QFrame):
    changed = Signal()            # se modificó la jugada
    navigate = Signal(int)        # -1 anterior, +1 siguiente
    count_complete = Signal(str)  # "BB" (4 bolas) o "K" (3 strikes) tras la espera
    dp_out_toggled = Signal(bool)  # el corredor fue (o ya no) el otro out de un DP

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("playEditor")
        self.play: PlateAppearance | None = None

        # --- Encabezado -----------------------------------------------------
        # Con padre desde el inicio: sin él, setVisible(True) lo abriría un
        # instante como ventana propia (parpadeo al abrir la app).
        self.title = QLabel(self, objectName="playTitle")
        self.outs_display = OutsDisplay()
        # Solo icono: escoba = limpiar; anterior/siguiente tipo reproductor.
        self.clear_button = _button("", checkable=False,
                                    tip="Limpiar la jugada (solo la última capturada)")
        self.undo_button = _button("", checkable=False, tip="Deshacer el último cambio de jugada")
        self.redo_button = _button("", checkable=False, tip="Rehacer el cambio deshecho")
        self.prev_button = _button("", checkable=False, tip="Bateador anterior")
        self.next_button = _button("", checkable=False, tip="Siguiente bateador")
        self.next_button.setObjectName("nextButton")
        # Blanco sobre los botones oscuros; negro sobre el claro de "Siguiente".
        for btn, kind, color in ((self.clear_button, "clear", ICON_LIGHT),
                                 (self.undo_button, "undo", ICON_LIGHT),
                                 (self.redo_button, "redo", ICON_LIGHT),
                                 (self.prev_button, "prev", ICON_LIGHT),
                                 (self.next_button, "next", ICON_DARK)):
            btn.setIcon(make_icon(kind, color))
            btn.setIconSize(QSize(14, 14))
        self.prev_button.clicked.connect(lambda: self.navigate.emit(-1))
        self.next_button.clicked.connect(lambda: self.navigate.emit(+1))
        self.clear_button.clicked.connect(self._clear)  # sin confirmar: se puede deshacer

        # --- Cuenta (bolas y strikes) -----------------------------------------
        # Van en la barra de acciones, delante de los outs (LineupPanel).
        self.balls_count = CountControl(
            "Bolas", MAX_BALLS, BALL_COLOR, "Bolas del turno (4 = base por bolas)"
        )
        self.strikes_count = CountControl(
            "Strikes", MAX_STRIKES, STRIKE_COLOR, "Strikes del turno (3 = ponche)"
        )
        for control in (self.balls_count, self.strikes_count):
            control.valueChanged.connect(self._on_count_changed)
        self.count_status = QLabel(objectName="countStatus")
        self._pending_count: str | None = None
        self._remaining = 0
        self._count_timer = QTimer(self, interval=1000)
        self._count_timer.timeout.connect(self._tick_count)

        # Título, outs y botones Borrar/Anterior/Siguiente no van dentro del
        # panel: LineupPanel los coloca en su barra de acciones (más compacto).

        # Los botones se crean una vez; la disposición (ancha o en columna) se
        # arma en ``set_tall``.
        # --- Jugada -----------------------------------------------------------
        self.result_group = QButtonGroup(self)
        self.result_group.setExclusive(True)
        self._result_buttons: dict[str, list[QPushButton]] = {}
        for caption, codes in (("Hit", HITS), ("Embasado", ON_BASE), ("Out", OUTS), ("Otro", OTHER)):
            self._result_buttons[caption] = []
            for code in codes:
                btn = i18n.bind(_button(""), code, kind="code")
                i18n.bind(btn, lambda c=code: i18n.play_name(c), "setToolTip")
                btn.setProperty("code", code)
                self.result_group.addButton(btn)
                self._result_buttons[caption].append(btn)
        self.result_group.buttonClicked.connect(self._on_result)

        # --- Anotación --------------------------------------------------------
        # Posiciones / ubicaciones.
        self.notation_buttons = []
        for text in NOTATION_BUTTONS:
            btn = _button(text, checkable=False)
            btn.clicked.connect(lambda _=False, t=text: self._on_notation(t))
            self.notation_buttons.append(btn)
        # Rodados (GO): combinaciones de fildeo dentro del cuadro.
        self.ground_out_group = QButtonGroup(self)
        self.ground_out_group.setExclusive(True)
        self._go_lines: list[list[tuple[str, list[QPushButton]]]] = []
        for line in GROUND_OUT_GROUPS:
            groups = []
            for caption, codes in line:
                btns = [_code_button(code, ground_out_tip(code, caption)) for code in codes]
                for btn in btns:
                    self.ground_out_group.addButton(btn)
                groups.append((caption, btns))
            self._go_lines.append(groups)
        self.ground_out_group.buttonClicked.connect(self._on_ground_out)
        # Rodado (GO): se arma con dos filas de posiciones, quien fildea y a
        # quien tira (6 + 3 = "6-3"; la misma posición en ambas = "3U").
        self.go_fielder_group = QButtonGroup(self)
        self.go_receiver_group = QButtonGroup(self)
        self.go_fielder_buttons: list[QPushButton] = []
        self.go_receiver_buttons: list[QPushButton] = []
        for pos in POSITIONS:
            fielder = _button(pos, tip=f"Fildea el {FIELDERS[pos]}")
            receiver = _button(pos, tip=f"Tira al {FIELDERS[pos]} "
                                        f"(si es el mismo que fildea: out desatendido)")
            for btn in (fielder, receiver):
                btn.setProperty("position", pos)
            self.go_fielder_group.addButton(fielder, int(pos))
            self.go_receiver_group.addButton(receiver, int(pos))
            self.go_fielder_buttons.append(fielder)
            self.go_receiver_buttons.append(receiver)
        self.go_fielder_group.idClicked.connect(self._on_go_fielder)
        self.go_receiver_group.idClicked.connect(self._on_go_receiver)
        self.go_preview = QLabel(objectName="groupCaption")

        # --- Corrido ----------------------------------------------------------
        self.base_group = QButtonGroup(self)
        self._base_buttons = []
        for base, name in BASE_NAMES.items():
            btn = i18n.bind(_button(""), name)
            self.base_group.addButton(btn, base)
            self._base_buttons.append(btn)
        self.base_group.idClicked.connect(self._on_base)
        self.out_on_base = i18n.bind(_button(""), "✕  Out en base")
        i18n.bind(self.out_on_base, "Se embasó y después fue out", "setToolTip")
        self.out_on_base.toggled.connect(self._on_out_on_base)
        self.pickoff = _button("PK", tip="Out por revire (pickoff): el lanzador o el\n"
                                         "receptor lo sorprendió fuera de la base")
        self.pickoff.toggled.connect(self._on_pickoff)
        self.pickoff_edit = QLineEdit(placeholderText="1-3", objectName="notationEdit")
        self.pickoff_edit.setFixedWidth(60)
        self.pickoff_edit.setToolTip("Secuencia del revire: 1-3, 1-6, 1-4, 2-3, 2-6, 1-6-4...")
        self.pickoff_edit.textEdited.connect(self._on_pickoff_text)
        self.dp_out_button = _button("DP", tip=DP_OUT_TIP)
        self.dp_out_button.toggled.connect(self._on_dp_out)
        # Robos: varios en el mismo turno (no exclusivos).
        self.steal_buttons: dict[int, QPushButton] = {}
        tips = {2: "Robo de 2da base", 3: "Robo de 3ra base", 4: "Robo de home"}
        for base, name in STEAL_NAMES.items():
            btn = i18n.bind(_button("", tip=tips[base]), lambda n=name: i18n.play_text(n))
            btn.setProperty("code", name)  # "SB 2" (en español dice "BR 2")
            btn.toggled.connect(lambda checked, b=base: self._on_steal(b, checked))
            self.steal_buttons[base] = btn

        # --- Out en base en pisa y corre (solo con "Out en base") -------------
        self.tag_out_caption = _caption("Pisa y corre", "rowCaption")
        self.tag_out_group = QButtonGroup(self)
        self.tag_out_group.setExclusive(True)
        self._tag_buttons: dict[str, list[QPushButton]] = {of: [] for of in "789"}
        for code in TAG_OUT_CODES:
            btn = _button(code, tip=f"Out en pisa y corre: {FIELDERS[code[0]]} tira a "
                                    f"{FIELDERS[code[-1]]}")
            self.tag_out_group.addButton(btn)
            self._tag_buttons[code[0]].append(btn)
        self.tag_out_group.buttonClicked.connect(self._on_tag_out)
        self.tag_out_edit = i18n.bind(QLineEdit(objectName="notationEdit"), "Otra...",
                                      "setPlaceholderText")
        self.tag_out_edit.setFixedWidth(70)
        self.tag_out_edit.textEdited.connect(self._on_tag_out_text)

        # --- Impulsadas -------------------------------------------------------
        self.rbi_group = QButtonGroup(self)
        self._rbi_buttons = []
        for n in range(5):
            btn = _button(str(n))
            self.rbi_group.addButton(btn, n)
            self._rbi_buttons.append(btn)
        self.rbi_group.idClicked.connect(self._on_rbi)

        # --- Doble play: qué corredor fue el otro out (solo con DP) -----------
        self.dp_caption = _caption("Doble play", "rowCaption")
        self.dp_row = QWidget(objectName="notationPage")
        self.dp_layout = QHBoxLayout(self.dp_row)
        self.dp_layout.setContentsMargins(0, 0, 0, 0)
        self.dp_layout.addWidget(_caption("Out del corredor en"))
        self.dp_group = QButtonGroup(self)
        self.dp_group.idClicked.connect(self._on_dp_runner)
        self.dp_hint = QLabel(objectName="groupCaption")
        self.dp_layout.addWidget(self.dp_hint)
        self.dp_layout.addStretch()
        self._dp_options: list[tuple[int, str]] = []

        # --- Corredor emergente: quién corrió por el bateador y desde qué base ---
        self.pr_caption = _caption("Emergente", "rowCaption")
        # Como los demás grupos: cada etiqueta arriba y sus botones debajo.
        self.pr_row = QWidget(objectName="notationPage")
        self.pr_layout = QVBoxLayout(self.pr_row)
        self.pr_layout.setContentsMargins(0, 0, 0, 0)
        self.pr_layout.setSpacing(4)
        self.pr_layout.addWidget(_caption("Corre"))
        self.pr_group = QButtonGroup(self)
        self.pr_group.setExclusive(False)  # otro clic en el mismo lo quita
        self.pr_group.idClicked.connect(self._on_pinch_runner)
        self.pr_hint = QLabel(objectName="groupCaption")
        self._pr_runner_row = _row([self.pr_hint])  # los sustitutos van antes del aviso
        self.pr_layout.addLayout(self._pr_runner_row)
        self.pr_layout.addWidget(_caption("desde"))
        self.pr_base_group = QButtonGroup(self)
        self._pr_base_buttons = []
        for base in (1, 2, 3):
            btn = i18n.bind(_button("", tip=f"El corredor emergente entró en {BASE_NAMES[base]}"),
                            BASE_NAMES[base])
            self.pr_base_group.addButton(btn, base)
            self._pr_base_buttons.append(btn)
        self.pr_layout.addLayout(_row(self._pr_base_buttons))
        self.pr_base_group.idClicked.connect(self._on_pinch_base)
        self._pr_options: list[tuple[int, str]] = []

        # --- Out del corredor en un DP (en su propio turno): "6-4", "4-6"... ----
        self.dp_out_caption = _caption("Out en DP", "rowCaption")
        self.dp_notation_group = QButtonGroup(self)
        self.dp_notation_group.setExclusive(True)
        self._dp_out_lines: list[list[tuple[str, list[QPushButton]]]] = []
        for line in DP_RUNNER_GROUPS:
            groups = []
            for caption, codes in line:
                btns = []
                for code in codes:
                    tip = ground_out_tip(code, caption).replace("Rodado a", "Corredor out: rodado a")
                    btn = _code_button(code, tip)
                    self.dp_notation_group.addButton(btn)
                    btns.append(btn)
                groups.append((caption, btns))
            self._dp_out_lines.append(groups)
        self.dp_notation_group.buttonClicked.connect(self._on_dp_notation)
        self.dp_notation_edit = i18n.bind(QLineEdit(objectName="notationEdit"), "Otra...",
                                          "setPlaceholderText")
        self.dp_notation_edit.setFixedWidth(70)
        self.dp_notation_edit.textEdited.connect(self._on_dp_notation_text)
        self._dp_available = False

        layout = QGridLayout(self)
        layout.setContentsMargins(8, 4, 8, 6)  # padding mínimo del recuadro
        self.play = None
        self.body: QWidget | None = None
        self.tall = False
        self.locked = False
        self._build()
        self.set_target(None)
        i18n.hub.changed.connect(self._sync)  # textos que dependen de la jugada

    # ------------------------------------------------------------------ API
    def set_target(
        self,
        play: PlateAppearance | None,
        title: str = "",
        outs_before: int = 0,
        can_prev: bool = False,
        can_next: bool = False,
        locked: str = "",
        dp_runners: list[tuple[int, str]] | None = None,
        dp_available: bool = False,
        can_clear: bool = True,
        pinch_runners: list[tuple[int, str]] | None = None,
    ) -> None:
        """``locked``: motivo por el que aún no se puede capturar esta casilla
        (no es el turno al bat de este equipo); el panel queda deshabilitado.
        ``dp_runners``: corredores que pudieron ser el otro out de un DP,
        como (turno, texto del botón). ``dp_available``: hay un DP posterior en
        la entrada en el que este corredor puede ser el otro out (botón DP).
        ``can_clear``: se puede limpiar la jugada (solo la última capturada).
        ``pinch_runners``: sustitutos del turno que pueden entrar de corredor
        emergente, como (índice en el turno, nombre)."""
        self._set_dp_options(dp_runners or [])
        self._set_pr_options(pinch_runners or [])
        self._dp_available = dp_available
        if play is not self.play:
            self._reset_count()  # otro turno: la cuenta empieza en 0-0
        self.play = play
        if play is None:
            self.title.setText(i18n.tr("Haz clic en una casilla de entrada para capturar la jugada"))
            self.outs_display.set_outs(None)
        else:
            if locked:
                lock = f"<span style='color:#f5b041'>🔒 {locked}</span>"
                title = f"{title}  ·  {lock}" if title else lock
            self.title.setText(title)
            self.outs_display.set_outs(outs_before)
        self.title.setVisible(bool(self.title.text()))  # sin aviso: sin franja vacía
        self.locked = bool(locked)
        self.body.setEnabled(play is not None and not locked)
        self.clear_button.setEnabled(play is not None and can_clear)
        self.prev_button.setEnabled(play is not None and can_prev)
        self.next_button.setEnabled(play is not None and can_next)
        self._sync()

    def set_tall(self, tall: bool) -> None:
        """``True``: disposición en columna (angosta, para la vista completa del
        scorecard); ``False``: renglones anchos (vista compacta)."""
        if tall != self.tall:
            self.tall = tall
            self._build()
            self._sync()

    # -------------------------------------------------------------- privados
    def _build(self) -> None:
        """Arma el cuerpo del panel con los botones ya creados."""
        old = self.body
        self.body = QWidget(objectName="playBody")
        self.body.setLayout(self._tall_layout() if self.tall else self._wide_layout())
        self.body.layout().setContentsMargins(0, 0, 0, 0)
        if old is not None:
            self.body.setEnabled(old.isEnabled())
            old.hide()
            self.layout().removeWidget(old)
            old.deleteLater()  # solo quedan en él etiquetas y páginas de la disposición vieja
        self.layout().addWidget(self.body, 0, 0)

    def _wide_layout(self) -> QGridLayout:
        """Etiqueta de sección a la izquierda; sus botones en uno o dos renglones."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        top = Qt.AlignmentFlag.AlignTop
        r = self._result_buttons

        def lines(rows) -> QVBoxLayout:
            box = QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(4)
            for items in rows:
                box.addLayout(_row(items))
            return box

        def groups_line(line):
            items = []
            for caption, btns in line:
                items += [caption, *btns, 8]
            return items

        # Jugada: dos renglones (para que el panel quepa junto al marcador).
        grid.addWidget(_caption("Jugada", "rowCaption"), 0, 0, top)
        grid.addLayout(lines([["Hit", *r["Hit"], 8, "Embasado", *r["Embasado"]],
                              ["Out", *r["Out"], 8, "Otro", *r["Otro"]]]), 0, 1)
        # Anotación: posiciones, o las combinaciones de los rodados.
        self.generic_notation = _page(_row(self.notation_buttons))
        self.ground_out_notation = _page(lines([groups_line(line) for line in self._go_lines]))
        self.go_builder = _page(_labeled([("Fildea", self.go_fielder_buttons),
                                          ("Tira a", [*self.go_receiver_buttons, 8,
                                                      self.go_preview])]))
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.generic_notation)
        box.addWidget(self.go_builder)
        box.addWidget(self.ground_out_notation)
        self.notation_caption = _caption("Anotación", "rowCaption")
        self.notation_section = _page(box)
        grid.addWidget(self.notation_caption, 1, 0, top)
        grid.addWidget(self.notation_section, 1, 1)
        # Corrido.
        self.running_caption = _caption("Corrido", "rowCaption")
        self.running_row = _page(_row(["Llegó a", *self._base_buttons, 8, self.out_on_base,
                                       self.pickoff, self.pickoff_edit, self.dp_out_button, 8,
                                       "Robó", *self.steal_buttons.values()]))
        grid.addWidget(self.running_caption, 2, 0)
        grid.addWidget(self.running_row, 2, 1)
        # Corredor emergente.
        self.pr_layout.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.pr_caption, 3, 0)
        grid.addWidget(self.pr_row, 3, 1)
        # Pisa y corre.
        tag = ["Out en"]
        for of, btns in self._tag_buttons.items():
            tag += [*btns] + ([6] if of != "9" else [])
        self.tag_out_row = _page(_row([*tag, self.tag_out_edit]))
        grid.addWidget(self.tag_out_caption, 4, 0)
        grid.addWidget(self.tag_out_row, 4, 1)
        # Impulsadas.
        self.rbi_caption = _caption("Impulsadas", "rowCaption")
        self.rbi_row = _page(_row(["RBI", *self._rbi_buttons]))
        grid.addWidget(self.rbi_caption, 5, 0)
        grid.addWidget(self.rbi_row, 5, 1)
        # Doble play (sin la sangría de la disposición en columna).
        self.dp_layout.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.dp_caption, 6, 0)
        grid.addWidget(self.dp_row, 6, 1)
        # Out en DP: forzado en 2da (+ "Otra...") / en 3ra / en home y desatendido.
        dp_rows = [groups_line(line) for line in self._dp_out_lines]
        dp_rows[0].append(self.dp_notation_edit)
        self.dp_out_row = _page(lines(dp_rows))
        grid.addWidget(self.dp_out_caption, 7, 0)
        grid.addWidget(self.dp_out_row, 7, 1)
        grid.setColumnStretch(1, 1)
        return grid

    def _tall_layout(self) -> QVBoxLayout:
        """En columna: el título de cada sección en su renglón y debajo sus
        grupos, cada uno con su etiqueta arriba y los botones debajo."""
        box = QVBoxLayout()
        box.setSpacing(4)
        indent = (0, 0, 0, 6)  # sin sangría: compacta el ancho de la columna
        r = self._result_buttons

        def section(caption: QLabel, content) -> None:
            box.addWidget(caption)
            if isinstance(content, QWidget):
                content.layout().setContentsMargins(*indent)
                box.addWidget(content)
            else:
                content.setContentsMargins(*indent)
                box.addLayout(content)

        def split_groups(groups, size: int = BUTTONS_PER_ROW):
            """Cada grupo en renglones parejos de hasta ``size`` botones (8 -> 4 + 4);
            la etiqueta va en el 1º."""
            rows = []
            for caption, btns in groups:
                n_rows = max(1, -(-len(btns) // size))
                for i, chunk in enumerate(_split(btns, -(-len(btns) // n_rows) or 1)):
                    rows.append((caption if i == 0 else "", chunk))
            return rows

        section(_caption("Jugada", "rowCaption"),
                _stacked(split_groups([(c, r[c]) for c in ("Hit", "Embasado", "Out", "Otro")])))
        # Anotación: 1-9, 78, 89 (o los rodados).
        generic = QVBoxLayout()
        generic.setSpacing(4)
        for _, chunk in split_groups([("", self.notation_buttons)]):
            generic.addLayout(_row(chunk))
        self.generic_notation = _page(generic)
        self.ground_out_notation = _page(_stacked(
            split_groups([g for line in self._go_lines for g in line])))
        # Rodado: las 9 posiciones de cada fila (fildea / tira a) en dos renglones (5 + 4).
        self.go_builder = _page(_stacked(
            split_groups([("Fildea", self.go_fielder_buttons),
                          ("Tira a", self.go_receiver_buttons)], size=5)
            + [("", [self.go_preview])]))
        notation = QVBoxLayout()
        notation.setSpacing(4)
        notation.addWidget(self.generic_notation)
        notation.addWidget(self.go_builder)
        notation.addWidget(self.ground_out_notation)
        self.notation_caption = _caption("Anotación", "rowCaption")
        self.notation_section = _page(notation)
        section(self.notation_caption, self.notation_section)
        self.running_caption = _caption("Corrido", "rowCaption")
        self.running_row = _page(_stacked(
            split_groups([("Llegó a", self._base_buttons)])
            + [("", [self.out_on_base, self.pickoff, self.pickoff_edit, self.dp_out_button])]
            + split_groups([("Robó", list(self.steal_buttons.values()))])))
        section(self.running_caption, self.running_row)
        section(self.pr_caption, self.pr_row)
        self.tag_out_row = _page(_stacked(
            split_groups([("Out en" if of == "7" else "", btns)
                          for of, btns in self._tag_buttons.items()])
            + [("", [self.tag_out_edit])]))
        section(self.tag_out_caption, self.tag_out_row)
        self.rbi_caption = _caption("Impulsadas", "rowCaption")
        self.rbi_row = _page(_stacked(split_groups([("RBI", self._rbi_buttons)])))
        section(self.rbi_caption, self.rbi_row)
        section(self.dp_caption, self.dp_row)
        self.dp_out_row = _page(_stacked(
            split_groups([g for line in self._dp_out_lines for g in line])
            + [("", [self.dp_notation_edit])]))
        section(self.dp_out_caption, self.dp_out_row)
        box.addStretch()
        return box

    def _set_dp_options(self, options: list[tuple[int, str]]) -> None:
        if options == self._dp_options:
            return
        self._dp_options = options
        for btn in self.dp_group.buttons():
            self.dp_group.removeButton(btn)
            btn.deleteLater()
        for i, (slot, text) in enumerate(options):
            btn = _button(text)
            self.dp_group.addButton(btn, slot)
            self.dp_layout.insertWidget(1 + i, btn)
            btn.show()  # si el panel ya está visible, Qt lo mostraría hasta después

    def _set_pr_options(self, options: list[tuple[int, str]]) -> None:
        if options == self._pr_options:
            return
        self._pr_options = options
        for btn in self.pr_group.buttons():
            self.pr_group.removeButton(btn)
            btn.hide()  # hasta que Qt lo borre no debe verse ni recibir clics
            btn.deleteLater()
        for i, (index, name) in enumerate(options):
            btn = _button(name, tip=f"{name} entra de corredor emergente por el bateador")
            self.pr_group.addButton(btn, index)
            self._pr_runner_row.insertWidget(i, btn)
            btn.show()

    def _sync(self) -> None:
        """Refleja la jugada en los botones."""
        play = self.play or PlateAppearance()
        for group in (self.result_group, self.base_group, self.rbi_group):
            group.setExclusive(False)
            for btn in group.buttons():
                btn.setChecked(False)
            group.setExclusive(True)
        for btn in self.result_group.buttons():
            btn.setChecked(btn.property("code") == play.result)
        batter_out = play.result in OUTS_BY_RESULT
        has_result = bool(play.result)
        if play.reached and not batter_out:
            self.base_group.button(play.reached).setChecked(True)
        self.rbi_group.button(min(play.rbi, 4)).setChecked(True)
        self.out_on_base.blockSignals(True)
        self.out_on_base.setChecked(play.out_on_base)
        self.out_on_base.blockSignals(False)
        picked_off = play.out_on_base and play.picked_off
        self.pickoff.blockSignals(True)
        self.pickoff.setChecked(picked_off)
        self.pickoff.blockSignals(False)
        if self.pickoff_edit.text() != play.pickoff_notation:
            self.pickoff_edit.setText(play.pickoff_notation)
        self.pickoff_edit.setVisible(picked_off)
        # Pisa y corre: con "Out en base" que no fue por revire.
        tag_out = play.out_on_base and not play.picked_off and not play.dp_out
        self.tag_out_caption.setVisible(tag_out)
        self.tag_out_row.setVisible(tag_out)
        self.tag_out_group.setExclusive(False)
        for btn in self.tag_out_group.buttons():
            btn.setChecked(btn.text() == play.tag_out_notation)
        self.tag_out_group.setExclusive(True)
        if self.tag_out_edit.text() != play.tag_out_notation:
            self.tag_out_edit.setText(play.tag_out_notation)

        for btn in self.base_group.buttons():
            btn.setEnabled(has_result and not batter_out)
        runs_bases = has_result and not batter_out
        self.out_on_base.setEnabled(runs_bases and not play.dp_out)
        self.pickoff.setEnabled(runs_bases and not play.dp_out)
        self.dp_out_button.blockSignals(True)
        self.dp_out_button.setChecked(play.dp_out)
        # El corredor forzado en una bola ocupada no es doble play: el botón dice BO.
        forced = play.dp_out and play.dp_out_in == "FC"
        self.dp_out_button.setText(i18n.play_text("FC") if forced else "DP")
        self.dp_out_button.setToolTip(FC_OUT_TIP if forced else DP_OUT_TIP)
        self.dp_out_button.blockSignals(False)
        self.dp_out_button.setEnabled(runs_bases and (play.dp_out or
                                                      (self._dp_available and not play.out_on_base)))
        # Corredor out en DP: se anota su parte de la jugada (6-4, 4-6...).
        self.dp_out_caption.setVisible(play.dp_out and not forced)
        self.dp_out_row.setVisible(play.dp_out and not forced)
        self.dp_notation_group.setExclusive(False)
        for btn in self.dp_notation_group.buttons():
            btn.setChecked(btn.property("code") == play.dp_notation)
        self.dp_notation_group.setExclusive(True)
        if self.dp_notation_edit.text() != play.dp_notation:
            self.dp_notation_edit.setText(play.dp_notation)
        for base, btn in self.steal_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(base in play.stolen_bases)
            btn.blockSignals(False)
            btn.setEnabled(has_result and not batter_out)
        # Línea (LO): solo la atrapa el cuadro, sin el catcher (1, 3, 4, 5, 6).
        allowed = LINE_OUT_FIELDERS if play.result == "LO" else None
        for btn in self.notation_buttons:
            btn.setVisible(allowed is None or btn.text() in allowed)
        for btn in self.notation_buttons + self.rbi_group.buttons():
            btn.setEnabled(has_result)
        # La cuenta solo se lleva mientras el turno no tiene jugada.
        counting = self.play is not None and not has_result and not self.locked
        self.balls_count.setEnabled(counting)
        self.strikes_count.setEnabled(counting)
        if not counting:
            self._reset_count()

        # Corredor emergente: solo si el bateador se embasó (y no fue jonrón).
        max_base = play.max_pinch_base
        self.pr_caption.setVisible(bool(max_base))
        self.pr_row.setVisible(bool(max_base))
        for btn in self.pr_group.buttons():
            btn.setChecked(self.pr_group.id(btn) == play.pinch_runner)
        self.pr_hint.setText("" if self._pr_options else i18n.tr("Agrega un sustituto en este turno"))
        self.pr_base_group.setExclusive(False)
        for base, btn in zip((1, 2, 3), self._pr_base_buttons):
            btn.setChecked(play.has_pinch_runner and base == play.pinch_base)
            btn.setEnabled(play.has_pinch_runner and base <= max_base)
        self.pr_base_group.setExclusive(True)

        # Doble play: se elige el corredor que fue el otro out; bola ocupada: el
        # corredor forzado (su out cuenta en este turno).
        is_dp = play.result in RUNNER_OUT_RESULTS
        self.dp_caption.setText(i18n.tr("Bola ocupada" if play.result == "FC" else "Doble play"))
        self.dp_caption.setVisible(is_dp)
        self.dp_row.setVisible(is_dp)
        for btn in self.dp_group.buttons():
            btn.setChecked(self.dp_group.id(btn) == play.dp_runner)
        self.dp_hint.setText("" if self._dp_options else i18n.tr("Sin corredores en base"))

        # Rodado (GO): se arma con quien fildea y a quien tira. La parte del
        # bateador en un DP (p. ej. 4-3) usa las combinaciones de fildeo.
        is_go, is_dp_batter = play.result == "GO", play.result == "DP"
        self.generic_notation.setVisible(not (is_go or is_dp_batter))
        self.go_builder.setVisible(is_go)
        # Sin jugada no hay nada que anotar. Bateador out (K, ꓘ, RO, F, L, DP, FS,
        # TS) o jonrón (llega a home solo): no hay corrido ni robos que anotar.
        runs = has_result and not (batter_out or play.result == "HR")
        # Anotación e impulsadas: solo en las jugadas que las pueden tener (o si
        # ya traen una, p. ej. de un partido de eljuegoperfecto.com).
        notes = play.result in NOTATION_RESULTS or bool(play.notation)
        self.notation_caption.setVisible(notes)
        self.notation_section.setVisible(notes)
        drives_in = play.result in RBI_RESULTS or play.rbi > 0
        self.rbi_caption.setVisible(drives_in)
        self.rbi_row.setVisible(drives_in)
        self.running_caption.setVisible(runs)
        self.running_row.setVisible(runs)
        self.ground_out_notation.setVisible(is_dp_batter)
        self.ground_out_group.setExclusive(False)
        for btn in self.ground_out_group.buttons():
            btn.setChecked(is_dp_batter and btn.property("code") == play.notation)
        self.ground_out_group.setExclusive(True)
        fielder, receiver = parse_ground_out(play.notation) if is_go else ("", "")
        for group, chosen in ((self.go_fielder_group, fielder),
                              (self.go_receiver_group, receiver)):
            group.setExclusive(False)
            for btn in group.buttons():
                btn.setChecked(btn.property("position") == chosen)
            group.setExclusive(True)
        for btn in self.go_receiver_buttons:
            btn.setEnabled(bool(fielder))  # primero quien fildea
        if not is_go:
            self.go_preview.clear()
        elif fielder and receiver:
            self.go_preview.setText(f"= {play.notation}")
        elif fielder:
            self.go_preview.setText(i18n.tr("Elige a quién tira"))
        else:
            self.go_preview.setText(i18n.tr("Elige quién fildea"))

    def _emit(self) -> None:
        self._sync()
        self.changed.emit()

    def _on_result(self, btn: QPushButton) -> None:
        if self.play is None:
            return
        code = btn.property("code")
        self.play.set_result(code)
        # Lo que la jugada nueva no admite se borra (si no, seguiría contando
        # con el apartado oculto: p. ej. la CP de un HR cambiado a K).
        if code not in RBI_RESULTS:
            self.play.rbi = 0
        if code not in NOTATION_RESULTS:
            self.play.notation = ""
        self._emit()

    def _on_notation(self, text: str) -> None:
        if self.play is None:
            return
        if self.play.result in SEQUENCE_RESULTS and self.play.notation:
            self.play.notation += f"-{text}"
        else:
            self.play.notation = text
        self._emit()

    def _on_ground_out(self, btn: QPushButton) -> None:
        if self.play is not None:
            self.play.notation = btn.property("code")
            self._emit()

    def _on_go_fielder(self, pos: int) -> None:
        """Cambia quien fildea; si ya había a quién tiraba, se conserva."""
        if self.play is None:
            return
        _, receiver = parse_ground_out(self.play.notation)
        self.play.notation = build_ground_out(str(pos), receiver)
        self._emit()

    def _on_go_receiver(self, pos: int) -> None:
        if self.play is None:
            return
        fielder, _ = parse_ground_out(self.play.notation)
        if fielder:
            self.play.notation = build_ground_out(fielder, str(pos))
            self._emit()

    def _on_base(self, base: int) -> None:
        if self.play is not None:
            self.play.reached = base
            self._emit()

    def _on_out_on_base(self, checked: bool) -> None:
        if self.play is not None:
            self.play.out_on_base = checked
            if not checked:  # ya no fue out: tampoco por revire ni en pisa y corre
                self.play.picked_off = False
                self.play.pickoff_notation = ""
                self.play.tag_out_notation = ""
            self._emit()

    def _on_pickoff(self, checked: bool) -> None:
        """PK: out en base por revire (marca también "Out en base")."""
        if self.play is None:
            return
        self.play.picked_off = checked
        if checked:
            self.play.out_on_base = True
            self.play.tag_out_notation = ""  # fue por revire, no en pisa y corre
        else:
            self.play.pickoff_notation = ""
        self._emit()

    def _on_pickoff_text(self, text: str) -> None:
        if self.play is not None:
            self.play.pickoff_notation = text.strip()
            self.changed.emit()

    def _on_tag_out(self, btn: QPushButton) -> None:
        if self.play is not None:
            self.play.out_on_base = True
            self.play.tag_out_notation = btn.text()
            self._emit()

    def _on_tag_out_text(self, text: str) -> None:
        if self.play is not None:
            self.play.tag_out_notation = text.strip()
            self.changed.emit()

    def _on_steal(self, base: int, checked: bool) -> None:
        if self.play is None:
            return
        if checked:
            self.play.stolen_bases.add(base)
            self.play.reached = max(self.play.reached, base)  # el robo lo deja en esa base
        else:
            self.play.stolen_bases.discard(base)
        self._emit()

    def _on_dp_runner(self, slot: int) -> None:
        if self.play is not None:
            self.play.dp_runner = slot
            self._emit()

    def _on_pinch_runner(self, index: int) -> None:
        if self.play is None:
            return
        if self.play.pinch_runner == index:
            self.play.set_pinch_runner(None)  # mismo botón: se quita
        else:
            self.play.set_pinch_runner(index)
        self._emit()

    def _on_pinch_base(self, base: int) -> None:
        if self.play is not None and self.play.has_pinch_runner:
            self.play.set_pinch_runner(self.play.pinch_runner, base)
            self._emit()

    def _on_dp_out(self, checked: bool) -> None:
        if self.play is not None:
            self.dp_out_toggled.emit(checked)  # LineupPanel enlaza el DP del bateador

    def _on_dp_notation(self, btn: QPushButton) -> None:
        if self.play is not None:
            self.play.dp_notation = btn.property("code")
            self._emit()

    def _on_dp_notation_text(self, text: str) -> None:
        if self.play is not None:
            self.play.dp_notation = text.strip()
            self.changed.emit()

    def _on_rbi(self, n: int) -> None:
        if self.play is not None:
            self.play.rbi = n
            self._emit()

    # ---------------------------------------------------------------- cuenta
    def _on_count_changed(self) -> None:
        if self.balls_count.value() >= MAX_BALLS:
            self._start_count("BB")
        elif self.strikes_count.value() >= MAX_STRIKES:
            self._start_count("K")
        else:
            self._stop_count()  # se corrigió la cuenta antes de que venciera

    def _start_count(self, result: str) -> None:
        if self._pending_count == result:
            return
        self._pending_count = result
        self._remaining = COUNT_SECONDS
        self._count_timer.start()
        self._show_count_status()

    def _tick_count(self) -> None:
        self._remaining -= 1
        if self._remaining > 0:
            self._show_count_status()
            return
        result = self._pending_count
        self._reset_count()
        if result and self.play is not None and not self.play.is_set:
            self.count_complete.emit(result)

    def _show_count_status(self) -> None:
        what = i18n.tr(COUNT_RESULTS[self._pending_count])
        self.count_status.setText(f"{what} {'in' if i18n.language() == i18n.EN else 'en'} "
                                  f"{self._remaining} s")

    def _stop_count(self) -> None:
        self._count_timer.stop()
        self._pending_count = None
        self.count_status.clear()

    def _reset_count(self) -> None:
        self._stop_count()
        for control in (self.balls_count, self.strikes_count):
            control.blockSignals(True)
            control.setValue(0)
            control.blockSignals(False)

    def _clear(self) -> None:
        if self.play is not None:
            self.play.__init__()  # vuelve a la jugada vacía
            self._emit()
