"""Login con eljuegoperfecto.com, Torneo/Partido y rosters en el scorecard."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFocusEvent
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
from boxscore.ejp_sync import game_team, scorecard_payload
from boxscore.main_window import MainWindow
from boxscore.models import Batter, PlateAppearance, SeasonLine, TeamGame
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
        raw = self.rfile.read(length)
        if self.headers.get("Content-Type", "").startswith("multipart/"):
            FakeApi.seen.append((self.path, dict(self.headers), raw))
            return self._send(200, {"player_id": 7, "photo_url": "http://x/storage/players/a.webp"})
        body = json.loads(raw or b"{}")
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
        if self.path == "/api/boxscore/tournaments/1/stats/batting":
            row = {"g": 3, "ab": 10, "h": 4, "hr": 1, "rbi": 3, "r": 2, "avg": 0.4}
            return self._send(200, {"date": "2026-12-03", "games": 3, "data": [
                {"player_id": 1, "team_id": 10, **row},
                {"player_id": 1, "team_id": 11, **row, "h": 1},     # también jugó con otro equipo
                {"player_id": 2, "team_id": 10, **row, "hr": 0}]})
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

    def season_stats(self, tournament_id):
        return {1: SeasonLine(g=5, ab=20, h=7, hr=2, rbi=6, r=4)}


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
    menus = [a.text() for a in window.menuBar().actions() if a.isVisible()]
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


def name_edit_of(table, row):
    return table.cellWidget(row, 0).findChild(QLineEdit)


def test_player_already_in_lineup_is_not_offered_nor_accepted(app):
    window = MainWindow()
    window.rosters.update(77, "Visitante", [RosterPlayer(1, "Carlos Acuña", "7", "2B"),
                                            RosterPlayer(2, "Iván Barret", "10", "SS")])
    window._apply_rosters()
    table = window.away_table
    first, second = name_edit_of(table, 0), name_edit_of(table, 1)

    first.completer().activated[str].emit("#7 Carlos Acuña (2B)")
    QApplication.processEvents()
    assert window.away.lineup[0][0].player_id == 1

    # El 2.º turno ya no ofrece a Acuña (el 1.º sí se sigue ofreciendo a sí mismo).
    assert table.available_roster(window.away.lineup[1][0]) == [RosterPlayer(2, "Iván Barret", "10", "SS")]
    QApplication.sendEvent(second, QFocusEvent(QEvent.Type.FocusIn))  # entra al campo
    offered = second.completer().model()
    assert [offered.item(r).text() for r in range(offered.rowCount())] == ["#10 Iván Barret (SS)"]
    assert [p.player_id for p in table.available_roster(window.away.lineup[0][0])] == [1, 2]

    # Aunque llegue la selección (o se escriba el nombre a mano), se rechaza.
    second.completer().activated[str].emit("#7 Carlos Acuña (2B)")
    QApplication.processEvents()
    assert (second.text(), window.away.lineup[1][0].player_id) == ("", None)
    second.setText("carlos acuña")
    second.editingFinished.emit()
    assert second.text() == "" and window.away.lineup[1][0].name == ""

    # Un sustituto tampoco puede ser alguien que ya está en el lineup.
    window.away.lineup[2].append(Batter())
    table.rebuild()
    sub = window.away.lineup[2][1]
    assert all(p.player_id != 1 for p in table.available_roster(sub))


# ------------------------------------------------- sincronización con el sitio
def _sync_team():
    """Turno 1: titular con K, sencillo con corredor emergente (3a) y 1B en la 2a;
    turno 2: vacío; turno 3: DP en la 2a con el turno 1 como otro out."""
    team = TeamGame(name="Venados", team_id=10)
    starter = team.lineup[0][0]
    starter.name, starter.player_id, starter.position = "Jesús Herrera", 1, "2B"
    starter.plays[1] = PlateAppearance(result="K", notation="")
    starter.plays[2] = PlateAppearance(result="1B", notation="9", reached=1, dp_notation="6-4")
    single = PlateAppearance(result="1B", notation="8", reached=4, stolen_bases={2})
    single.set_pinch_runner(1, 1)
    starter.plays[3] = single
    team.lineup[0].append(Batter(name="corredor veloz", entered_inning=3))
    third = team.lineup[2][0]
    third.name, third.player_id = "Luis Franco", 2
    third.plays[2] = PlateAppearance(result="DP", notation="4-3", dp_runner=0)
    return team


def test_scorecard_payload_rows_codes_runner_and_dp():
    away, home = _sync_team(), TeamGame(name="Tomateros", team_id=20)
    payload = scorecard_payload(away, home)
    lines = payload["batting"]
    assert [(l["player_id"], l["placeholder"], l["is_substitute"]) for l in lines] == [
        (1, None, False), (None, "Corredor Veloz", True), (None, "Bateador 2", False),
        (2, None, False)]
    assert lines[1]["entered_inning"] == 3
    plays = {p["inning"]: p for p in lines[0]["plate_appearances"]}
    assert plays[1]["result"] == "KS"                       # K -> KS
    assert (plays[3]["runner_order"], plays[3]["runner_base"]) == (2, 1)
    assert plays[3]["stolen_bases"] == [2] and plays[3]["scored"]
    dp = lines[3]["plate_appearances"][0]
    assert (dp["result"], dp["dp_runner_order"]) == ("DP", 1)
    assert payload["away_score"] == 1 and payload["home_hits"] == 0
    assert all(l["team_id"] == 10 for l in lines)


def _as_server(payload, team_id):
    """Lo que regresa GET /games/{id} para lo enviado (misma lógica que el servidor)."""
    batting, slot, subs = [], 0, {}
    for row, line in enumerate((l for l in payload["batting"] if l["team_id"] == team_id), 1):
        is_sub = line["is_substitute"] and slot > 0
        if not is_sub:
            slot += 1
        sub = subs[slot] = subs.get(slot, 0) + 1 if is_sub else 0
        plays = []
        for pa in line["plate_appearances"]:
            pa = dict(pa, stolen_bases=",".join(map(str, pa["stolen_bases"])))
            plays.append(pa)
        batting.append({"player_id": line["player_id"], "name": line["placeholder"] or "Jugador",
                        "row": row, "batting_order": slot, "sub_order": sub if is_sub else 0,
                        "entered_inning": line["entered_inning"], "position": line["position"],
                        "plays": plays})
    return batting


def test_payload_roundtrip_keeps_pinch_runner_and_dp():
    away = _sync_team()
    payload = scorecard_payload(away, TeamGame(name="Tomateros", team_id=20))
    data = dict(GAME_JSON, away=dict(GAME_JSON["away"], batting=_as_server(payload, 10)))
    team = game_team(GameDetail.from_dict(data).away)
    single = team.lineup[0][0].plays[3]
    assert (single.pinch_runner, single.pinch_base) == (1, 1)
    assert team.lineup[2][0].plays[2].dp_runner == 0
    assert team.lineup[1][0].name == ""                # provisional: turno sin nombre
    # Vuelve a dar el mismo cuerpo (no hay envíos de más tras cargar).
    again = scorecard_payload(team, TeamGame(name="Tomateros", team_id=20))
    assert [l["plate_appearances"] for l in again["batting"]] == \
        [l["plate_appearances"] for l in payload["batting"]]


def test_window_pushes_changes_only_when_they_change(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    pushed = []
    window.client.save_game = lambda game_id, body: (pushed.append((game_id, body)),
                                                     GameDetail.from_dict(GAME_JSON))[1]
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)
    window.sync()
    assert pushed == []                                # lo cargado ya está en el sitio

    window.away.lineup[2][0].name = "Nuevo Bateador"
    window.away_table.data_changed.emit()
    assert window._sync_timer.isActive()
    window.sync()
    assert len(pushed) == 1 and pushed[0][0] == 9
    names = [l["placeholder"] for l in pushed[0][1]["batting"] if l["team_id"] == 10]
    assert "Nuevo Bateador" in names
    assert window.sync_label.text().startswith("Sincronizado")
    window.sync()
    assert len(pushed) == 1                            # sin cambios, no se reenvía


def test_window_shows_sync_error_and_retries_on_next_change(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)

    def fail(game_id, body):
        raise ApiError("Un jugador aparece más de una vez en el lineup.")
    window.client.save_game = fail
    window.away.lineup[2][0].name = "Otro"
    window.sync()
    assert "No se sincronizó" in window.sync_label.text()
    assert "más de una vez" in window.sync_label.toolTip()

    pushed = []
    window.client.save_game = lambda game_id, body: pushed.append(body) or None
    window.sync()                                      # el cambio sigue pendiente
    assert len(pushed) == 1


def test_no_sync_without_session_or_site_game(app, tmp_path, monkeypatch):
    window = MainWindow(GameStorage(tmp_path / "partido.json"), client=FakeClient())
    window.client.save_game = lambda *a: pytest.fail("no debe enviar")
    window._sync_runner = lambda job: job()
    window.away.lineup[0][0].name = "Sin sesión"
    window.away_table.data_changed.emit()
    assert not window._sync_timer.isActive()
    window.sync()


def test_notation_with_web_letters_and_auto_placeholders():
    data = dict(GAME_JSON, home={"team": {"id": 20, "name": "Tomateros"}, "roster": [], "batting": [
        {"player_id": None, "name": "Bateador 1", "batting_order": 1, "row": 1, "plays": [
            {"inning": 1, "result": "FO", "notation": "F1"}]},
        {"player_id": None, "name": "Christian Monroy", "batting_order": 2, "row": 2, "plays": [
            {"inning": 1, "result": "LO", "notation": "L5"}]},
        {"player_id": None, "name": "Bateador 3", "batting_order": 3, "row": 3, "plays": [
            {"inning": 1, "result": "ROE", "notation": "E6"}]}]})
    team = game_team(GameDetail.from_dict(data).home)
    assert [team.lineup[i][0].name for i in range(3)] == ["", "Christian Monroy", ""]
    assert [team.lineup[i][0].plays[1].label() for i in range(3)] == ["F1", "L5", "ROE-6"]
    sent = scorecard_payload(TeamGame(name="V", team_id=10), team)["batting"]
    assert [l["plate_appearances"][0]["notation"] for l in sent] == ["F1", "L5", "E6"]
    assert [l["placeholder"] for l in sent] == ["Bateador 1", "Christian Monroy", "Bateador 3"]


def test_sync_explains_when_site_lacks_save_endpoint(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)

    def not_allowed(game_id, body):
        raise ApiError("Método no permitido para esta ruta.", 405)
    window.client.save_game = not_allowed
    window.away.lineup[2][0].name = "Otro"
    window.sync()
    assert "todavía no acepta cambios" in window.sync_label.toolTip()


def test_duplicate_player_is_reported_without_sending(app, tmp_path, monkeypatch):
    window, _ = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)
    window.client.save_game = lambda *a: pytest.fail("no debe enviar con un jugador repetido")
    third = window.away.lineup[2][0]
    third.name, third.player_id = "Jesús Herrera", 1      # ya está en el turno 1
    window.sync()
    text = window.sync_label.text()
    assert "Jesús Herrera está 2 veces en el lineup de Venados (turnos 1 y 3)" in text
    assert "ff6b6b" in window.sync_label.styleSheet()


def test_label_keeps_notation_saved_with_letter():
    assert PlateAppearance(result="FO", notation="F9").label() == "F9"
    assert PlateAppearance(result="FO", notation="9").label() == "F9"
    assert PlateAppearance(result="LO", notation="L5").label() == "L5"


# ------------------------------------------------------------ foto del jugador
def test_upload_photo_sends_multipart_with_token(server):
    client = EjpClient(server)
    client.session = Session("1|abc", 5, "Jesús")
    url = client.upload_photo(7, b"\xff\xd8JPEGDATA", "foto.jpg", "image/jpeg")
    path, headers, body = FakeApi.seen[-1]
    assert path == "/api/boxscore/players/7/photo" and url == "http://x/storage/players/a.webp"
    assert headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert headers["Authorization"] == "Bearer 1|abc"
    assert b'name="photo"; filename="foto.jpg"' in body and b"\xff\xd8JPEGDATA" in body


def test_photo_change_is_sent_for_roster_players(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor, QImage
    window, _ = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)
    sent = []
    window.client.upload_photo = lambda player_id, content: sent.append((player_id, content)) or "u"
    window.client.delete_photo = lambda player_id: sent.append((player_id, None))
    image = QImage(900, 1200, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    photo = tmp_path / "foto.png"
    image.save(str(photo))

    batter = window.away.lineup[0][0]                      # Jesús Herrera, player_id 1
    window.away_panel.show_stats_window(batter)
    window.away_panel.stats_window.set_photo(str(photo))
    assert sent[0][0] == 1 and sent[0][1][:2] == b"\xff\xd8"   # JPEG
    sent_image = QImage.fromData(sent[0][1])
    assert (sent_image.width(), sent_image.height()) == (540, 660)
    assert "Foto de Jesús Herrera enviada" in window.sync_label.text()

    window.away_panel.stats_window.set_photo("")
    assert sent[-1] == (1, None)

    manual = window.away.lineup[1][1]                      # "Emergente" sin jugador del roster
    window.away_panel.show_stats_window(manual)
    window.away_panel.stats_window.set_photo(str(photo))
    assert len(sent) == 2


def test_pending_photos_are_sent_after_login_and_remembered(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor, QImage
    image = QImage(300, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("blue"))
    photo = tmp_path / "foto.png"
    image.save(str(photo))
    storage = GameStorage(tmp_path / "partido.json")
    window = MainWindow(storage, client=FakeClient())
    sent = []
    window.client.upload_photo = lambda player_id, content: sent.append(player_id) or "u"
    window._sync_runner = lambda job: job()
    batter = window.away.lineup[0][0]
    batter.name, batter.player_id, batter.photo = "Jesús Herrera", 1, str(photo)
    window.away_panel.show_stats_window(batter)
    window.away_panel.stats_window.set_photo(str(photo))    # sin sesión: no se envía
    assert sent == [] and batter.photo_pending

    monkeypatch.setattr("boxscore.main_window.LoginDialog.exec",
                        lambda self: (self.client.login("j", "x"), self.DialogCode.Accepted)[1])
    # Hay un jugador capturado: se acepta el aviso de que se perderán los cambios.
    monkeypatch.setattr("boxscore.main_window.QMessageBox.question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.show_login()
    app.processEvents()                                      # fotos pendientes tras el login
    assert sent == [1] and not batter.photo_pending
    window.save()
    assert storage.load().away.lineup[0][0].photo_sent == batter.photo_key
    assert batter.photo_key.startswith(f"1|{photo}|")
    window.sync()
    assert sent == [1]                                       # ya enviada: no se repite

    # Se reemplaza el archivo con otra imagen (mismo nombre): se vuelve a enviar
    import os
    image.fill(QColor("green"))
    image.save(str(photo))
    stat = os.stat(photo)
    os.utime(photo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    assert batter.photo_pending
    window.sync_pending_photos()
    assert sent == [1, 1]


def test_failed_photo_is_retried_by_timer(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor, QImage
    from boxscore.main_window import PHOTO_RETRY_MS
    image = QImage(300, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("blue"))
    photo = tmp_path / "foto.jpg"
    image.save(str(photo))
    window, _ = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    calls = []

    def flaky(player_id, content):
        calls.append(player_id)
        if len(calls) == 1:
            raise ApiError("Error del servidor", 500)
        return "u"
    window.client.upload_photo = flaky
    batter = window.away.lineup[0][0]
    batter.name, batter.player_id = "Jesús Herrera", 1
    window.away_panel.show_stats_window(batter)
    window.away_panel.stats_window.set_photo(str(photo))
    assert calls == [1] and batter.photo_pending
    assert "No se envió la foto" in window.sync_label.text()
    assert window._photo_timer.isActive() and window._photo_timer.interval() == PHOTO_RETRY_MS
    window._photo_timer.timeout.emit()                      # reintento automático
    assert calls == [1, 1] and not batter.photo_pending


# ------------------------------------------------- foto de tarjeta y temporada
def test_season_stats_sum_rows_per_player(server):
    client = EjpClient(server)
    client.session = Session("1|abc", 5, "Jesús")
    season = client.season_stats(1)
    assert FakeApi.seen[-1][0] == "/api/boxscore/tournaments/1/stats/batting"
    assert season[1] == SeasonLine(g=6, ab=20, h=5, hr=2, rbi=6, r=4)
    assert f"{season[1].avg:.3f}" == "0.250" and season[2].hr == 0


def test_card_photo_is_sent_apart_from_profile_photo(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor, QImage
    window, storage = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)
    sent = []
    window.client.upload_photo = lambda pid, content: sent.append(("photo", pid)) or "u"
    window.client.upload_card_photo = lambda pid, content: sent.append(("card", pid, content)) or "u"
    window.client.delete_card_photo = lambda pid: sent.append(("card", pid, None))
    image = QImage(900, 1200, QImage.Format.Format_RGB32)
    image.fill(QColor("navy"))
    photo = tmp_path / "tarjeta.png"
    image.save(str(photo))

    batter = window.away.lineup[0][0]
    window.away_panel.show_stats_window(batter)
    stats = window.away_panel.stats_window
    stats.set_view("season")
    assert stats.photo_button.text() == "Subir foto de tarjeta"
    stats.set_photo(str(photo))                              # en Temporada: la de tarjeta
    assert batter.card_photo == str(photo) and batter.photo == ""
    assert [s[:2] for s in sent] == [("card", 1)]
    sent_image = QImage.fromData(sent[0][2])
    assert (sent_image.width(), sent_image.height()) == (600, 840)
    assert "Foto de tarjeta de Jesús Herrera enviada" in window.sync_label.text()
    assert not batter.photo_pending_for("card") and not batter.photo_pending
    assert stats.photo_button.text() == "Cambiar foto de tarjeta" and stats.remove_photo_button.isEnabled()
    window.save()
    saved = storage.load().away.lineup[0][0]
    assert (saved.card_photo, saved.card_photo_sent) == (str(photo), batter.card_photo_sent)

    stats.set_view("game")                                   # en Juego no hay foto de perfil
    assert not stats.remove_photo_button.isEnabled() and stats.photo_button.text() == "Subir foto"
    stats.set_view("season")
    stats.set_photo("")
    assert sent[-1] == ("card", 1, None) and batter.card_photo == ""


def test_season_view_shows_tournament_stats(app, tmp_path, monkeypatch):
    window = MainWindow(client=FakeClient())
    batter = window.away.lineup[0][0]
    window.away_panel.show_stats_window(batter)
    stats = window.away_panel.stats_window
    stats.set_view("season")                                 # sin sesión: el aviso
    assert "Inicia sesión" in stats.season_note.text() and not stats.season_note.isHidden()

    window, _ = logged_window(tmp_path, monkeypatch)
    window._sync_runner = lambda job: job()
    window.select_tournament(1)
    window.select_game(9)
    batter = window.away.lineup[0][0]                        # Jesús Herrera, player_id 1
    window.away_panel.show_stats_window(batter)
    stats = window.away_panel.stats_window
    stats.set_view("season")
    values = {attr: label.text() for attr, label in stats.season_values.items()}
    assert values == {"g": "5", "avg": ".350", "hr": "2", "rbi": "6", "r": "4"}
    assert stats.season_note.isHidden() and stats.stack.currentIndex() == 1
    assert "VENADOS" in stats.season_kicker.text() and stats.season_name.text() == "JESÚS HERRERA"

    # El otro equipo recibe la misma temporada y se vuelve a consultar al sincronizar
    calls = []
    window.client.season_stats = lambda tid: calls.append(tid) or {1: SeasonLine(g=6, ab=21, h=8)}
    window.client.save_game = lambda game_id, payload: GameDetail.from_dict(GAME_JSON)
    window._last_pushed = None
    window.sync()
    assert calls == [1] and stats.season_values["g"].text() == "6"


def test_double_click_hides_and_shows_view_options_and_photo_buttons(app):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from boxscore.widgets.lineup_table import STATS, stat_text
    from boxscore.widgets.player_stats_window import PlayerStatsWindow
    window = PlayerStatsWindow(STATS, stat_text)
    window.set_player(Batter(name="Christian Monroy"))
    window.show()
    height = window.height()
    QTest.mouseDClick(window, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert window.view_bar.isHidden() and window.photo_bar.isHidden()
    assert window.height() < height
    QTest.mouseDClick(window.table.viewport(), Qt.MouseButton.LeftButton)   # sobre la tabla también
    assert window.view_bar.isVisible() and window.photo_bar.isVisible()
    window.set_view("season")
    QTest.mouseDClick(window.season_name, Qt.MouseButton.LeftButton)        # sobre la tarjeta
    assert window.view_bar.isHidden() and window.stack.currentIndex() == 1
    window.close()


def test_game_stats_cannot_be_maximized(app):
    from PySide6.QtCore import Qt
    from boxscore.widgets.lineup_table import STATS, stat_text
    from boxscore.widgets.player_stats_window import PlayerStatsWindow
    window = PlayerStatsWindow(STATS, stat_text)
    window.show()
    flags = window.windowFlags()
    assert not flags & Qt.WindowType.WindowMaximizeButtonHint
    assert flags & Qt.WindowType.WindowMinimizeButtonHint and flags & Qt.WindowType.WindowCloseButtonHint
    assert window.minimumSize() == window.maximumSize()      # tamaño fijo
    game = window.size()
    window.set_view("season")
    assert window.size() != game and window.minimumSize() == window.maximumSize()
    window.toggle_controls()
    assert window.minimumSize() == window.maximumSize() == window.size()
    window.close()


def test_pitching_is_sent_and_loaded_back():
    from boxscore.models import Pitcher
    away, home = _sync_team(), TeamGame(name="Tomateros", team_id=20)
    # Sin lanzadores capturados no va la llave: el sitio conserva los suyos.
    assert "pitching" not in scorecard_payload(away, home)

    home.pitchers = [Pitcher(name="Yobi Mora", player_id=7, er=0, pitches=40),
                     Pitcher(entered_inning=2, entered_outs=1, balks=1)]
    payload = scorecard_payload(away, home)
    starter, reliever = payload["pitching"]
    assert (starter["team_id"], starter["player_id"], starter["placeholder"]) == (20, 7, None)
    assert starter["entered_inning"] is None and starter["entered_outs"] is None
    assert (starter["er"], starter["pitches"]) == (0, 40)
    assert (reliever["player_id"], reliever["placeholder"]) == (None, "Relevista 1")
    assert (reliever["entered_inning"], reliever["entered_outs"], reliever["balks"]) == (2, 1, 1)
    # Lo que recibieron sale de los turnos de los Venados
    total_outs = starter["outs"] + reliever["outs"]
    assert total_outs > 0  # (el ejemplo no sigue el orden en todas sus entradas)
    assert {"outs", "h", "singles", "doubles", "triples", "hr", "r", "so", "bb", "hbp"} <= set(starter)

    # Al cargar el partido del sitio vuelven: el provisional sin nombre
    served = [{"player_id": 7, "name": "Yobi Mora", "entered_inning": None, "entered_outs": None,
               "er": 0, "pitches": 40, "balks": 0},
              {"player_id": None, "name": "Relevista 1", "entered_inning": 2, "entered_outs": 1,
               "er": None, "pitches": 0, "balks": 1}]
    data = dict(GAME_JSON, home=dict(GAME_JSON["home"], pitching=served))
    team = game_team(GameDetail.from_dict(data).home)
    assert [(p.name, p.player_id, p.entered_inning, p.entered_outs) for p in team.pitchers] == [
        ("Yobi Mora", 7, None, 0), ("", None, 2, 1)]
    assert team.pitchers[1].balks == 1 and team.pitchers[0].er == 0
    # Mismo cuerpo al volver a enviar (no hay envíos de más tras cargar)
    assert scorecard_payload(away, team)["pitching"] == payload["pitching"]
    # Sin lanzadores en el sitio: el abridor en blanco
    assert len(game_team(GameDetail.from_dict(GAME_JSON).home).pitchers) == 1


def test_fc_forced_runner_goes_as_out_during_and_comes_back():
    away = TeamGame(name="Venados", team_id=10)
    b = [slot[0] for slot in away.lineup]
    for slot, batter in enumerate(b):
        batter.name = f"Jugador {slot + 1}"
    b[0].plays[1] = PlateAppearance(result="1B", reached=1)
    b[1].plays[1] = PlateAppearance(result="FC", notation="6", reached=1, dp_runner=0)
    payload = scorecard_payload(away, TeamGame(name="Tomateros", team_id=20))
    runner = payload["batting"][0]["plate_appearances"][0]
    assert runner["out_on_base"] and runner["out_during_order"] == 2 and not runner["scored"]
    assert payload["batting"][1]["plate_appearances"][0]["out_during_order"] is None

    data = dict(GAME_JSON, away=dict(GAME_JSON["away"], batting=_as_server(payload, 10)))
    team = game_team(GameDetail.from_dict(data).away)
    assert team.lineup[1][0].plays[1].dp_runner == 0
    assert not team.lineup[0][0].plays[1].out_on_base
    again = scorecard_payload(team, TeamGame(name="Tomateros", team_id=20))
    assert [l["plate_appearances"] for l in again["batting"]] == \
        [l["plate_appearances"] for l in payload["batting"]]
