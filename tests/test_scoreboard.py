import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from boxscore.main_window import MainWindow
from boxscore.models import TeamGame
from boxscore.scorecard import compute_innings, game_situation


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def play(team, slot, inning, result, reached=None):
    p = team.lineup[slot][0].play(inning)
    p.set_result(result)
    if reached is not None:
        p.reached = reached


def situation(away, home):
    return game_situation(away, compute_innings(away), home, compute_innings(home))


def test_situation_top_and_bottom():
    away, home = TeamGame(name="A"), TeamGame(name="H")
    s = situation(away, home)
    assert (s.batting, s.inning, s.outs, s.bases) == ("away", 1, 0, frozenset())

    play(away, 0, 1, "1B")
    play(away, 1, 1, "2B", reached=2)
    play(away, 2, 1, "K")
    s = situation(away, home)
    assert (s.batting, s.inning, s.outs, s.bases) == ("away", 1, 1, frozenset({1, 2}))

    play(away, 3, 1, "DP")
    away.lineup[3][0].plays[1].dp_runner = 0     # con el corredor: 3 outs, baja de la 1ra
    s = situation(away, home)
    assert (s.batting, s.inning, s.outs) == ("home", 1, 0)
    for slot in range(3):
        play(home, slot, 1, "K")
    s = situation(away, home)
    assert (s.batting, s.inning) == ("away", 2)  # alta de la 2da


def test_situation_none_when_game_over():
    away, home = TeamGame(name="A"), TeamGame(name="H")
    for team in (away, home):
        for inning in range(1, 10):
            for k in range(3):
                slot = ((inning - 1) * 3 + k) % 9
                play(team, slot, inning, "K")
    assert situation(away, home) is None


def test_scoreboard_window_updates_live(app, monkeypatch):
    w = MainWindow()
    w.show()
    w.show_scorecard()
    w.header.set_team_name("away", "SUTERM")
    w.header.obs_buttons["linescore"].click()
    sb = w.scoreboard
    assert sb.isVisible()
    assert sb.rows["away"]["name"].text() == "Suterm"  # capitalizado al aplicarse
    assert sb.rows["away"]["marker"].text() == "▶" and sb.inning_label.text() == "▲ 1ª"

    editor = w.away_panel.editor
    editor.balls_count.setValue(2)
    assert sb.balls.value == 2
    w.away_table.set_current(w.away.lineup[0][0], 1)
    for b in editor.window().findChildren(type(editor.clear_button)):
        if b.text() == "HR" and b.isVisible():
            b.click()
            break
    assert sb.rows["away"]["innings"][0].text() == "1"
    assert sb.rows["away"]["totals"][0].text() == "1"     # R

    # El tamaño se ajusta al contenido y no se puede estirar.
    assert sb.minimumSize() == sb.maximumSize()

    # Tras "Nuevo juego" sigue conectada al partido nuevo.
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w.header.new_game_button.click()
    assert sb.rows["away"]["totals"][0].text() == "0"
    w.home.errors = 3                                     # E (de un partido guardado)
    w.header.errors_changed.emit()
    assert sb.rows["home"]["totals"][2].text() == "3"     # E
    w.close()
    assert not sb.isVisible()


def test_scoreboard_score_mode_hides_innings(app):
    w = MainWindow()
    w.show()
    w.show_scorecard()
    w.header.obs_buttons["linescore"].click()
    sb = w.scoreboard
    app.processEvents()
    wide = sb.width()
    assert all(lbl.isVisible() for lbl in sb.rows["away"]["innings"])

    w.header.obs_buttons["score"].click()
    app.processEvents()
    assert w.scoreboard is sb and sb.isVisible()
    assert not any(lbl.isVisible() for lbl in sb.inning_headers + sb.rows["home"]["innings"])
    assert all(lbl.isVisible() for lbl in sb.rows["away"]["totals"])
    assert sb.width() < wide
    # En Score el conteo va apilado: una fila de círculos por bolas, strikes y outs.
    assert sb.count_stack.isVisible()
    assert (sb.balls.maximum, sb.strikes.maximum, sb.outs.maximum) == (3, 2, 2)
    assert sb.balls.y() < sb.strikes.y() < sb.outs.y()
    # Columnas: equipos | R H E | entrada y diamante | conteo, sin barra abajo.
    assert sb.situation_panel.isVisible()
    def x(widget):
        return widget.mapTo(sb, widget.rect().topLeft()).x()
    assert x(sb.rows["away"]["totals"][2]) < x(sb.bases) < x(sb.count_stack)
    w.away_panel.editor.balls_count.setValue(1)
    assert sb.balls.value == 1

    w.header.obs_buttons["linescore"].click()
    app.processEvents()
    assert all(lbl.isVisible() for lbl in sb.inning_headers)
    # Linescore: las mismas columnas a la derecha de E, después de las entradas.
    assert sb.situation_panel.isVisible()
    assert x(sb.rows["away"]["innings"][-1]) < x(sb.rows["away"]["totals"][2]) < x(sb.bases)
    w.close()


