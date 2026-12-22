"""Base de las ventanas Jugadores, Equipos y Calendario: una tabla con buscador,
botón «Acciones» y un menú ⋮ por renglón, como el panel de administración de
eljuegoperfecto.com.

Las llamadas a la API son síncronas (con cursor de espera) y los errores se
avisan con el mensaje del sitio. ``changed`` indica si se guardó algo, para que
la ventana principal vuelva a consultar los partidos y los rosters.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import ApiError, EjpClient
from boxscore.widgets.icons import make_icon

ROW_HEIGHT = 34
ACTIONS_WIDTH = 76
ICON_COLOR = "#c5ccd4"
REMOVE_COLOR = "#ff8a80"
ACTIVE_COLOR = "#7ee2a8"
INACTIVE_COLOR = "#9aa3ad"


def normalize(text: str) -> str:
    """'  José PÉREZ ' -> 'jose perez' (para buscar y ordenar sin acentos)."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


@dataclass
class Column:
    title: str                          # en español (se traduce al mostrarse)
    text: Callable[[Any], str]
    width: int = 0                      # 0 = ocupa el espacio que sobra
    center: bool = False
    sort: Callable[[Any], Any] | None = None   # por omisión, el texto sin acentos
    color: Callable[[Any], str] | None = None
    searchable: bool = True             # False = el buscador no la toma en cuenta


def owner_column() -> Column:
    """No entra al buscador: casi siempre es el mismo usuario en todos los
    renglones y su nombre haría coincidir a todos."""
    return Column("Propietario", lambda r: r.owner or "—", 170, searchable=False)


def active_column() -> Column:
    return Column("Estado", lambda r: i18n.tr("Activo") if r.is_active else i18n.tr("Inactivo"),
                  90, center=True, color=lambda r: ACTIVE_COLOR if r.is_active else INACTIVE_COLOR)


