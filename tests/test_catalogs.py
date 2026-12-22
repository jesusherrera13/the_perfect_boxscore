"""Menús Jugadores, Equipos y Calendario: CRUD contra la API del sitio."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QDate, QEvent, QObject, QTime
from PySide6.QtWidgets import QApplication, QWidget

from boxscore import i18n
from boxscore.ejp_api import (
    ApiError,
    CatalogPlayer,
    CatalogTeam,
    EjpClient,
    ImportRow,
    RosterEntry,
    ScheduledGame,
    Session,
    TeamInfo,
    TeamRoster,
    Tournament,
)
from boxscore.main_window import MainWindow
from boxscore.widgets import excel_import
from boxscore.widgets.players_window import PlayerFormDialog, PlayersWindow
from boxscore.widgets.schedule_window import GameFormDialog, ScheduleWindow
from boxscore.widgets.teams_window import RosterDialog, TeamFormDialog, TeamsWindow
from tests.test_ejp import FakeClient, logged_window


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def spanish():
    i18n.set_language(i18n.ES)
    yield
    i18n.set_language(i18n.ES)


# ------------------------------------------------------------ API (HTTP real)
PLAYER_JSON = {"id": 7, "first_name": "José", "last_name": "Pérez", "second_last_name": None,
               "curp": None, "birthdate": "1990-01-02", "is_active": True,
               "user": {"id": 5, "name": "Luis"}, "photo_url": None}
TEAM_A = {"id": 10, "name": "Venados", "short_name": "Ven", "abbreviation": "MAZ"}
TEAM_B = {"id": 20, "name": "Tomateros", "short_name": "Tom", "abbreviation": "CUL"}


def game_json(gid, matchday, when, **extra):
    return {"id": gid, "game_number": gid, "matchday": matchday, "round": 1, "series": gid,
            "series_game": 1, "away_team": TEAM_A, "home_team": TEAM_B, "scheduled_at": when,
            "status": "scheduled", "away_score": None, "home_score": None, **extra}


class CatalogApi(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def _reply(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        multipart = self.headers.get("Content-Type", "").startswith("multipart/")
        body = raw if multipart else json.loads(raw) if raw else None
        CatalogApi.seen.append((self.command, self.path, body))
        replies = {
            ("GET", "/api/players"): [PLAYER_JSON],
            ("POST", "/api/players"): PLAYER_JSON,
            ("PUT", "/api/players/7"): PLAYER_JSON | {"is_active": False},
            ("DELETE", "/api/players/7"): {"message": "ok"},
            ("GET", "/api/teams"): [TEAM_A | {"is_active": True}],
            ("POST", "/api/players/import/preview"): {
                "rows": [{"row": 2, "action": "skip", "errors": ["Falta la CURP."]}]},
            ("GET", "/api/tournaments/1/games"): {"games": [
                game_json(2, 2, "2026-12-15 19:00:00"), game_json(1, 1, "2026-12-08 19:00:00")]},
            ("PUT", "/api/tournaments/1/games/1"): {},
            ("POST", "/api/tournaments/1/teams/10/players"): {"roster": []},
        }
        payload = replies.get((self.command, self.path))
        content = (b"PK-xlsx" if self.path == "/api/teams/template"
                   else json.dumps(payload or {"message": "El registro solicitado no existe."}).encode())
        self.send_response(404 if payload is None and content[:2] != b"PK" else 200)
        self.end_headers()
        self.wfile.write(content)

    do_GET = do_POST = do_PUT = do_DELETE = _reply


@pytest.fixture
def client():
    CatalogApi.seen = []
    httpd = HTTPServer(("127.0.0.1", 0), CatalogApi)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    client = EjpClient(f"http://127.0.0.1:{httpd.server_port}/api")
    client.session = Session("1|abc", 5, "Luis")
    yield client
    httpd.shutdown()


def test_client_catalog_calls(client):
    player = client.players()[0]
    assert (player.name, player.birthdate, player.owner) == ("José Pérez", "1990-01-02", "Luis")
    assert client.create_player({"first_name": "José"}).id == 7
    assert not client.update_player(7, {"is_active": False}).is_active
    assert CatalogApi.seen[-1] == ("PUT", "/api/players/7", {"is_active": False})
    client.delete_player(7)
    assert CatalogApi.seen[-1][:2] == ("DELETE", "/api/players/7")
    assert client.teams()[0].abbreviation == "MAZ"
    with pytest.raises(ApiError, match="no existe"):
        client.delete_team(99)

    games = client.schedule(1)
    assert [(g.id, g.date, g.time) for g in games] == [(1, "2026-12-08", "19:00"),
                                                       (2, "2026-12-15", "19:00")]
    client.update_scheduled_game(1, 1, {"scheduled_at": "2026-12-09 18:00"})
    assert CatalogApi.seen[-1][2] == {"scheduled_at": "2026-12-09 18:00"}
    client.add_roster_players(1, 10, [7])
    assert CatalogApi.seen[-1][2] == {"player_ids": [7]}


def test_client_template_and_import_preview(client):
    assert client.template("teams") == b"PK-xlsx"
    rows = client.preview_players_import("j.csv", b"A,B", skip_identity=True)
    assert rows == [ImportRow("2", "skip", ["Falta la CURP."])]
    body = CatalogApi.seen[-1][2]
    assert b'name="skip_identity_validation"\r\n\r\n1\r\n' in body
    assert b'name="file"; filename="j.csv"' in body and b"A,B" in body
    with pytest.raises(ApiError):
        client.download("file:///etc/hosts")


# ------------------------------------------------------------- ventanas
class CatalogClient(FakeClient):
    """Cliente en memoria."""

    def __init__(self):
        super().__init__()
        self.session = Session("t", 5, "Luis")
        self.calls: list = []
        self.fail: str | None = None
        self.player_rows = [CatalogPlayer(1, "José", "Pérez", curp="PEPJ900101HSLRNS09"),
                            CatalogPlayer(2, "Ángel", "Núñez"),
                            CatalogPlayer(3, "Luis", "Ibarra", is_active=False)]
        self.team_rows = [CatalogTeam(10, "Venados", "Ven", "MAZ"),
                          CatalogTeam(20, "Tomateros", "Tom", "CUL"),
                          CatalogTeam(30, "Charros", "Cha", "JAL")]
        self.roster_ids = {10: [1]}
        self.game_rows = [ScheduledGame(1, 1, 1, 1, 1, 1, *self.team_rows[:2], "2026-12-08 19:00",
                                        away_score=2, home_score=8),
                          ScheduledGame(9, 2, 2, 1, 2, 1, *self.team_rows[:2], "2026-12-15 19:00")]

    def _do(self, *call):
        if self.fail:
            error, self.fail = self.fail, None
            raise ApiError(error)
        self.calls.append(call)

    def players(self):
        return list(self.player_rows)

    def create_player(self, values):
        self._do("create_player", values)
        player = CatalogPlayer(99, values["first_name"], values["last_name"])
        self.player_rows.append(player)
        return player

    def update_player(self, player_id, changes):
        self._do("update_player", player_id, changes)
        return self.player_rows[0]

    def delete_player(self, player_id):
        self._do("delete_player", player_id)
        self.player_rows = [p for p in self.player_rows if p.id != player_id]

    def upload_photo(self, player_id, content):
        self._do("upload_photo", player_id)
        return "http://x/f.webp"

    def teams(self):
        return list(self.team_rows)

    def update_team(self, team_id, changes):
        self._do("update_team", team_id, changes)
        return self.team_rows[0]

    def import_teams(self, name, content):
        from boxscore.ejp_api import ImportResult
        self._do("import_teams", name)
        return ImportResult(1, 2, ["Fila 4: falta el nombre."])

    def tournament_teams(self, tournament_id):
        return self.team_rows[:2]

    def team_roster(self, tournament_id, team_id):
        entries = [RosterEntry(p.id, p.first_name, p.last_name) for p in self.player_rows
                   if p.id in self.roster_ids.get(team_id, [])]
        return TeamRoster(TeamInfo(team_id, "Venados"), entries, season_started=True)

    def available_players(self, tournament_id, team_id):
        taken = {p for ids in self.roster_ids.values() for p in ids}
        return [p for p in self.player_rows if p.is_active and p.id not in taken]

    def add_roster_players(self, tournament_id, team_id, player_ids):
        self._do("add_roster_players", tournament_id, team_id, player_ids)
        self.roster_ids[team_id] += player_ids

    def remove_roster_player(self, tournament_id, team_id, player_id):
        self._do("remove_roster_player", tournament_id, team_id, player_id)
        self.roster_ids[team_id].remove(player_id)
        roster = self.team_roster(tournament_id, team_id)
        roster.movement = "baja"
        return roster

    def schedule(self, tournament_id):
        return list(self.game_rows)

    def update_scheduled_game(self, tournament_id, game_id, values):
        self._do("update_game", tournament_id, game_id, values)


def opened(window, answer=True):
    window.warned, window.asked = [], []
    window.warn = lambda title, text: window.warned.append(text)
    window.confirm = lambda title, text, accept: (window.asked.append(text), answer)[1]
    assert window.reload()
    return window


def menu_texts(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def test_search_ignores_the_owner(app):
    client = CatalogClient()
    for row in client.player_rows + client.team_rows:
        row.owner = "Luis Franco"
    w = opened(PlayersWindow(client))
    w.search.setText("luis")
    assert [p.first_name for p in w.visible_rows] == ["Luis"]
    teams = opened(TeamsWindow(client, None, [Tournament(1, "Liga")], 1))
    teams.search.setText("luis")
    assert teams.visible_rows == []
    assert teams.table.horizontalHeaderItem(4).text() == "Propietario"  # se sigue viendo


def test_players_table_searches_without_accents_and_sorts(app):
    w = opened(PlayersWindow(CatalogClient()))
    assert w.table.rowCount() == 3 and w.note.text() == "3 registros"
    w.search.setText("nunez ang")
    assert [p.id for p in w.visible_rows] == [2] and w.note.text() == "1 de 3 registros"
    w.search.clear()
    w.sort_by(1)
    assert [p.first_name for p in w.visible_rows] == ["Ángel", "José", "Luis"]
    w.sort_by(1)
    assert [p.first_name for p in w.visible_rows] == ["Luis", "José", "Ángel"]
    assert menu_texts(w.actions_button.menu()) == ["Nuevo", "Descargar plantilla", "Cargar plantilla"]
    assert menu_texts(w.build_row_menu(w.rows[0])) == ["Editar", "Eliminar"]


def test_player_create_edit_and_delete(app):
    client = CatalogClient()
    w = opened(PlayersWindow(client))
    form = PlayerFormDialog(None, parent=w)
    assert form.error() == "Escribe el nombre."
    form.first_name.setText("Memo")
    form.last_name.setText("Acosta")
    form.new_photo = b"jpeg"
    client.fail = "Ya tienes un jugador registrado con esa CURP."
    assert not w.save_form(form) and not w.changed        # se puede corregir
    assert w.warned == ["Ya tienes un jugador registrado con esa CURP."]
    assert w.save_form(form) and w.changed
    assert client.calls[0][1] == {"first_name": "Memo", "last_name": "Acosta", "curp": None,
                                  "second_last_name": None, "birthdate": None, "is_active": True}
    assert client.calls[1] == ("upload_photo", 99)
    assert w.table.rowCount() == 4

    form = PlayerFormDialog(w.rows[0], parent=w)
    assert w.save_form(form) and len(client.calls) == 2   # sin cambios no se manda nada
    form.active.setChecked(False)
    assert w.save_form(form)
    assert client.calls[-1] == ("update_player", 1, {"is_active": False})

    w.delete_player(w.rows[0])
    assert "José Pérez" in w.asked[0] and client.calls[-1] == ("delete_player", 1)
    w.confirm = lambda *_: False
    w.delete_player(w.rows[0])
    assert client.calls[-1] == ("delete_player", 1)       # cancelado: no se elimina


def test_team_form_and_import(app, tmp_path, monkeypatch):
    client = CatalogClient()
    w = opened(TeamsWindow(client))
    assert menu_texts(w.build_row_menu(w.rows[0])) == ["Editar", "Roster", "Eliminar"]
    assert TeamFormDialog(None, w).error() == "Escribe el nombre del equipo."
    form = TeamFormDialog(w.rows[0], w)
    form.abbreviation.setText("VEN")
    assert form.error() == "" and w.save_form(form)
    assert client.calls == [("update_team", 10, {"abbreviation": "VEN"})]

    path = tmp_path / "equipos.csv"
    path.write_text("NOMBRE")
    monkeypatch.setattr(excel_import, "pick_file", lambda parent: str(path))
    excel_import.import_teams(w)
    assert client.calls[-1] == ("import_teams", "equipos.csv")
    assert w.note.text().startswith("Carga completada: 1 creados, 2 actualizados.")
    assert w.warned == ["Fila 4: falta el nombre."]


def test_team_roster_adds_and_releases_players(app):
    client = CatalogClient()
    w = opened(TeamsWindow(client, None, [Tournament(1, "Liga")], 1))
    dialog = RosterDialog(w, w.rows[0])
    dialog.panel.confirm = lambda *_: True
    dialog.load()
    assert [e.player_id for e in dialog.panel.entries] == [1]
    assert [p.id for p in dialog.available] == [2]        # activos y sin equipo en el torneo
    assert not dialog.add_button.isEnabled()
    dialog.list.item(0).setSelected(True)
    assert dialog.add_button.isEnabled()
    dialog.add_button.click()
    assert client.calls == [("add_roster_players", 1, 10, [2])] and w.changed
    assert [e.player_id for e in dialog.panel.entries] == [1, 2] and dialog.available == []

    assert dialog.panel.remove_entry(dialog.panel.entries[0])
    assert client.calls[-1] == ("remove_roster_player", 1, 10, 1)
    assert [p.id for p in dialog.available] == [1]        # vuelve a estar disponible


def test_team_outside_tournament_has_no_roster(app):
    w = opened(TeamsWindow(CatalogClient(), None, [Tournament(1, "Liga")], 1))
    dialog = RosterDialog(w, w.rows[2])
    dialog.load()
    assert dialog.panel.entries == [] and not dialog.add_players([1])
    assert "no está inscrito" in dialog.panel.note.text()


def test_schedule_groups_filters_and_edits(app):
    client = CatalogClient()
    w = opened(ScheduleWindow(client, None, [Tournament(1, "Liga")], 1))
    assert [r and r.id for r in w.visible_rows] == [None, 1, None, 9]
    assert w.table.cellWidget(0, 0).text() == "Jornada 1 · Vuelta 1 · mar 08 de dic"
    assert w.table.item(1, 7).text() == "2 - 8" and w.table.item(3, 7).text() == "—"
    assert menu_texts(w.build_row_menu(w.rows[0])) == ["Editar"]
    assert w.actions_button.isHidden()

    form = GameFormDialog(w.rows[1], w.teams, w)
    assert not form.has_changes()
    form.home.setCurrentIndex(form.home.findData(10))
    assert form.error() == "El equipo local debe ser distinto al visitante."
    form.away.setCurrentIndex(form.away.findData(20))     # se invierte la localía
    form.date.setDate(QDate(2026, 12, 20))
    form.time.setTime(QTime(17, 30))
    assert form.error() == "" and w.save_form(form) and w.changed
    assert client.calls == [("update_game", 1, 9, {
        "away_team_id": 20, "home_team_id": 10, "scheduled_at": "2026-12-20 17:30",
        "status": "scheduled"})]
    assert w.asked == []                                  # sin marcador: no hay nada que perder


def test_changing_teams_of_a_played_or_open_game_asks_first(app):
    client = CatalogClient()
    w = opened(ScheduleWindow(client, None, [Tournament(1, "Liga")], 1, open_game_id=9),
               answer=False)
    for game in w.rows:
        form = GameFormDialog(game, client.team_rows, w)
        form.home.setCurrentIndex(form.home.findData(30))
        assert not w.save_form(form)
    assert client.calls == [] and len(w.asked) == 2 and "scorecard" in w.asked[1]
    w.confirm = lambda *_: True
    assert w.save_form(form) and w.open_game_changed


def test_menus_only_with_session_and_translated(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    visible = lambda: [a.text() for a in window.menuBar().actions() if a.isVisible()]  # noqa: E731
    modules = lambda: [a.text() for a in window.modules_menu.actions()]  # noqa: E731
    assert visible() == ["Archivo", "Módulos", "Ayuda"]
    assert modules() == ["Jugadores", "Equipos", "Calendario"]
    i18n.set_language(i18n.EN)
    assert visible()[1] == "Modules"
    assert modules() == ["Players", "Teams", "Schedule"]
    window.logout()
    assert visible() == ["Archivo", "Ayuda"]
    window.close()


def test_opening_modules_does_not_flash_loose_widgets(app):
    """Un control que se muestra antes de tener ventana aparece suelto un instante."""
    shown = []

    class Spy(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                shown.append(obj.objectName() or type(obj).__name__)
            return False

    client = CatalogClient()
    leagues = [Tournament(1, "Liga")]
    spy = Spy()
    app.installEventFilter(spy)
    try:
        players = opened(PlayersWindow(client))
        teams = opened(TeamsWindow(client, None, leagues, 1))
        schedule = opened(ScheduleWindow(client, None, leagues, 1))
        with_photo = CatalogPlayer(1, "José", "Pérez", photo_url="http://x/f.webp")
        form = PlayerFormDialog(with_photo, None, players)
        TeamFormDialog(teams.rows[0], teams)
        RosterDialog(teams, teams.rows[0])
        GameFormDialog(schedule.rows[0], schedule.teams, schedule)
    finally:
        app.removeEventFilter(spy)
    assert shown == []
    assert not players.actions_button.isHidden() and schedule.actions_button.isHidden()
    assert not form.clear_photo_button.isHidden()


def test_site_data_is_reloaded_only_after_changes(app, monkeypatch):
    window = MainWindow(client=CatalogClient())
    window._set_logged_in(True)
    window.load_tournaments()
    window.selector.tournament_combo.setCurrentIndex(1)
    window.select_tournament(1)
    reloaded = []
    monkeypatch.setattr(window, "select_tournament",
                        lambda tid, keep_game=None: reloaded.append(tid))
    changed = []
    monkeypatch.setattr(ScheduleWindow, "exec",
                        lambda self: (setattr(self, "changed", bool(changed)),
                                      setattr(self, "open_game_changed", bool(changed))))
    window.show_schedule()
    assert reloaded == []
    window.select_game(9)
    changed.append(1)
    loaded = []
    monkeypatch.setattr(window, "load_game", lambda detail: loaded.append(detail.info.id))
    window.show_schedule()
    assert reloaded == [1] and loaded == [9]              # el partido abierto se vuelve a cargar
    window.close()


def test_expired_session_closes_catalog(app, monkeypatch):
    client = CatalogClient()
    window = MainWindow(client=client)
    window._set_logged_in(True)

    def expired():
        client.session = None
        raise ApiError("La sesión expiró. Vuelve a iniciar sesión.")
    client.players = expired
    monkeypatch.setattr(PlayersWindow, "_warn", lambda *_: None)
    monkeypatch.setattr(PlayersWindow, "exec", lambda self: pytest.fail("no debe abrirse"))
    window.show_players()
    assert not window.modules_menu.menuAction().isVisible() and window.login_action.isVisible()
    window.close()
