"""Extra innings, partido terminado antes de la 9ª y próximos bateadores."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from boxscore import pdf_export
from boxscore.ejp_api import GameDetail
from boxscore.ejp_sync import game_innings, game_team, scorecard_payload
from boxscore.main_window import MainWindow
from boxscore.models import Batter, Pitcher, TeamGame
from boxscore.scorecard import compute_innings, current_matchup, last_played_inning
from boxscore.storage import GameStorage, SavedGame

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def fill(team, innings, first=1, homer_in=None):
    """Tres ponches por entrada (con un HR antes en ``homer_in``)."""
    for inning in range(first, innings + 1):
        column = team.first_column(inning)
        slot = compute_innings(team)[column - 1].leadoff
        results = (["HR"] if inning == homer_in else []) + ["K"] * 3
        for k, result in enumerate(results):
            team.lineup[(slot + k) % 9][0].play(column).set_result(result)


def window(tmp_path, away_innings=9, home_innings=9, away_hr=None, home_hr=None, storage=True):
    away, home = TeamGame(name="Visita", team_id=1), TeamGame(name="Casa", team_id=2)
    fill(away, away_innings, homer_in=away_hr)
    fill(home, home_innings, homer_in=home_hr)
    store = GameStorage(tmp_path / "partido.json")
    store.save(SavedGame(away=away, home=home, game_id=9, tournament_id=1))
    w = MainWindow(store)
    w.show()
    return w


def answers(monkeypatch, value):
    seen = []
    for name in ("question", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: (seen.append(a[2]), value)[1])
    return seen


def test_add_requires_complete_and_tied_game(app, tmp_path):
    w = window(tmp_path, home_innings=8)
    assert not w.away_panel.add_inning_button.isEnabled()
    assert "9 entradas" in w.home_panel.add_inning_button.toolTip()
    w.close()

    w = window(tmp_path, away_hr=2)            # completas, pero 1-0
    assert not w.away_panel.add_inning_button.isEnabled()
    assert "empatado" in w.away_panel.add_inning_button.toolTip()
    w.add_extra_inning()
    assert w.away.innings == 9
    w.close()


def test_add_and_remove_extra_inning(app, tmp_path, monkeypatch):
    w = window(tmp_path)
    w.show_scoreboard("linescore")
    assert w.header.inning_label.text() == "Final"
    w.home_panel.add_inning_button.click()     # cualquiera de los dos equipos
    assert w.away.innings == w.home.innings == 10
    assert w.header.inning_label.text().endswith("10ª")
    assert w.away_table.current()[2] == 10     # ya en el primer bateador de la 10ª
    assert not w.scoreboard.inning_headers[9].isHidden()
    assert not w.away_panel.add_inning_button.isEnabled()  # falta jugar la 10ª

    w.away_table.apply_count("K")
    assert w.away_table.states[9].outs == 1
    w.away_table.undo()                        # deshacer no quita la entrada
    assert w.away.innings == 10 and not w.away_table.states[9].started

    fill(w.away, 10, first=10, homer_in=10)
    w.home.lineup[0].append(Batter(name="Emergente", entered_inning=10))
    w.home.pitchers.append(Pitcher(name="Relevo", entered_inning=10, pitches=8))
    w.away_table.play_changed()
    assert w.away_table.line().runs == 1
    assert scorecard_payload(w.away, w.home)["innings"] == 10

    w.save()
    assert w.storage.load().away.innings == 10  # se guarda con sus extra innings

    seen = answers(monkeypatch, NO)
    w.away_panel.remove_inning_button.click()
    assert w.away.innings == 10 and "estadísticas" in seen[0] and "dos equipos" in seen[0]
    answers(monkeypatch, YES)
    w.away_panel.remove_inning_button.click()
    assert w.away.innings == w.home.innings == 9
    assert w.away_table.line().runs == 0 and len(w.home.pitchers) == 1
    assert w.home.lineup[0][1].entered_inning is None
    assert not w.away_table.can_undo()
    assert w.scoreboard.inning_headers[9].isHidden()
    assert not w.away_panel.remove_inning_button.isEnabled()  # las 9 no se quitan
    w.close()


def test_home_wins_in_extra_innings(app, tmp_path):
    w = window(tmp_path)
    w.add_extra_inning()
    fill(w.away, 10, first=10)
    fill(w.home, 10, first=10, homer_in=10)
    w.away_table.play_changed()
    w.home_table.play_changed()
    assert w.header.inning_label.text() == "Final"
    assert not w.away_panel.add_inning_button.isEnabled()
    w.close()


def test_finish_early_and_resume(app, tmp_path, monkeypatch):
    w = window(tmp_path, away_innings=7, home_innings=6, home_hr=3)
    assert w.header.inning_label.text().endswith("7ª")
    seen = answers(monkeypatch, NO)
    w.selector.finish_button.click()
    assert w._finished is None and "7 entradas" in seen[0]
    answers(monkeypatch, YES)
    w.selector.finish_button.click()
    assert w._finished is True and w.selector.finish_button.text() == "Reanudar"
    assert w.header.inning_label.text() == "Final"
    assert w.header.turn_bar.isHidden()
    assert w.home_table.line().innings_text == ["0", "0", "1", "0", "0", "0", "X", "", ""]
    assert all(st.blocked for st in w.away_table.states[7:])
    assert not w.away_panel.add_inning_button.isEnabled()
    payload = scorecard_payload(w.away, w.home, w._finished)
    assert payload["innings"] == 7 and payload["finished"] is True
    w.save()
    assert w.storage.load().finished is True

    w.selector.finish_button.click()           # Reanudar
    assert w._finished is False and w.header.inning_label.text().endswith("7ª")
    payload = scorecard_payload(w.away, w.home, w._finished)
    assert payload["innings"] == 9 and payload["finished"] is False
    assert "finished" not in scorecard_payload(w.away, w.home)
    w.close()


def test_finish_needs_plays(app, tmp_path):
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    assert not w.selector.finish_button.isEnabled()
    w.close()


def test_resume_is_sent_once(app, tmp_path, monkeypatch):
    w = window(tmp_path, away_innings=7, home_innings=7)
    answers(monkeypatch, YES)
    w.toggle_finished()
    w.toggle_finished()
    w._on_sync_done(9, w._sync_body(), None, "")
    assert w._finished is None and w._sync_body() == w._last_pushed
    w.close()


def test_server_game_opens_with_its_innings():
    def side(team_id, plays):
        return {"team": {"id": team_id, "name": f"E{team_id}"}, "batting": [
            {"player_id": None, "name": "X", "batting_order": 1, "plays": plays}]}

    data = {"id": 9, "tournament_id": 1, "away_team": {"id": 1, "name": "E1"},
            "home_team": {"id": 2, "name": "E2"}, "innings": 11, "finished": True,
            "away": side(1, [{"inning": 10, "result": "KS"}]), "home": side(2, [])}
    detail = GameDetail.from_dict(data)
    assert detail.info.finished and game_innings(detail) == 11
    team = game_team(detail.away, 0, 11)
    assert team.innings == 11 and team.lineup[0][0].plays[10].result == "K"
    del data["innings"], data["finished"]      # sitio sin actualizar: por las jugadas
    detail = GameDetail.from_dict(data)
    assert not detail.info.finished and game_innings(detail) == 10


def test_matchup_shows_pitcher_and_next_three(app, tmp_path):
    away, home = TeamGame(name="A"), TeamGame(name="H")
    for i, slot in enumerate(away.lineup):
        slot[0].name = f"V{i + 1}"
    home.pitchers = [Pitcher(name="Abridor"), Pitcher(name="Relevo", entered_inning=1, entered_outs=1)]

    def names():
        m = current_matchup(away, compute_innings(away), home, compute_innings(home))
        return m.pitcher.name, [b.name for _, b in m.batters]

    assert names() == ("Abridor", ["V1", "V2", "V3"])
    away.lineup[0][0].play(1).set_result("K")
    assert names() == ("Relevo", ["V2", "V3", "V4"])
    away.lineup[2].append(Batter(name="Cambio", entered_inning=1))
    assert names()[1] == ["V2", "Cambio", "V4"]


def test_turn_bar_follows_names(app, tmp_path):
    w = window(tmp_path, away_innings=1, home_innings=0)
    w.show_scoreboard("score")
    w.away.pitchers[0].name = "Lanzador"
    w.away_pitching.data_changed.emit()
    w.home.lineup[0][0].name = "Primero"
    w.home_table.data_changed.emit()
    for bar in (w.header.turn_bar, w.scoreboard.turn_bar):
        assert [n.full for n in bar.names] == ["Lanzador", "Primero", "Bateador 2", "Bateador 3"]
        assert not bar.isHidden()
    w.close()


@pytest.mark.parametrize("innings, finished, last", [(7, True, 7), (10, False, 10), (7, False, 9)])
def test_pdf_prints_played_innings(app, tmp_path, monkeypatch, innings, finished, last):
    away, home = TeamGame(name="A"), TeamGame(name="H")
    if innings > 9:
        away.add_inning()
        home.add_inning()
    fill(away, innings)
    fill(home, innings)
    drawn = []
    original = pdf_export._text
    monkeypatch.setattr(pdf_export, "_text",
                        lambda p, r, text, *a, **k: (drawn.append(text), original(p, r, text, *a, **k)))
    pdf_export.export_pdf(tmp_path / "x.pdf", away, home, True, finished)
    header = drawn[drawn.index("1"):]
    assert header[:last + 1] == [str(i) for i in range(1, last + 1)] + ["C"]
    assert last_played_inning(away, home) == innings
