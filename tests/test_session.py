"""Sesión recordada: login al abrir, «Recordar» y último torneo y partido."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from boxscore.ejp_api import ApiError, Session
from boxscore.main_window import MainWindow
from boxscore.session_store import FILE_NAME, SavedSession, SessionStore
from boxscore.storage import GameStorage
from test_ejp import FakeClient


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def logins(monkeypatch):
    """El login se acepta solo; ``remember`` = si se marca «Recordar»."""
    state = {"shown": [], "remember": True}

    def fake_exec(dialog):
        state["shown"].append(dialog.remember_check.isChecked())
        dialog.remember_check.setChecked(state["remember"])
        dialog.client.login("j", "x")
        return dialog.DialogCode.Accepted

    monkeypatch.setattr("boxscore.main_window.LoginDialog.exec", fake_exec)
    return state


def open_app(tmp_path, client=None):
    window = MainWindow(GameStorage(tmp_path / "partido.json"), client=client or FakeClient())
    window.start_session()
    return window


def test_store_roundtrip_is_encrypted_on_windows(tmp_path):
    store = SessionStore(tmp_path / FILE_NAME)
    assert store.load() is None
    saved = SavedSession(Session("token-secreto", 5, "Jesús"), "j@x.mx", "http://x/api", 1, 9)
    store.save(saved)
    store.save(saved)  # reemplaza
    assert store.load() == saved
    if sys.platform == "win32":
        assert b"token-secreto" not in store.path.read_bytes()
    store.path.write_bytes(b"basura")
    assert store.load() is None
    store.clear()
    store.clear()
    assert not store.path.exists()


def test_login_opens_at_startup_unchecked_and_is_not_saved_without_remember(app, tmp_path, logins):
    logins["remember"] = False
    window = open_app(tmp_path)
    assert logins["shown"] == [False]
    assert window.client.session is not None
    window.select_tournament(1)
    assert not (tmp_path / FILE_NAME).exists()
    open_app(tmp_path)
    assert len(logins["shown"]) == 2  # se vuelve a pedir


def test_remembered_session_restores_tournament_and_game(app, tmp_path, logins):
    window = open_app(tmp_path)
    window.select_tournament(1)
    window.select_game(9)
    window.close()

    again = open_app(tmp_path)
    assert len(logins["shown"]) == 1  # entró solo
    assert again.windowTitle().endswith("Jesús Herrera")
    assert (again.selector.tournament_id(), again.selector.game_id()) == (1, 9)
    assert again.away.name == "Venados"
    again.close()

    (tmp_path / "partido.json").unlink()  # sin el partido local, se trae del sitio
    third = open_app(tmp_path)
    assert third._game_ref == (1, 9) and third.away.name == "Venados"


def test_local_captures_are_kept_when_restoring(app, tmp_path, logins):
    window = open_app(tmp_path)
    window.select_tournament(1)
    window.select_game(9)
    window.away.lineup[4][0].name = "Capturado"
    window.save()
    assert open_app(tmp_path).away.lineup[4][0].name == "Capturado"


def test_new_game_restores_only_the_tournament(app, tmp_path, logins):
    window = open_app(tmp_path)
    window.select_tournament(1)
    window.select_game(9)
    window.new_game()
    window.close()
    again = open_app(tmp_path)
    assert (again.selector.tournament_id(), again.selector.game_id()) == (1, None)
    assert again.away.name == "VISITANTE"


def test_logout_deletes_saved_session(app, tmp_path, logins):
    window = open_app(tmp_path)
    assert (tmp_path / FILE_NAME).exists()
    window.logout()
    assert not (tmp_path / FILE_NAME).exists()
    window.close()
    open_app(tmp_path)
    assert logins["shown"] == [False, False]


def test_expired_session_asks_login_again(app, tmp_path, logins, monkeypatch):
    open_app(tmp_path)
    client = FakeClient()
    tournaments = client.tournaments

    def expired():
        client.tournaments = tournaments
        client.session = None
        raise ApiError("La sesión expiró.", 401)

    client.tournaments = expired
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    window = open_app(tmp_path, client)
    assert logins["shown"] == [False, True]  # «Recordar» sigue marcado
    assert window.selector.tournament_combo.count() == 2
    assert (tmp_path / FILE_NAME).exists()


def test_no_connection_offers_retry_and_keeps_session(app, tmp_path, logins, monkeypatch):
    open_app(tmp_path)
    client = FakeClient()

    def offline():
        raise ApiError("No se pudo conectar")

    client.tournaments = offline
    answers = [QMessageBox.StandardButton.Retry, QMessageBox.StandardButton.Cancel]
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: answers.pop(0))
    window = open_app(tmp_path, client)
    assert answers == [] and len(logins["shown"]) == 1
    assert window.client.session is not None
    assert (tmp_path / FILE_NAME).exists()


def test_session_of_another_site_is_not_used(app, tmp_path, logins):
    SessionStore(tmp_path / FILE_NAME).save(SavedSession(Session("t", 5, "J"), "j", "http://otro/api"))
    open_app(tmp_path)
    assert len(logins["shown"]) == 1