class FormDialog(QDialog):
    """Formulario con Guardar / Cancelar; ``error()`` da el primer error de captura."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)
        self.error_label = QLabel(objectName="formError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(i18n.tr("Guardar"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(i18n.tr("Cancelar"))
        self.buttons.accepted.connect(self._try_accept)
        self.buttons.rejected.connect(self.reject)

    def finish_layout(self, content) -> None:
        layout = QVBoxLayout(self)
        layout.addLayout(content)
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)

    def error(self) -> str:
        return ""

    def _try_accept(self) -> None:
        message = self.error()
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))
        if not message:
            self.accept()


class CrudWindow(QDialog):
    """Tabla con buscador y acciones. Las subclases definen ``TITLE``, ``columns()``,
    ``fetch()``, ``row_menu()`` y, si aplica, ``page_menu()``."""

    TITLE = ""
    SIZE = (980, 640)
    SORTABLE = True

    def __init__(self, client: EjpClient, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("crudWindow")
        self.client = client
        self.changed = False
        self.rows: list = []            # todo lo que devolvió el sitio
        self.visible_rows: list = []    # lo que muestra la tabla (None = renglón de grupo)
        self._sort: tuple[int, bool] | None = None  # (columna, descendente)
        # Se reemplazan en las pruebas (no abren ventanas).
        self.confirm: Callable[[str, str, str], bool] = self._ask
        self.warn: Callable[[str, str], None] = self._warn

        self.setWindowTitle(i18n.tr(self.TITLE))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(*self.SIZE)

        self.title_label = QLabel(i18n.tr(self.TITLE), objectName="crudTitle")
        self.search = QLineEdit(objectName="crudSearch")
        self.search.setPlaceholderText(i18n.tr("Buscar…"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(260)
        self.search.textChanged.connect(lambda *_: self.refresh())
        self.reload_button = QPushButton(i18n.tr("Actualizar"), objectName="crudButton")
        self.reload_button.setAutoDefault(False)
        self.reload_button.clicked.connect(lambda: self.reload())
        self.actions_button = QPushButton(i18n.tr("Acciones"), objectName="crudActions")
        self.actions_button.setAutoDefault(False)
        page_menu = QMenu(self)
        self.page_menu(page_menu)
        self.actions_button.setMenu(page_menu)
        # Sólo se oculta: mostrarlo antes de estar en la ventana lo abre suelto un instante.
        if page_menu.isEmpty():
            self.actions_button.hide()

        self.top = QHBoxLayout()
        self.top.setSpacing(8)
        self.top.addWidget(self.title_label)
        self.top.addStretch(1)
        self.top.addWidget(self.search)
        self.top.addWidget(self.reload_button)
        self.top.addWidget(self.actions_button)

        self.cols = self.columns()
        self._build_table()
        self.note = QLabel(objectName="crudNote")
        self.note.setWordWrap(True)

        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 12)
        self.body.setSpacing(10)
        self.body.addLayout(self.top)
        self.body.addWidget(self.table, 1)
        self.body.addWidget(self.note)
        self.search.setFocus()

    def _build_table(self) -> None:
        self.table = QTableWidget(objectName="crudTable")
        self.table.setColumnCount(len(self.cols) + 1)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalHeaderLabels([i18n.tr(c.title) for c in self.cols]
                                             + [i18n.tr("Acciones")])
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        for i, col in enumerate(self.cols):
            if col.width:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
                self.table.setColumnWidth(i, col.width)
            else:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            self.table.horizontalHeaderItem(i).setTextAlignment(self._align(col))
        header.setSectionResizeMode(len(self.cols), QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(len(self.cols), ACTIONS_WIDTH)
        if self.SORTABLE:
            header.setSectionsClickable(True)
            header.sectionClicked.connect(self.sort_by)
        self.table.cellDoubleClicked.connect(lambda row, _col: self._open_row(row))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)

    # ------------------------------------------------------------ subclases
    def columns(self) -> list[Column]:
        raise NotImplementedError

    def fetch(self) -> list | None:
        """Consulta los registros (con ``self.call``); None si falló."""
        raise NotImplementedError

    def page_menu(self, menu: QMenu) -> None:
        """Opciones del botón «Acciones» (vacío = sin botón)."""

    def row_menu(self, row, menu: QMenu) -> None:
        """Opciones del menú ⋮ del renglón."""

    def open_row(self, row) -> None:
        """Doble clic en el renglón."""

    def filter_rows(self, rows: list) -> list:
        """Filtros además del buscador."""
        return rows

    def group_of(self, row) -> str:
        """Texto del renglón de grupo que encabeza a ``row`` ("" = sin grupos)."""
        return ""

    # ---------------------------------------------------------------- datos
    def call(self, fn, *args):
        """Llama a la API con el cursor de espera; si falla, avisa y da None.
        Si la sesión expiró, cierra la ventana."""
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return fn(*args)
        except ApiError as exc:
            error = str(exc)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.warn(i18n.tr(self.TITLE), error)
        if self.client.session is None:
            QTimer.singleShot(0, self.reject)
        return None

    def run(self, fn, *args) -> bool:
        """Como ``call`` para lo que no regresa nada; True si se hizo."""
        return self.call(lambda: (fn(*args), True)[1]) is True

    def reload(self, note: str = "") -> bool:
        rows = self.fetch()
        if rows is None:
            return False
        self.rows = rows
        self.refresh(note)
        return True

    def saved(self, note: str) -> None:
        """Tras guardar algo en el sitio: se vuelve a consultar la tabla."""
        self.changed = True
        if not self.reload(note):
            self.note.setText(note)

    def sort_by(self, col: int) -> None:
        """Clic en un encabezado: ordena; otro clic invierte el orden."""
        if not 0 <= col < len(self.cols):
            return
        self._sort = (col, self._sort == (col, False))
        header = self.table.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(col, Qt.SortOrder.DescendingOrder if self._sort[1]
                                else Qt.SortOrder.AscendingOrder)
        self.refresh()

    def found_rows(self) -> list:
        """Registros que pasan los filtros y el buscador, en el orden elegido."""
        words = normalize(self.search.text()).split()
        rows = self.filter_rows(self.rows)
        if words:
            cols = [c for c in self.cols if c.searchable]
            rows = [r for r in rows
                    if all(w in normalize(" ".join(c.text(r) for c in cols)) for w in words)]
        if self._sort is not None:
            col = self.cols[self._sort[0]]
            rows = sorted(rows, key=col.sort or (lambda r: normalize(col.text(r))),
                          reverse=self._sort[1])
        return rows

    def refresh(self, note: str = "") -> None:
        """Vuelve a llenar la tabla; ``note`` va antes del número de registros."""
        found = self.found_rows()
        self.visible_rows = []
        groups: dict[int, str] = {}
        last = ""
        for row in found:
            group = self.group_of(row)
            if group and group != last:
                groups[len(self.visible_rows)] = group
                self.visible_rows.append(None)
                last = group
            self.visible_rows.append(row)
        self.table.clearSpans()
        self.table.setRowCount(0)  # quita los botones de los renglones de antes
        self.table.setRowCount(len(self.visible_rows))
        for i, row in enumerate(self.visible_rows):
            if row is None:
                self._add_group_row(i, groups[i])
                continue
            for c, col in enumerate(self.cols):
                item = QTableWidgetItem(col.text(row))
                item.setTextAlignment(self._align(col))
                if col.color is not None:
                    item.setForeground(QColor(col.color(row)))
                self.table.setItem(i, c, item)
            self.table.setCellWidget(i, len(self.cols), self._row_button(row))
        shown, total = len(found), len(self.rows)
        count = (i18n.tr("{total} registros") if shown == total
                 else i18n.tr("{shown} de {total} registros")).format(shown=shown, total=total)
        self.note.setText(f"{note}  ·  {count}" if note else count)

    # -------------------------------------------------------------- renglón
    @staticmethod
    def _align(col: Column) -> Qt.AlignmentFlag:
        return Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignHCenter if col.center
                                                else Qt.AlignmentFlag.AlignLeft)

    def _add_group_row(self, index: int, text: str) -> None:
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.table.setItem(index, 0, item)
        self.table.setCellWidget(index, 0, QLabel(text, objectName="crudGroup"))
        self.table.setSpan(index, 0, 1, len(self.cols) + 1)

    def _row_button(self, row) -> QWidget:
        cell = QWidget(objectName="crudCell")
        box = QHBoxLayout(cell)
        box.setContentsMargins(0, 2, 0, 2)
        button = QToolButton(objectName="crudRowButton")
        button.setIcon(make_icon("more", ICON_COLOR))
        button.setToolTip(i18n.tr("Acciones"))
        button.clicked.connect(
            lambda *_: self.show_row_menu(row, button.mapToGlobal(QPoint(0, button.height()))))
        box.addWidget(button, 0, Qt.AlignmentFlag.AlignCenter)
        return cell

    def build_row_menu(self, row) -> QMenu:
        menu = QMenu(self)
        self.row_menu(row, menu)
        return menu

    def show_row_menu(self, row, pos: QPoint) -> None:
        menu = self.build_row_menu(row)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(pos)

    def add_action(self, menu: QMenu, icon: str, text: str, slot: Callable[[], None],
                   color: str = ICON_COLOR) -> None:
        """La acción corre cuando ya se cerró el menú (puede rehacer la tabla)."""
        action = menu.addAction(make_icon(icon, color), i18n.tr(text))
        action.triggered.connect(lambda *_: QTimer.singleShot(0, self, slot))

    def _context_menu(self, pos: QPoint) -> None:
        index = self.table.rowAt(pos.y())
        if 0 <= index < len(self.visible_rows) and self.visible_rows[index] is not None:
            self.show_row_menu(self.visible_rows[index], self.table.viewport().mapToGlobal(pos))

    def _open_row(self, index: int) -> None:
        if 0 <= index < len(self.visible_rows) and self.visible_rows[index] is not None:
            self.open_row(self.visible_rows[index])

    # --------------------------------------------------------- formularios
    def edit_form(self, dialog: QDialog, save: Callable[[QDialog], bool]) -> None:
        """Abre el formulario; si el sitio rechaza los datos, se vuelve a abrir
        con lo capturado para corregirlo."""
        while dialog.exec() == QDialog.DialogCode.Accepted:
            if save(dialog) or self.client.session is None:
                break
        dialog.deleteLater()

    def confirm_delete(self, name: str) -> bool:
        return self.confirm(i18n.tr("Eliminar registro"),
                            i18n.tr("¿Seguro que deseas eliminar {name}? "
                                    "Esta acción no se puede deshacer.").format(name=name),
                            i18n.tr("Eliminar"))

    def _ask(self, title: str, text: str, accept: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.button(QMessageBox.StandardButton.Yes).setText(accept)
        box.button(QMessageBox.StandardButton.No).setText(i18n.tr("Cancelar"))
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _warn(self, title: str, text: str) -> None:
        if text:
            QMessageBox.warning(self, title, text)
