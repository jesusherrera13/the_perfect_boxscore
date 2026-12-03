"""Login con eljuegoperfecto.com, Torneo/Partido y rosters en el scorecard."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox

from boxscore.ejp_api import (
    ApiError,
    EjpClient,
    GameDetail,
    GameInfo,
    RosterPlayer,
    Session,
    TeamInfo,
    Tournament,
)
from boxscore.main_window import MainWindow, game_team
from boxscore.rosters import RosterStore
from boxscore.storage import GameStorage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------ API (HTTP real)
class FakeApi(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        FakeApi.seen.append((self.path, dict(self.headers), body))
        if self.headers.get("X-Client") != "the-perfect-boxscore":
            return self._send(403, {"message": "Cliente no autorizado"})
        if self.path == "/api/boxscore/login":
            if body.get("password") != "secreto":
                return self._send(401, {"success": False, "message": "Usuario o contraseña incorrectos"})
            return self._send(200, {"success": True, "token": "1|abc",
                                    "user": {"id": 5, "name": "Jesús", "email": "j@x.mx"}})
        if self.path == "/api/boxscore/logout":
            return self._send(200, {"success": True})
        self._send(404, {"message": "Not Found"})

    def do_GET(self):
        FakeApi.seen.append((self.path, dict(self.headers), None))
        if self.headers.get("Authorization") != "Bearer 1|abc":
            return self._send(401, {"message": "Unauthenticated."})
        if self.path == "/api/boxscore/tournaments":
            return self._send(200, {"data": [{"id": 1, "name": "Liga", "total_innings": 9}]})
        if self.path == "/api/boxscore/games/9":
            return self._send(200, {"data": GAME_JSON})
        self._send(404, {"message": "Not Found"})


GAME_JSON = {
    "id": 9, "tournament_id": 1, "game_number": 1, "game_date": "2026-12-05 19:00",
    "status_name": "Final", "away_errors": 2, "home_errors": 0,
    "away_team": {"id": 10, "name": "Venados"}, "home_team": {"id": 20, "name": "Tomateros"},
    "away": {
        "team": {"id": 10, "name": "Venados"},
        "roster": [{"player_id": 1, "name": "Jesús Herrera", "number": "7", "position": "2B"},
                   {"player_id": 2, "name": "Luis Franco", "number": "10", "position": "SS"},
                   {"player_id": 3, "name": "Jimmy Patrón", "number": "8", "position": "C"}],
        "batting": [
            {"player_id": 1, "name": "Jesús Herrera", "batting_order": 1, "sub_order": 0,
             "position": "2B", "ab": 3, "h": 2, "plays": [
                 {"inning": 1, "sequence": 1, "result": "1B", "notation": "9", "bases": 2,
                  "out_on_base": True, "out_type": "PK", "out_notation": "1-3",
                  "stolen_bases": "2"},
                 {"inning": 3, "sequence": 1, "result": "KS"},
                 {"inning": 5, "sequence": 1, "result": "HR", "rbi": 1, "bases": 4,
                  "scored": True}]},
            {"player_id": 2, "name": "Luis Franco", "batting_order": 2, "sub_order": 0,
             "position": "SS", "ab": 4, "h": 1},
            {"player_id": None, "name": "Emergente", "batting_order": 2, "sub_order": 1,
             "entered_inning": 7, "position": None, "ab": 1},
        ],
    },
    "home": {"team": {"id": 20, "name": "Tomateros"},
             "roster": [{"player_id": 4, "name": "Yobi Mora", "number": "25", "position": "1B"}],
             "batting": []},
}


@pytest.fixture
def server():
    FakeApi.seen = []
    httpd = HTTPServer(("127.0.0.1", 0), FakeApi)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/api"
    httpd.shutdown()


def test_login_and_queries_send_client_header_and_token(server):
    client = EjpClient(server)
    session = client.login("jesus", "secreto")
    assert (session.user_name, session.token) == ("Jesús", "1|abc")
    path, headers, body = FakeApi.seen[0]
    assert path == "/api/boxscore/login"
    assert headers["X-Client"] == "the-perfect-boxscore"
    assert body == {"usuario": "jesus", "password": "secreto"}

    assert [t.name for t in client.tournaments()] == ["Liga"]
    detail = client.game(9)
    assert detail.info.label() == "J1 · 2026-12-05 19:00 · Venados @ Tomateros (Final)"
    assert detail.away.batting[0].stats["h"] == 2
    assert detail.away.roster[0].label() == "#7 Jesús Herrera (2B)"

    client.logout()
    assert client.session is None
    assert FakeApi.seen[-1][0] == "/api/boxscore/logout"


def test_login_error_shows_server_message(server):
    client = EjpClient(server)
    with pytest.raises(ApiError, match="Usuario o contraseña incorrectos"):
        client.login("jesus", "mala")
    assert client.session is None


def test_expired_token_clears_session(server):
    client = EjpClient(server)
    client.session = Session("vencido", 5, "Jesús")
    with pytest.raises(ApiError, match="sesión expiró"):
        client.tournaments()
    assert client.session is None


def test_unreachable_server():
    with pytest.raises(ApiError, match="No se pudo conectar"):
        EjpClient("http://127.0.0.1:1/api").login("a", "b")


# ------------------------------------------------------------------ rosters
def test_roster_store_roundtrip_and_lookup_by_name(tmp_path):
    store = RosterStore(tmp_path / "rosters.json")
    store.update(10, "Venados", [RosterPlayer(1, "Jesús Herrera", "7", "2B")])
    store.save()
    again = RosterStore(tmp_path / "rosters.json")
    assert again.players(10)[0].name == "Jesús Herrera"
    assert again.players(None, "  venados ")[0].number == "7"
    assert again.players(99, "Otro") == []


def test_game_team_builds_lineup_with_subs():
    detail = GameDetail.from_dict(GAME_JSON)
    team = game_team(detail.away, detail.info.away_errors)
    assert team.team_id == 10 and team.name == "Venados" and team.errors == 2
    assert [b.name for b in team.lineup[1]] == ["Luis Franco", "Emergente"]
    sub = team.lineup[1][1]
    assert (sub.player_id, sub.entered_inning) == (None, 7)
    assert team.lineup[0][0].player_id == 1
    assert team.lineup[2][0].name == ""


def test_game_team_loads_plays_with_server_codes():
    team = game_team(GameDetail.from_dict(GAME_JSON).away)
    plays = team.lineup[0][0].plays
    single = plays[1]
    assert (single.result, single.notation, single.reached) == ("1B", "9", 2)
    assert single.out_on_base and single.picked_off and single.pickoff_label() == "PK 1-3"
    assert single.stolen_bases == {2}
    assert plays[3].result == "K"                     # KS -> K
    assert (plays[5].result, plays[5].reached, plays[5].rbi) == ("HR", 4, 1)


# ------------------------------------------------------------- ventana (fake)
class FakeClient:
    def __init__(self):
        self.session = None

    def login(self, usuario, password):
        self.session = Session("t", 5, "Jesús Herrera")
        return self.session

    def logout(self):
        self.session = None

    def tournaments(self):
        return [Tournament(1, "Liga")]

    def games(self, tournament_id):
        return [GameInfo.from_dict(GAME_JSON)]

    def rosters(self, tournament_id):
        return [(TeamInfo(10, "Venados"), [RosterPlayer(1, "Jesús Herrera", "7", "2B")])]

    def game(self, game_id):
        return GameDetail.from_dict(GAME_JSON)


def logged_window(tmp_path, monkeypatch):
    storage = GameStorage(tmp_path / "partido.json")
    window = MainWindow(storage, client=FakeClient())
    # El modal de login se acepta como si el usuario hubiera escrito sus datos.
    monkeypatch.setattr("boxscore.main_window.LoginDialog.exec",
                        lambda self: (self.client.login("j", "x"), self.DialogCode.Accepted)[1])
    window.show_login()
    return window, storage


def test_file_menu_is_first_with_login(app):
    window = MainWindow()
    menus = [a.text() for a in window.menuBar().actions()]
    assert menus == ["Archivo", "Ayuda"]
    assert window.login_action.text() == "Login…"
    assert not window.selector.isVisibleTo(window)


def test_login_shows_user_in_title_and_selector(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    assert window.windowTitle() == "The Perfect Boxscore — Jesús Herrera"
    assert window.selector.isVisibleTo(window)
    assert window.selector.tournament_combo.itemText(1) == "Liga"
    # El selector va arriba del marcador.
    layout = window.rows_layout
    assert layout.indexOf(window.selector) < layout.indexOf(window.header)

    window.logout()
    assert window.windowTitle() == "The Perfect Boxscore"
    assert not window.selector.isVisibleTo(window)


def test_select_tournament_and_game_loads_lineup_and_rosters(app, tmp_path, monkeypatch):
    window, storage = logged_window(tmp_path, monkeypatch)
    window.selector.tournament_combo.setCurrentIndex(1)
    window.select_tournament(1)
    assert window.selector.game_combo.count() == 2
    assert window.rosters.players(10)[0].name == "Jesús Herrera"
    assert (tmp_path / "rosters.json").exists()  # guardados en la computadora

    window.select_game(9)  # partido en blanco: no pregunta
    assert window.away.name == "Venados" and window.home.name == "Tomateros"
    assert window.away.lineup[0][0].name == "Jesús Herrera"
    assert [p.name for p in window.away_table.roster] == ["Jesús Herrera", "Luis Franco", "Jimmy Patrón"]
    assert window.away_table.team.lineup[0][0].plays[5].result == "HR"  # jugadas del servidor
    assert [p.name for p in window.home_table.roster] == ["Yobi Mora"]
    assert window.selector.game_id() == 9
    saved = storage.load()
    assert (saved.game_id, saved.tournament_id, saved.away.team_id) == (9, 1, 10)


def test_select_game_asks_before_replacing_captured_game(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    window.away.lineup[0][0].name = "Alguien"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    window.select_game(9)
    assert window.away.lineup[0][0].name == "Alguien"


def test_roster_completer_fills_name_position_and_id(app):
    window = MainWindow()
    window.rosters.update(77, "Visitante", [RosterPlayer(1, "Jesús Herrera", "7", "2B")])
    window._apply_rosters()  # el equipo sin id se empata por nombre
    table = window.away_table
    name_edit = table.cellWidget(0, 0).findChild(QLineEdit)
    completer = name_edit.completer()
    assert completer is not None
    completer.activated[str].emit("#7 Jesús Herrera (2B)")
    QApplication.processEvents()
    batter = window.away.lineup[0][0]
    assert (batter.name, batter.position, batter.player_id) == ("Jesús Herrera", "2B", 1)

    name_edit.setText("Otro Jugador")  # escrito a mano: ya no es el del roster
    assert batter.player_id is None
