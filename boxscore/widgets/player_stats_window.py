"""Ventana "Game Stats" con dos vistas:

- **Juego**: foto de perfil a la izquierda y, a la derecha, las estadísticas
  del partido (AB, R, H … AVG).
- **Temporada**: tarjeta con las estadísticas del torneo (Juegos, AVG, Home
  Runs, Impulsadas, Anotadas) y la foto de tarjeta a la derecha.

Sigue al bateador del turno activo del equipo y se actualiza sola con cada
jugada. Doble clic en la ventana oculta / muestra las opciones y los botones.
"Cambiar foto" / "Quitar foto" actúan sobre la foto de la vista
seleccionada (perfil en Juego, tarjeta en Temporada); se guardan con el partido.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QSizePolicy,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.models import Batter, BatterLine, SeasonLine, format_rate

PHOTO_SIZE = (180, 220)  # ancho, alto (px) de la foto de perfil
CARD_PHOTO_SIZE = (270, 378)  # foto de la tarjeta de temporada (5:7, alto de la tarjeta)
CARD_STATS_WIDTH = 400  # columna de estadísticas de la tarjeta
NAME_PT = 22  # tamaño del nombre en la tarjeta (se achica si no cabe)
IMAGE_FILTER = "Imágenes (*.png *.jpg *.jpeg *.bmp *.webp *.gif)"

GAME, SEASON = "game", "season"
PHOTO, CARD = "photo", "card"  # tipo de foto de cada vista
VIEW_PHOTO = {GAME: PHOTO, SEASON: CARD}

# Renglones de la tarjeta de temporada: (título, atributo de SeasonLine)
SEASON_STATS = [
    ("JUEGOS", "g"),
    ("AVG", "avg"),
    ("HOME RUNS", "hr"),
    ("IMPULSADAS", "rbi"),
    ("ANOTADAS", "r"),
]

CARD_STYLE = """
#seasonCard {
    border-radius: 10px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #0b2a6f, stop:0.6 #1846b8, stop:1 #2563eb);
}
#seasonCard QLabel { color: #ffffff; background: transparent; }
#seasonKicker { font-size: 9pt; font-weight: bold; color: #c9d6ff; }
#seasonName {
    font-weight: 900; font-style: italic;
    border-bottom: 3px solid #e53935; padding-bottom: 6px;
}
#seasonNote { font-size: 9pt; color: #dbe4ff; }
#seasonRow { background: rgba(255, 255, 255, 26); border-radius: 6px; }
#seasonLabel { font-size: 11pt; font-weight: 900; font-style: italic; }
#seasonValue { font-size: 22pt; font-weight: bold; }
#seasonCard QLabel#cardPhoto { background: rgba(0, 0, 0, 50); color: #dbe4ff; }
QPushButton#viewButton {
    padding: 4px 16px; font-weight: bold; border-radius: 0;
}
QPushButton#viewButton:checked { background: #ffffff; color: #0f1419; }
"""


def season_text(line: SeasonLine | None, attr: str) -> str:
    if line is None:
        return "—" if attr == "avg" else "0"
    if attr == "avg":
        return format_rate(line.avg) if line.ab else "—"
    return str(getattr(line, attr))


def _cover(path: str, size: tuple[int, int]) -> QPixmap | None:
    """La imagen recortada al centro llenando ``size`` (None si no se puede leer)."""
    pixmap = QPixmap(path) if path else QPixmap()
    if pixmap.isNull():
        return None
    w, h = size
    scaled = pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    x, y = (scaled.width() - w) // 2, (scaled.height() - h) // 2
    return scaled.copy(x, y, w, h)


class PlayerStatsWindow(QWidget):
    """Foto + estadísticas del jugador en el partido (Juego) o en la temporada."""

    def __init__(
        self,
        stats: list[tuple[str, str]],
        stat_text: Callable[[BatterLine, str], str],
        parent: QWidget | None = None,
    ):
        # Sin maximizar: la ventana toma el tamaño justo de la vista (minimizar y cerrar, sí).
        W = Qt.WindowType
        super().__init__(parent, W.Window | W.WindowTitleHint | W.WindowSystemMenuHint
                         | W.WindowMinimizeButtonHint | W.WindowCloseButtonHint)
        self.setObjectName("playerStatsWindow")
        self.setWindowTitle("Game Stats · The Perfect Boxscore")
        self.setStyleSheet(CARD_STYLE)
        self.stats, self.stat_text = stats, stat_text
        self.batter: Batter | None = None
        self.view = GAME
        self.team_name = ""
        # Se cambió una foto (tipo "photo" o "card"): guardar el partido y enviarla.
        self.on_photo_changed: Callable[[str], None] | None = None
        # Se eligió una vista (p. ej. Temporada: consultar las estadísticas del torneo).
        self.on_view_changed: Callable[[str], None] | None = None

        # --- Juego / Temporada ------------------------------------------------
        self.view_buttons = QButtonGroup(self)
        self.view_buttons.setExclusive(True)
        self.view_bar = QWidget()
        view_row = QHBoxLayout(self.view_bar)
        view_row.setContentsMargins(0, 0, 0, 0)
        view_row.setSpacing(0)
        for view, text in ((GAME, "Juego"), (SEASON, "Temporada")):
            button = i18n.bind(QPushButton(objectName="viewButton", checkable=True), text)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setChecked(view == GAME)
            button.clicked.connect(lambda _=False, v=view: self.set_view(v))
            self.view_buttons.addButton(button)
            setattr(self, f"{view}_button", button)
            view_row.addWidget(button)
        view_row.addStretch(1)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_game_page())
        self.stack.addWidget(self._build_season_page())

        # --- Botones de la foto de la vista ----------------------------------
        self.photo_button = QPushButton("Cambiar foto", objectName="lineupAction")
        self.photo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.photo_button.clicked.connect(self._pick_photo)
        self.remove_photo_button = QPushButton("Quitar foto", objectName="lineupAction")
        self.remove_photo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.remove_photo_button.clicked.connect(lambda: self.set_photo(""))
        self.photo_bar = QWidget()
        photo_buttons = QHBoxLayout(self.photo_bar)
        photo_buttons.setContentsMargins(0, 0, 0, 0)
        photo_buttons.setSpacing(6)
        photo_buttons.addWidget(self.photo_button)
        photo_buttons.addWidget(self.remove_photo_button)
        photo_buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        # Tamaño fijo (el de la vista): no se estira ni se maximiza con doble clic en el título.
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        layout.setSpacing(10)
        layout.addWidget(self.view_bar)
        layout.addWidget(self.stack)
        layout.addWidget(self.photo_bar)
        # Doble clic en la ventana (también sobre la tabla): oculta / muestra las
        # opciones Juego/Temporada y los botones de la foto (p. ej. para capturarla en OBS).
        for widget in (self.table.viewport(), self.table.horizontalHeader().viewport()):
            widget.installEventFilter(self)
        self.set_player(None)
        self._fit_view()

    # ------------------------------------------------------------- páginas
    def _build_game_page(self) -> QWidget:
        page = QWidget()
        self.photo = QLabel(objectName="playerPhoto", alignment=Qt.AlignmentFlag.AlignCenter)
        self.photo.setFixedSize(*PHOTO_SIZE)

        self.name_label = QLabel(objectName="playerName")
        self.info_label = QLabel(objectName="playerInfo")
        self.table = QTableWidget(1, len(self.stats), objectName="playerStats")
        self._set_stat_headers()
        i18n.hub.changed.connect(self._on_language_changed)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setDefaultSectionSize(52)
        self.table.verticalHeader().setDefaultSectionSize(40)
        for col in range(len(self.stats)):
            item = QTableWidgetItem()
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(0, col, item)
        self.table.setFixedSize(
            header.length() + 2 * self.table.frameWidth(),
            header.sizeHint().height() + 40 + 2 * self.table.frameWidth(),
        )
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addStretch(1)
        right.addWidget(self.name_label)
        right.addWidget(self.info_label)
        right.addSpacing(10)
        right.addWidget(self.table)
        right.addStretch(1)

        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(20)
        layout.addWidget(self.photo, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(right)
        return page

    def _build_season_page(self) -> QWidget:
        page = QWidget()
        card = QFrame(objectName="seasonCard")
        self.season_kicker = QLabel(objectName="seasonKicker")
        self.season_name = QLabel(objectName="seasonName")
        self.season_note = QLabel(objectName="seasonNote", wordWrap=True)
        left = QVBoxLayout()
        left.setContentsMargins(20, 16, 16, 16)
        left.setSpacing(8)
        left.addWidget(self.season_kicker)
        left.addWidget(self.season_name)
        left.addWidget(self.season_note)
        self.season_values: dict[str, QLabel] = {}
        for title, attr in SEASON_STATS:
            row = QFrame(objectName="seasonRow")
            grid = QGridLayout(row)
            grid.setContentsMargins(12, 4, 12, 4)
            grid.setHorizontalSpacing(16)
            label = QLabel(objectName="seasonLabel",
                           alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            i18n.bind(label, title, kind="code" if title == "AVG" else "text")
            label.setFixedWidth(120)
            value = QLabel(objectName="seasonValue")
            grid.addWidget(label, 0, 0)
            grid.addWidget(value, 0, 1)
            grid.setColumnStretch(1, 1)
            self.season_values[attr] = value
            left.addWidget(row)
        left.addStretch(1)

        self.card_photo = QLabel(objectName="cardPhoto", alignment=Qt.AlignmentFlag.AlignCenter)
        self.card_photo.setFixedSize(*CARD_PHOTO_SIZE)
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)
        card_layout.addLayout(left, 1)
        card_layout.addWidget(self.card_photo)
        card.setFixedWidth(CARD_PHOTO_SIZE[0] + CARD_STATS_WIDTH)
        card.setFixedHeight(CARD_PHOTO_SIZE[1])

        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(card)
        return page

    # ------------------------------------------------------------------ API
    @property
    def controls_visible(self) -> bool:
        return not self.view_bar.isHidden()

    def toggle_controls(self) -> None:
        """Oculta o muestra las opciones Juego/Temporada y los botones de la foto."""
        visible = not self.controls_visible
        self.view_bar.setVisible(visible)
        self.photo_bar.setVisible(visible)
        self._fit_view()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_controls()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt
        if (event.type() == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton):
            self.toggle_controls()
            return True
        return super().eventFilter(obj, event)

    def set_player(
        self, batter: Batter | None, line: BatterLine | None = None, info: str = "",
        team: str = "",
    ) -> None:
        """Muestra al jugador (None = sin turno activo)."""
        self.batter = batter
        self.team_name = team
        name = batter.name or "Sin nombre" if batter else "Sin turno activo"
        self.name_label.setText(name)
        self.info_label.setText(info)
        for col, (_, attr) in enumerate(self.stats):
            self.table.item(0, col).setText(self.stat_text(line, attr) if line else "")
        self._fit_name(name.upper())
        self.season_kicker.setText(" · ".join(x for x in (team.upper(), i18n.tr("TEMPORADA")) if x))
        self._refresh_photos()

    def _set_stat_headers(self) -> None:
        self.table.setHorizontalHeaderLabels([i18n.code(h) for h, _ in self.stats])
        for col, (h, _) in enumerate(self.stats):
            self.table.horizontalHeaderItem(col).setToolTip(i18n.stat_name(h))

    def _on_language_changed(self, *_) -> None:
        self._set_stat_headers()
        team = self.team_name
        self.season_kicker.setText(" · ".join(x for x in (team.upper(), i18n.tr("TEMPORADA")) if x))

    def set_season(self, line: SeasonLine | None, note: str = "") -> None:
        """Estadísticas de la temporada del jugador (None = sin datos) y un
        aviso (p. ej. "Inicia sesión…" o "Cargando…")."""
        for _, attr in SEASON_STATS:
            self.season_values[attr].setText(season_text(line, attr) if self.batter else "")
        self.season_note.setText(note)
        self.season_note.setVisible(bool(note))

    def set_view(self, view: str) -> None:
        """Juego o Temporada."""
        self.view = view
        getattr(self, f"{view}_button").setChecked(True)
        self.stack.setCurrentIndex(0 if view == GAME else 1)
        self._refresh_photos()
        self._fit_view()
        if self.on_view_changed:
            self.on_view_changed(view)

    @property
    def photo_kind(self) -> str:
        """Tipo de foto de la vista actual ("photo" o "card")."""
        return VIEW_PHOTO[self.view]

    def set_photo(self, path: str, kind: str | None = None) -> None:
        """Pone (o quita, con "") la foto de la vista actual o del tipo ``kind``."""
        if self.batter is None:
            return
        kind = kind or self.photo_kind
        if kind == CARD:
            self.batter.card_photo = path
        else:
            self.batter.photo = path
        self._refresh_photos()
        if self.on_photo_changed:
            self.on_photo_changed(kind)

    # -------------------------------------------------------------- privados
    def _fit_name(self, text: str) -> None:
        """Nombre en la tarjeta en un renglón: se achica si es largo."""
        width = CARD_STATS_WIDTH - 36  # menos los márgenes de la columna
        font = QFont(self.season_name.font())
        font.setWeight(QFont.Weight.Black)
        font.setItalic(True)
        size = NAME_PT
        while size > 11:
            font.setPointSize(size)
            if QFontMetrics(font).horizontalAdvance(text) <= width:
                break
            size -= 1
        self.season_name.setStyleSheet(f"font-size: {size}pt;")
        self.season_name.setText(text)

    def _fit_view(self) -> None:
        """La ventana toma el tamaño de la vista visible (no el de la más grande)."""
        for index in range(self.stack.count()):
            page = self.stack.widget(index)
            policy = (QSizePolicy.Policy.Preferred if index == self.stack.currentIndex()
                      else QSizePolicy.Policy.Ignored)
            page.setSizePolicy(policy, policy)
        self.stack.adjustSize()
        self.adjustSize()

    def _pick_photo(self) -> None:
        title = "Foto de la tarjeta" if self.photo_kind == CARD else "Foto del jugador"
        path, _ = QFileDialog.getOpenFileName(self, title, "", IMAGE_FILTER)
        if path:
            self.set_photo(path)

    def _current_path(self) -> str:
        if self.batter is None:
            return ""
        return self.batter.card_photo if self.photo_kind == CARD else self.batter.photo

    def _refresh_photos(self) -> None:
        batter = self.batter
        self._show(self.photo, batter.photo if batter else "", PHOTO_SIZE, "Sin foto")
        self._show(self.card_photo, batter.card_photo if batter else "", CARD_PHOTO_SIZE,
                   "Sin foto de tarjeta")
        card = self.photo_kind == CARD
        has = bool(self._current_path())
        self.photo_button.setText(("Cambiar" if has else "Subir") + " foto" + (" de tarjeta" if card else ""))
        self.photo_button.setEnabled(batter is not None)
        self.remove_photo_button.setEnabled(has)

    def _show(self, label: QLabel, path: str, size: tuple[int, int], empty: str) -> None:
        pixmap = _cover(path, size)
        if pixmap is None:
            label.setPixmap(QPixmap())
            label.setText(empty if self.batter else "")
            return
        label.setText("")
        label.setPixmap(pixmap)