def test_scoreboard_slim_single_line(app):
    w = MainWindow()
    w.show()
    w.show_scorecard()
    w.header.set_team_name("away", "SUTERM")
    w.header.obs_buttons["slim"].click()
    sb = w.scoreboard
    app.processEvents()
    assert sb.mode == "slim"
    assert sb.slim_panel.isVisible()
    assert not sb.grid_panel.isVisible() and sb.situation_panel.isVisible()
    # Slim | entrada y diamante | conteo, en la misma línea.
    def x(widget):
        return widget.mapTo(sb, widget.rect().topLeft()).x()
    assert x(sb.slim_names["home"]) < x(sb.bases) < x(sb.count_stack)
    assert sb.slim_names["away"].text() == "Suterm" and sb.slim_runs["away"].text() == "0"
    assert sb.inning_label.text() == "▲ 1ª"
    w.away_panel.editor.balls_count.setValue(3)
    assert sb.balls.value == 3

    w.header.obs_buttons["linescore"].click()
    app.processEvents()
    assert sb.grid_panel.isVisible() and not sb.slim_panel.isVisible()
    w.close()


def strike_out_innings(team, innings, runs_in=None):
    """Tres K por entrada; en ``runs_in`` el primero de la entrada da HR. El
    turno que abre cada entrada sale de las ya capturadas."""
    for inning in innings:
        states = compute_innings(team)
        slot = states[inning - 2].next_leadoff if inning > 1 else 0
        hr = inning == runs_in
        for k in range(3 + hr):
            play(team, (slot + k) % 9, inning, "HR" if hr and k == 0 else "K")


def test_home_winning_after_top_of_ninth_does_not_bat():
    from boxscore.scorecard import (
        CELL_NEXT_INNING, CELL_NOT_NEEDED, cell_state, inning_texts, mark_game_over,
        next_cell, pending_cell)
    away, home = TeamGame(name="A"), TeamGame(name="H")
    strike_out_innings(away, range(1, 9))
    strike_out_innings(home, range(1, 9), runs_in=2)   # el local gana 1-0
    a, h = compute_innings(away), compute_innings(home)
    assert not mark_game_over(a, h)                    # falta la alta de la 9ª
    assert game_situation(away, a, home, h).batting == "away"

    strike_out_innings(away, [9])
    a, h = compute_innings(away), compute_innings(home)
    assert mark_game_over(a, h)
    assert game_situation(away, a, home, h) is None    # Final
    assert pending_cell(h) is None
    ninth = h[8]
    assert ninth.not_needed
    for slot in range(9):
        assert cell_state(home, h, home.lineup[slot][0], slot, 9) == CELL_NOT_NEEDED
    # La 8ª ya no dice "→ 9ª" y Siguiente no lleva a la 9ª.
    eighth = h[7]
    leadoff = eighth.next_leadoff
    assert cell_state(home, h, home.lineup[leadoff][0], leadoff, 8) != CELL_NEXT_INNING
    assert next_cell(h, eighth.third_out_slot, 8) is None
    assert inning_texts(h) == ["0", "1", "0", "0", "0", "0", "0", "0", "X"]
    assert inning_texts(a, "-")[8] == "0"


def test_home_tied_or_losing_still_bats_ninth():
    from boxscore.scorecard import mark_game_over
    away, home = TeamGame(name="A"), TeamGame(name="H")
    strike_out_innings(away, range(1, 10), runs_in=9)  # el visitante empata en la 9ª
    strike_out_innings(home, range(1, 9), runs_in=2)
    a, h = compute_innings(away), compute_innings(home)
    assert not mark_game_over(a, h)
    assert game_situation(away, a, home, h).batting == "home"


def test_home_ninth_blocked_and_x_in_scoreboard(app):
    from PySide6.QtCore import Qt
    from boxscore.widgets.lineup_table import FIRST_INNING_COL
    w = MainWindow()
    w.show()
    w.show_scorecard()
    w.header.obs_buttons["linescore"].click()
    sb = w.scoreboard
    strike_out_innings(w.home, range(1, 9), runs_in=2)
    w.home_table.play_changed()
    strike_out_innings(w.away, range(1, 9))
    w.away_table.play_changed()
    cell = w.home_table.item(0, FIRST_INNING_COL + 8)
    assert cell.flags() & Qt.ItemFlag.ItemIsEnabled         # aún falta la alta de la 9ª
    assert sb.rows["home"]["innings"][8].text() == ""

    strike_out_innings(w.away, [9])
    w.away_table.play_changed()                              # 3er out de la alta de la 9ª
    assert not cell.flags() & Qt.ItemFlag.ItemIsEnabled      # baja de la 9ª bloqueada
    assert sb.rows["home"]["innings"][8].text() == "X"
    assert sb.inning_label.text() == "Final"
    assert w.header.inning_label.text() == "Final"
    # Con la casilla activa en la 9ª, la captura queda bloqueada.
    w.home_table.set_current(w.home.lineup[0][0], 9)
    assert w.home_table.capture_lock()
    assert not w.home_panel.editor.body.isEnabled()

    # Si se corrige la alta y el visitante empata, el local vuelve a batear.
    lead = w.away_table.states[8].leadoff
    w.away.lineup[lead][0].plays[9].set_result("HR")
    w.away_table.play_changed()
    assert cell.flags() & Qt.ItemFlag.ItemIsEnabled
    assert sb.rows["home"]["innings"][8].text() == ""
    assert not w.home_table.capture_lock()
    w.close()
