"""Pestaña Roster: consulta, edición (doble clic) y baja de jugadores del roster."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication

from boxscore import i18n
from boxscore.ejp_api import (
    ApiError,
    EjpClient,
    FieldingPosition,
    RosterEntry,
    Session,
    TeamInfo,
    TeamRoster,
)
from boxscore.main_window import MainWindow
from boxscore.models import TeamGame
from boxscore.storage import GameStorage
from boxscore.widgets.roster_panel import RosterEditDialog, RosterPanel
from boxscore.widgets.scorecard_window import BATTING_VIEW, ROSTER_VIEW
from tests.test_ejp import FakeClient, logged_window


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def spanish():
    i18n.set_language(i18n.ES)
    yield
    i18n.set_language(i18n.ES)


def entry_json(pid, first, last, pos=None, pos_id=None, **extra):
    return {"player_id": pid, "first_name": first, "last_name": last, "second_last_name": None,
            "curp": None, "birthdate": None, "position": pos, "position_id": pos_id,
            "added_at": "2026-11-01 10:00:00", "deleted": False, **extra}


# ------------------------------------------------------------ API (HTTP real)
class RosterApi(BaseHTTPRequestHandler):
    seen: list = []
    season_started = True

    def log_message(self, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def _roster(self, players):
        return {"team": {"id": 10, "name": "Venados"}, "season_started": RosterApi.season_started,
                "data": players}

    def do_GET(self):
        RosterApi.seen.append(("GET", self.path, None, self.headers.get("Authorization")))
        if self.path == "/api/boxscore/tournaments/1/teams/10/roster":
            return self._send(200, self._roster([entry_json(1, "Jesús", "Herrera", "2B", 4)]) | {
                "positions": [{"id": 4, "code": "2B", "name": "Segunda base"}]})
        self._send(404, {"message": "El equipo no está inscrito en este torneo."})

    def do_PUT(self):
        body = self._body()
        RosterApi.seen.append(("PUT", self.path, body, self.headers.get("Authorization")))
        if body.get("curp") == "MAL":
            return self._send(422, {"message": "x", "errors": {"curp": ["El campo curp debe tener 18 caracteres."]}})
        return self._send(200, {"data": entry_json(1, body.get("first_name", "Jesús"), "Herrera",
                                                   curp=body.get("curp"))})

    def do_DELETE(self):
        RosterApi.seen.append(("DELETE", self.path, None, self.headers.get("Authorization")))
        return self._send(200, self._roster([]) | {"movement": {
            "movement": "baja", "season_started": RosterApi.season_started,
            "occurred_at": "2026-12-14 20:00:00"}})


@pytest.fixture
def server():
    RosterApi.seen = []
    RosterApi.season_started = True
    httpd = HTTPServer(("127.0.0.1", 0), RosterApi)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/api"
    httpd.shutdown()


def logged_client(url):
    client = EjpClient(url)
    client.session = Session("1|abc", 5, "Jesús")
    return client


def test_client_reads_edits_and_removes_roster_players(server):
    client = logged_client(server)
    roster = client.team_roster(1, 10)
    assert roster.team.name == "Venados" and roster.season_started
    assert [(e.name, e.position, e.position_id) for e in roster.players] == [("Jesús Herrera", "2B", 4)]
    assert roster.positions == [FieldingPosition(4, "2B", "Segunda base")]

    updated = client.update_roster_player(1, 10, 1, {"first_name": "Jesús Manuel",
                                                     "curp": "HEQJ900101HSLRNS09"})
    assert (updated.name, updated.curp) == ("Jesús Manuel Herrera", "HEQJ900101HSLRNS09")
    method, path, body, auth = RosterApi.seen[-1]
    assert (method, path, auth) == ("PUT", "/api/boxscore/tournaments/1/teams/10/roster/1", "Bearer 1|abc")
    assert body == {"first_name": "Jesús Manuel", "curp": "HEQJ900101HSLRNS09"}

    with pytest.raises(ApiError, match="18 caracteres"):
        client.update_roster_player(1, 10, 1, {"curp": "MAL"})

    remaining = client.remove_roster_player(1, 10, 1)
    assert RosterApi.seen[-1][:2] == ("DELETE", "/api/boxscore/tournaments/1/teams/10/roster/1")
    assert remaining.players == [] and remaining.movement == "baja" and remaining.season_started


def test_team_not_in_tournament_gives_server_message(server):
    with pytest.raises(ApiError, match="no está inscrito"):
        logged_client(server).team_roster(1, 99)


# ------------------------------------------------------------- diálogo
def test_edit_dialog_sends_only_what_changed_and_validates(app):
    entry = RosterEntry(1, "Jesús", "Herrera", position_id=4, position="2B")
    dialog = RosterEditDialog(entry, [FieldingPosition(4, "2B", "Segunda base"),
                                      FieldingPosition(6, "SS", "Parador en corto")])
    assert dialog.changes() == {}
    assert dialog.birthdate.text() == "—"  # sin fecha

    dialog.first_name.setText("  Jesús   Manuel ")
    dialog.curp.setText("heqj900101hslrns09")
    dialog.birthdate.setDate(QDate(1990, 1, 1))
    dialog.position.setCurrentIndex(dialog.position.findData(6))
    assert dialog.error() == ""
    assert dialog.changes() == {"first_name": "Jesús Manuel", "curp": "HEQJ900101HSLRNS09",
                                "birthdate": "1990-01-01", "fielding_position_id": 6}

    dialog.position.setCurrentIndex(0)  # (sin posición)
    assert dialog.changes()["fielding_position_id"] is None
    dialog.curp.setText("CORTA")
    assert "18" in dialog.error()
    dialog.last_name.setText(" ")
    assert dialog.error() == "Escribe el apellido paterno."
    dialog._try_accept()
    assert dialog.result() == 0 and dialog.error_label.isVisibleTo(dialog)


# ------------------------------------------------------------- panel (fake)
class RosterClient(FakeClient):
    """FakeClient con roster en el sitio."""

    def __init__(self, season_started=True):
        super().__init__()
        self.season_started = season_started
        self.players = [RosterEntry(1, "Jesús", "Herrera", position="2B", position_id=4),
                        RosterEntry(2, "Luis", "Franco")]
        self.calls = []

    def _roster(self):
        return TeamRoster(TeamInfo(10, "Venados"), list(self.players), self.season_started)

    def team_roster(self, tournament_id, team_id):
        self.calls.append(("GET", tournament_id, team_id))
        roster = self._roster()
        roster.positions = [FieldingPosition(4, "2B", "Segunda base")]
        return roster

    def update_roster_player(self, tournament_id, team_id, player_id, changes):
        self.calls.append(("PUT", tournament_id, team_id, player_id, changes))
        if changes.get("curp") == "DUPLICADA0000000000":
            raise ApiError("El valor del campo curp ya está en uso.", 422)
        for i, p in enumerate(self.players):
            if p.player_id == player_id:
                self.players[i] = RosterEntry(player_id, changes.get("first_name", p.first_name),
                                              p.last_name, curp=changes.get("curp", p.curp),
                                              position=p.position, position_id=p.position_id)
                return self.players[i]

    def remove_roster_player(self, tournament_id, team_id, player_id):
        self.calls.append(("DELETE", tournament_id, team_id, player_id))
        self.players = [p for p in self.players if p.player_id != player_id]
        roster = self._roster()
        roster.movement = "baja"
        return roster


def site_panel(client=None, season_started=True):
    client = client or RosterClient(season_started)
    client.session = Session("t", 5, "Jesús")
    panel = RosterPanel(TeamGame(name="Venados", team_id=10))
    panel.backend = lambda: (client, 1)
    panel.asked, panel.warnings = [], []
    panel.confirm = lambda title, text: (panel.asked.append((title, text)), True)[1]
    panel.warn = lambda title, text: panel.warnings.append(text)
    return panel, client


def test_panel_lists_roster_and_only_reloads_when_asked(app):
    panel, client = site_panel()
    panel.reload()
    assert panel.table.rowCount() == 2
    assert [panel.table.item(r, 1).text() for r in range(2)] == ["Jesús Herrera", "Luis Franco"]
    assert panel.table.item(0, 2).text() == "2B" and panel.table.item(1, 2).text() == "—"
    assert panel.table.cellWidget(0, 5) is not None  # botones Editar y Quitar
    assert "baja" in panel.season_label.text()
    panel.reload()
    assert len(client.calls) == 1  # mismo torneo y equipo: no vuelve a consultar
    panel.reload(force=True)
    assert len(client.calls) == 2


def test_panel_without_session_or_site_team_explains(app):
    panel = RosterPanel(TeamGame(name="Venados", team_id=10))
    panel.backend = lambda: "Inicia sesión para ver el roster."
    panel.reload()
    assert panel.table.rowCount() == 0 and panel.note.text() == "Inicia sesión para ver el roster."
    assert not panel.reload_button.isEnabled()

    panel, client = site_panel()
    panel.team.team_id = None  # partido capturado a mano
    panel.reload()
    assert client.calls == [] and "eljuegoperfecto.com" in panel.note.text()


def test_double_click_edits_and_updates_the_row(app):
    panel, client = site_panel()
    panel.reload()
    changed = []
    panel.roster_changed.connect(lambda team_id, entries: changed.append((team_id, entries)))
    opened = []
    panel.open_editor = lambda entry: (opened.append(entry.player_id), {"first_name": "Jesús Manuel"})[1]
    panel.table.cellDoubleClicked.emit(0, 1)
    assert opened == [1]
    assert client.calls[-1] == ("PUT", 1, 10, 1, {"first_name": "Jesús Manuel"})
    assert panel.table.item(0, 1).text() == "Jesús Manuel Herrera"
    assert changed[-1][0] == 10 and changed[-1][1][0].name == "Jesús Manuel Herrera"

    panel.open_editor = lambda entry: None  # Cancelar: no se manda nada
    panel.edit_row(0)
    assert len([c for c in client.calls if c[0] == "PUT"]) == 1


def test_edit_error_is_shown_and_row_kept(app):
    panel, client = site_panel()
    panel.reload()
    assert not panel.save_changes(panel.entries[1], {"curp": "DUPLICADA0000000000"})
    assert panel.warnings == ["El valor del campo curp ya está en uso."]
    assert panel.table.item(1, 1).text() == "Luis Franco"


def test_remove_after_season_started_warns_it_is_a_release(app):
    panel, client = site_panel(season_started=True)
    panel.reload()
    assert panel.remove_entry(panel.entries[0])
    title, text = panel.asked[0]
    assert title == "Dar de baja"
    assert "Jesús Herrera será dado de baja del roster de Venados" in text
    assert client.calls[-1] == ("DELETE", 1, 10, 1)
    assert [e.name for e in panel.entries] == ["Luis Franco"] and panel.table.rowCount() == 1
    assert panel.note.text() == "Jesús Herrera fue dado de baja."
    assert panel.roster.positions  # se conservan para el siguiente Editar


def test_remove_before_season_only_asks_and_can_be_cancelled(app):
    panel, client = site_panel(season_started=False)
    panel.reload()
    panel.confirm = lambda title, text: (panel.asked.append((title, text)), False)[1]
    assert not panel.remove_entry(panel.entries[0])
    assert panel.asked == [("Quitar del roster", "¿Quitar a Jesús Herrera del roster de Venados?")]
    assert all(c[0] != "DELETE" for c in client.calls) and panel.table.rowCount() == 2

    panel.confirm = lambda title, text: True
    assert panel.remove_entry(panel.entries[0])
    assert panel.note.text() == "Jesús Herrera salió del roster."


# ------------------------------------------------------------- ventana
def test_roster_tab_in_window_loads_and_updates_saved_rosters(app, tmp_path, monkeypatch):
    window, storage = logged_window(tmp_path, monkeypatch)
    client = RosterClient()
    client.session = window.client.session
    window.client = client
    window.select_tournament(1)
    window.select_game(9)
    sc = window.scorecard
    assert sc.view_tabs.count() == 3 and sc.view_tabs.tabText(ROSTER_VIEW) == "Roster"
    assert sc.roster_count.text() == "–"

    window.show()
    sc.view_tabs.setCurrentIndex(ROSTER_VIEW)
    app.processEvents()
    assert sc.roster_stack.isVisible() and not sc.stack.isVisible()
    assert not window.editor_stack.isVisible()  # sin captura de jugada
    assert sc.roster_stack.currentWidget() is window.away_roster
    assert ("GET", 1, 10) in client.calls
    assert window.away_roster.table.rowCount() == 2 and sc.roster_count.text() == "2"

    window.away_roster.confirm = lambda *a: True
    window.away_roster.remove_entry(window.away_roster.entries[1])
    assert sc.roster_count.text() == "1"
    # El scorecard deja de ofrecer al jugador dado de baja.
    assert [p.name for p in window.rosters.players(10)] == ["Jesús Herrera"]
    assert [p.name for p in window.away_table.roster] == ["Jesús Herrera"]

    sc.view_tabs.setCurrentIndex(BATTING_VIEW)
    assert window.editor_stack.isVisible() and not sc.roster_stack.isVisible()
    window.close()


def test_roster_tab_without_session_says_to_log_in(app):
    window = MainWindow(client=FakeClient())
    window.scorecard.view_tabs.setCurrentIndex(ROSTER_VIEW)
    app.processEvents()
    assert "Inicia sesión" in window.away_roster.note.text()
    window.close()


def test_roster_tab_title_follows_language(app):
    window = MainWindow(storage=None, client=FakeClient())
    window.set_language(i18n.EN)
    assert window.scorecard.view_tabs.tabText(ROSTER_VIEW) == "Roster"
    assert window.away_roster.table.horizontalHeaderItem(4).text() == "Born"
    window.close()


def test_saved_game_keeps_roster_view_out_of_storage(app, tmp_path):
    # La vista Roster no cambia lo que se guarda del partido.
    storage = GameStorage(tmp_path / "partido.json")
    window = MainWindow(storage, client=FakeClient())
    window.scorecard.view_tabs.setCurrentIndex(ROSTER_VIEW)
    window.save()
    assert storage.load() is not None
    window.close()
