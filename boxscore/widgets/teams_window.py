"""Ventana Equipos: los equipos del usuario en eljuegoperfecto.com (agregar,
editar, eliminar y cargar desde Excel) y el roster de cada uno en un torneo."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import CatalogPlayer, CatalogTeam, Tournament
from boxscore.models import TeamGame
from boxscore.widgets import excel_import
from boxscore.widgets.crud_window import (
    ACTIVE_COLOR,
    REMOVE_COLOR,
    Column,
    CrudWindow,
    FormDialog,
    active_column,
    normalize,
)
from boxscore.widgets.icons import make_icon
from boxscore.widgets.roster_panel import RosterPanel


class TeamFormDialog(FormDialog):
    """Alta o edición de un equipo."""

    def __init__(self, team: CatalogTeam | None, parent: QWidget | None = None):
        super().__init__(i18n.tr("Nuevo equipo" if team is None else "Editar equipo"), parent)
        self.team = team
        t = team or CatalogTeam(0, "")
        self.name = QLineEdit(t.name, maxLength=150)
        self.short_name = QLineEdit(t.short_name, maxLength=100)
        self.short_name.setPlaceholderText(i18n.tr("Ej.: Atléticos"))
        self.abbreviation = QLineEdit(t.abbreviation, maxLength=10)
        self.abbreviation.setPlaceholderText(i18n.tr("Ej.: OAK"))
        self.active = QCheckBox(i18n.tr("Equipo activo"))
        self.active.setChecked(t.is_active)
        form = QFormLayout()
        form.addRow(i18n.tr("Nombre del equipo"), self.name)
        form.addRow(i18n.tr("Nombre corto"), self.short_name)
        form.addRow(i18n.tr("Abreviación"), self.abbreviation)
        form.addRow("", self.active)
        self.finish_layout(form)

    def values(self) -> dict:
        return {"name": " ".join(self.name.text().split()),
                "short_name": " ".join(self.short_name.text().split()),
                "abbreviation": self.abbreviation.text().strip(),
                "is_active": self.active.isChecked()}

    def changes(self) -> dict:
        """Equipo nuevo: todo; si no, sólo los campos que cambiaron."""
        values = self.values()
        if self.team is None:
            return values
        return {k: v for k, v in values.items() if v != getattr(self.team, k)}

    def error(self) -> str:
        values = self.values()
        if not values["name"]:
            return i18n.tr("Escribe el nombre del equipo.")
        if not values["short_name"]:
            return i18n.tr("Escribe el nombre corto.")
        if not values["abbreviation"]:
            return i18n.tr("Escribe la abreviación.")
        return ""


class RosterDialog(QDialog):
    """Roster de un equipo en un torneo: a la izquierda sus jugadores (la misma
    tabla de la pestaña Roster: editar y dar de baja) y a la derecha los que se
    pueden agregar (activos y sin equipo en ese torneo)."""

    def __init__(self, window: TeamsWindow, team: CatalogTeam):
        super().__init__(window)
        self.catalog = window
        self.client = window.client
        self.team = team
        self.available: list[CatalogPlayer] = []
        self.enrolled = False
        self.setObjectName("crudWindow")
        self.setWindowTitle(i18n.tr("Roster de {team}").format(team=team.name))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1120, 640)

        self.tournament_combo = QComboBox(objectName="tournamentCombo")
        for t in window.tournaments:
            self.tournament_combo.addItem(t.name, t.id)
        index = self.tournament_combo.findData(window.tournament_id)
        self.tournament_combo.setCurrentIndex(max(index, 0))
        self.tournament_combo.setMinimumContentsLength(24)
        self.tournament_combo.activated.connect(lambda *_: self.load())
        self.tournament_combo.setEnabled(bool(window.tournaments))

        self.panel = RosterPanel(TeamGame(name=team.name, team_id=team.id))
        self.panel.backend = self._backend
        self.panel.warn = self._roster_warn
        self.panel.roster_changed.connect(self._on_roster_changed)
        for button in self.panel.findChildren(QPushButton):
            button.setAutoDefault(False)

        self.available_label = QLabel(objectName="selectorLabel")
        self.search = QLineEdit(objectName="crudSearch")
        self.search.setPlaceholderText(i18n.tr("Buscar jugador disponible…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._fill_available())
        self.list = QListWidget(objectName="availableList")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setAlternatingRowColors(True)
        self.list.itemDoubleClicked.connect(lambda item: self.add_players([item.data(Qt.ItemDataRole.UserRole)]))
        self.list.itemSelectionChanged.connect(self._refresh_add_button)
        self.add_button = QPushButton(i18n.tr("Agregar al roster"), objectName="addRelieverButton")
        self.add_button.setIcon(make_icon("left", ACTIVE_COLOR))
        self.add_button.setAutoDefault(False)
        self.add_button.clicked.connect(lambda: self.add_players(self.selected_ids()))
        hint = QLabel(i18n.tr("Se muestran los jugadores activos que no están en el roster de ningún "
                              "equipo de este torneo. Doble clic para agregar a uno, o selecciona "
                              "varios."), objectName="crudNote")
        hint.setWordWrap(True)

        top = QHBoxLayout()
        top.addWidget(QLabel(team.name, objectName="crudTitle"))
        top.addStretch(1)
        top.addWidget(QLabel(i18n.tr("Torneo"), objectName="selectorLabel"))
        top.addWidget(self.tournament_combo)
        right = QVBoxLayout()
        right.setContentsMargins(0, 8, 0, 0)
        right.setSpacing(8)
        right.addWidget(self.available_label)
        right.addWidget(self.search)
        right.addWidget(self.list, 1)
        right.addWidget(self.add_button)
        right.addWidget(hint)
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self.panel)
        columns.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.addLayout(top)
        layout.addLayout(columns, 1)

    # ---------------------------------------------------------------- datos
    @property
    def tournament_id(self) -> int | None:
        return self.tournament_combo.currentData()

    def _backend(self):
        if self.client.session is None:
            return i18n.tr("Inicia sesión para ver el roster.")
        if self.tournament_id is None:
            return i18n.tr("No hay torneos activos.")
        if not self.enrolled:
            return i18n.tr("{team} no está inscrito en este torneo. Los equipos se inscriben en "
                           "eljuegoperfecto.com.").format(team=self.team.name)
        return self.client, self.tournament_id

    def load(self) -> None:
        """Roster y jugadores disponibles en el torneo elegido."""
        self.panel.roster, self.panel._loaded_key = None, None  # nada del torneo anterior
        self.available, self.enrolled = [], False
        if self.tournament_id is not None:
            teams = self.catalog.call(self.client.tournament_teams, self.tournament_id) or []
            self.enrolled = self.team.id in {t.id for t in teams}
        self.panel.reload(force=True)   # consulta los disponibles al terminar
        self._fill_available()

    def _on_roster_changed(self, *_) -> None:
        players = self.catalog.call(self.client.available_players, self.tournament_id, self.team.id)
        self.available = players or []
        self._fill_available()

    def add_players(self, player_ids: list[int]) -> bool:
        """Da de alta a los jugadores en el roster del equipo."""
        if not player_ids or not self.enrolled:
            return False
        if not self.catalog.run(self.client.add_roster_players, self.tournament_id, self.team.id,
                                player_ids):
            return False
        self.catalog.changed = True
        self.panel.reload(force=True)
        self.panel.note.setText(i18n.tr("Se agregaron {n} al roster.").format(n=len(player_ids)))
        return True

    def selected_ids(self) -> list[int]:
        return [item.data(Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()]

    def _fill_available(self) -> None:
        words = normalize(self.search.text()).split()
        self.list.clear()
        for p in self.available:
            if all(w in normalize(f"{p.name} {p.curp}") for w in words):
                item = QListWidgetItem(p.name)
                item.setData(Qt.ItemDataRole.UserRole, p.id)
                item.setToolTip(p.curp)
                self.list.addItem(item)
        self.available_label.setText(
            i18n.tr("Jugadores disponibles ({n})").format(n=len(self.available)))
        self._refresh_add_button()

    def _refresh_add_button(self) -> None:
        self.add_button.setEnabled(bool(self.list.selectedItems()))

    def _roster_warn(self, title: str, text: str) -> None:
        self.catalog.warn(title, text)
        if self.client.session is None:  # la sesión expiró
            self.reject()
            self.catalog.reject()


class TeamsWindow(CrudWindow):
    TITLE = "Equipos"

    def __init__(self, client, parent: QWidget | None = None,
                 tournaments: list[Tournament] | None = None, tournament_id: int | None = None):
        """``tournament_id``: torneo con el que se abre el roster (el elegido arriba)."""
        self.tournaments = tournaments or []
        self.tournament_id = tournament_id
        super().__init__(client, parent)

    def columns(self) -> list[Column]:
        return [
            Column("ID", lambda t: str(t.id), 60, center=True, sort=lambda t: t.id),
            Column("Equipo", lambda t: t.name),
            Column("Nombre corto", lambda t: t.short_name or "—", 170),
            Column("Abreviación", lambda t: t.abbreviation or "—", 110, center=True),
            Column("Propietario", lambda t: t.owner or "—", 170),
            active_column(),
        ]

    def fetch(self) -> list[CatalogTeam] | None:
        return self.call(self.client.teams)

    def page_menu(self, menu: QMenu) -> None:
        self.add_action(menu, "plus", "Nuevo", self.new_team)
        menu.addSeparator()
        self.add_action(menu, "down", "Descargar plantilla",
                        lambda: excel_import.download_template(
                            self, "teams", "plantilla_equipos.xlsx"))
        self.add_action(menu, "up", "Cargar plantilla", lambda: excel_import.import_teams(self))

    def row_menu(self, row: CatalogTeam, menu: QMenu) -> None:
        self.add_action(menu, "edit", "Editar", lambda: self.edit_team(row))
        self.add_action(menu, "players", "Roster", lambda: self.open_roster(row))
        menu.addSeparator()
        self.add_action(menu, "remove", "Eliminar", lambda: self.delete_team(row), REMOVE_COLOR)

    def open_row(self, row: CatalogTeam) -> None:
        self.edit_team(row)

    def new_team(self) -> None:
        self.edit_form(TeamFormDialog(None, self), self.save_form)

    def edit_team(self, team: CatalogTeam) -> None:
        self.edit_form(TeamFormDialog(team, self), self.save_form)

    def save_form(self, dialog: TeamFormDialog) -> bool:
        """Guarda lo capturado; False si el sitio no lo aceptó."""
        team, changes = dialog.team, dialog.changes()
        if team is not None and not changes:
            return True
        if team is None:
            team = self.call(self.client.create_team, changes)
        else:
            team = self.call(self.client.update_team, team.id, changes)
        if team is None:
            return False
        self.saved(i18n.tr("Se guardó {name}.").format(name=team.name))
        return True

    def delete_team(self, team: CatalogTeam) -> None:
        if self.confirm_delete(team.name) and self.run(self.client.delete_team, team.id):
            self.saved(i18n.tr("Se eliminó {name}.").format(name=team.name))

    def open_roster(self, team: CatalogTeam) -> None:
        dialog = RosterDialog(self, team)
        dialog.load()
        # Editar o dar de baja también cambia lo que ofrece el scorecard.
        dialog.panel.roster_changed.connect(lambda *_: setattr(self, "changed", True))
        dialog.exec()
        dialog.deleteLater()
