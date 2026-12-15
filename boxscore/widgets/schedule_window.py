"""Ventana Calendario: los partidos del torneo elegido, por jornada, y la edición
de cada uno (equipos que se enfrentan, fecha, hora y estado)."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QDate, QLocale, QTime
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFormLayout,
    QLabel,
    QMenu,
    QTimeEdit,
    QWidget,
)

from boxscore import i18n
from boxscore.ejp_api import CatalogTeam, ScheduledGame, Tournament
from boxscore.widgets.crud_window import Column, CrudWindow, FormDialog

# Estado que marca el organizador (los mismos del sitio).
STATUSES = {
    "scheduled": "Automático (según el marcador)",
    "in_progress": "En juego",
    "final": "Final",
    "postponed": "Pospuesto",
    "suspended": "Suspendido",
    "cancelled": "Cancelado",
}


def date_text(date: str) -> str:
    """'2026-12-08' -> 'mar 08 de dic' / 'Tue 08 Dec'."""
    day = QDate.fromString(date, "yyyy-MM-dd")
    if not day.isValid():
        return date or "—"
    if i18n.language() == i18n.EN:
        return QLocale(QLocale.Language.English).toString(day, "ddd dd MMM")
    locale = QLocale(QLocale.Language.Spanish, QLocale.Country.Mexico)
    return locale.toString(day, "ddd dd 'de' MMM").replace(".", "")


class GameFormDialog(FormDialog):
    """Edita un partido del calendario."""

    def __init__(self, game: ScheduledGame, teams: list[CatalogTeam],
                 parent: QWidget | None = None):
        super().__init__(i18n.tr("Editar partido"), parent)
        self.game = game
        # Un equipo que ya no está inscrito sigue apareciendo en su partido.
        options = {t.id: t for t in [*teams, game.away, game.home]}
        self.away, self.home = QComboBox(), QComboBox()
        for combo, current in ((self.away, game.away), (self.home, game.home)):
            for team in options.values():
                combo.addItem(team.name, team.id)
            combo.setCurrentIndex(combo.findData(current.id))
        self.date = QDateEdit(calendarPopup=True)
        self.date.setDisplayFormat("yyyy-MM-dd")
        day = QDate.fromString(game.date, "yyyy-MM-dd")
        self.date.setDate(day if day.isValid() else QDate.currentDate())
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setTime(QTime.fromString(game.time or "00:00", "HH:mm"))
        self.status = QComboBox()
        for code, text in STATUSES.items():
            self.status.addItem(i18n.tr(text), code)
        self.status.setCurrentIndex(max(self.status.findData(game.status), 0))

        form = QFormLayout()
        form.addRow(QLabel(i18n.tr("Partido #{number} · Jornada {matchday}").format(
            number=game.game_number, matchday=game.matchday), objectName="crudNote"))
        form.addRow(i18n.tr("Visitante"), self.away)
        form.addRow(i18n.tr("Local"), self.home)
        form.addRow(i18n.tr("Fecha"), self.date)
        form.addRow(i18n.tr("Hora"), self.time)
        form.addRow(i18n.tr("Estado"), self.status)
        self.finish_layout(form)

    def values(self) -> dict:
        return {"away_team_id": self.away.currentData(), "home_team_id": self.home.currentData(),
                "scheduled_at": f"{self.date.date().toString('yyyy-MM-dd')} "
                                f"{self.time.time().toString('HH:mm')}",
                "status": self.status.currentData()}

    def has_changes(self) -> bool:
        g = self.game
        return self.values() != {"away_team_id": g.away.id, "home_team_id": g.home.id,
                                 "scheduled_at": g.scheduled_at, "status": g.status}

    def teams_changed(self) -> bool:
        values = self.values()
        return (values["away_team_id"], values["home_team_id"]) != (self.game.away.id,
                                                                    self.game.home.id)

    def error(self) -> str:
        if self.away.currentData() == self.home.currentData():
            return i18n.tr("El equipo local debe ser distinto al visitante.")
        return ""


class ScheduleWindow(CrudWindow):
    TITLE = "Calendario"
    SIZE = (1080, 680)
    SORTABLE = False  # van por jornada y fecha

    def __init__(self, client, parent: QWidget | None = None,
                 tournaments: list[Tournament] | None = None, tournament_id: int | None = None,
                 open_game_id: int | None = None):
        """``open_game_id``: el partido abierto en el scorecard (si cambian sus
        equipos se avisa, porque se vuelve a cargar)."""
        self.teams: list[CatalogTeam] = []
        self.open_game_id = open_game_id
        self.open_game_changed = False
        self._games_in_series: Counter = Counter()
        super().__init__(client, parent)
        self.tournament_combo = QComboBox(objectName="tournamentCombo")
        for t in tournaments or []:
            self.tournament_combo.addItem(t.name, t.id)
        self.tournament_combo.setCurrentIndex(
            max(self.tournament_combo.findData(tournament_id), 0))
        self.tournament_combo.setEnabled(bool(tournaments))
        self.tournament_combo.setMinimumContentsLength(22)
        self.tournament_combo.activated.connect(lambda *_: self.reload())
        self.team_filter = QComboBox()
        self.team_filter.setMinimumContentsLength(20)
        self.team_filter.activated.connect(lambda *_: self.refresh())
        self.search.setFixedWidth(180)
        at = self.top.indexOf(self.search)
        self.top.insertWidget(at, QLabel(i18n.tr("Torneo"), objectName="selectorLabel"))
        self.top.insertWidget(at + 1, self.tournament_combo)
        self.top.insertWidget(at + 2, self.team_filter)
        self._fill_team_filter()

    @property
    def tournament_id(self) -> int | None:
        return self.tournament_combo.currentData()

    def columns(self) -> list[Column]:
        return [
            Column("#", lambda g: str(g.game_number), 46, center=True),
            Column("Fecha", lambda g: date_text(g.date), 120),
            Column("Hora", lambda g: "—" if g.time in ("", "00:00") else g.time, 64, center=True),
            Column("Visitante", lambda g: g.away.name),
            Column("Local", lambda g: g.home.name),
            Column("Juego", self._series_text, 70, center=True),
            Column("Estado", lambda g: "—" if g.status == "scheduled"
                   else i18n.tr(STATUSES.get(g.status, g.status)), 96, center=True),
            Column("Resultado", self._score_text, 84, center=True),
        ]

    def _series_text(self, game: ScheduledGame) -> str:
        return i18n.tr("{n} de {total}").format(
            n=game.series_game, total=self._games_in_series[(game.matchday, game.series)])

    @staticmethod
    def _score_text(game: ScheduledGame) -> str:
        if not game.has_score:
            return "—"
        return f"{game.away_score or 0} - {game.home_score or 0}"

    def group_of(self, game: ScheduledGame) -> str:
        days = [g.date for g in self.rows if g.matchday == game.matchday and g.date]
        dates = " – ".join(date_text(d) for d in dict.fromkeys((min(days), max(days)))) if days else ""
        text = i18n.tr("Jornada {matchday} · Vuelta {round}").format(
            matchday=game.matchday, round=game.round)
        return f"{text} · {dates}" if dates else text

    def fetch(self) -> list[ScheduledGame] | None:
        if self.tournament_id is None:
            return []
        games = self.call(self.client.schedule, self.tournament_id)
        teams = None if games is None else self.call(self.client.tournament_teams, self.tournament_id)
        if games is None or teams is None:
            self.rows, self.teams = [], []  # no deja el calendario de otro torneo
            self._fill_team_filter()
            self.refresh()
            return None
        self.teams = teams
        self._games_in_series = Counter((g.matchday, g.series) for g in games)
        self._fill_team_filter()
        return games

    def _fill_team_filter(self) -> None:
        current = self.team_filter.currentData()
        self.team_filter.clear()
        self.team_filter.addItem(i18n.tr("Todos los equipos"), None)
        for team in self.teams:
            self.team_filter.addItem(team.name, team.id)
        self.team_filter.setCurrentIndex(max(self.team_filter.findData(current), 0))

    def filter_rows(self, rows: list[ScheduledGame]) -> list[ScheduledGame]:
        team_id = self.team_filter.currentData()
        return rows if team_id is None else [g for g in rows if team_id in (g.away.id, g.home.id)]

    def row_menu(self, row: ScheduledGame, menu: QMenu) -> None:
        self.add_action(menu, "edit", "Editar", lambda: self.edit_game(row))

    def open_row(self, row: ScheduledGame) -> None:
        self.edit_game(row)

    def edit_game(self, game: ScheduledGame) -> None:
        self.edit_form(GameFormDialog(game, self.teams, self), self.save_form)

    def save_form(self, dialog: GameFormDialog) -> bool:
        """Guarda el partido; False si el sitio no lo aceptó o no se confirmó."""
        game = dialog.game
        if not dialog.has_changes():
            return True
        is_open = game.id == self.open_game_id
        if dialog.teams_changed() and (is_open or game.has_score) and not self.confirm(
                i18n.tr("Cambiar equipos"), self._teams_warning(is_open), i18n.tr("Guardar")):
            return False
        if not self.run(self.client.update_scheduled_game, self.tournament_id, game.id,
                        dialog.values()):
            return False
        if is_open and dialog.teams_changed():
            self.open_game_changed = True
        self.saved(i18n.tr("Se guardó el partido #{number}.").format(number=game.game_number))
        return True

    @staticmethod
    def _teams_warning(is_open: bool) -> str:
        text = i18n.tr("Si un equipo sale del partido, el bateo capturado de ese equipo se borra "
                       "en eljuegoperfecto.com.")
        if is_open:
            text += "\n\n" + i18n.tr("Este partido está abierto en el scorecard: al cerrar el "
                                     "calendario se volverá a cargar desde el sitio.")
        return text
