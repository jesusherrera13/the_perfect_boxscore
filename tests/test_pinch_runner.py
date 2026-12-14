"""Corredor emergente: el bateador conserva su turno; el corredor, lo que pasó
desde la base donde entró (R, SB, PK, LOB), sin turno al bat."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from boxscore.models import Batter, PlateAppearance, TeamGame
from boxscore.scorecard import (
    CELL_EMPTY,
    CELL_INACTIVE,
    CELL_PINCH_RUN,
    CELL_PLAYED,
    batter_line,
    cell_state,
    compute_innings,
)
from boxscore.storage import game_from_dict, game_to_dict, play_from_dict, play_to_dict, SavedGame
from boxscore.widgets.lineup_table import FIRST_INNING_COL, LineupPanel


def play(result, **kw):
    p = PlateAppearance()
    p.set_result(result)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def team_with_runner(**kw):
    """Turno 1: Jacob batea sencillo y corre por él Ramón (sustituto 1)."""
    team = TeamGame(name="A")
    jacob = team.lineup[0][0]
    jacob.name = "Jacob"
    ramon = Batter(name="Ramón", entered_inning=1)
    team.lineup[0].append(ramon)
    single = play("1B", **kw)
    single.set_pinch_runner(1)
    jacob.plays[1] = single
    return team, jacob, ramon, single


def test_runner_scores_and_steals_after_entering():
    team, jacob, ramon, single = team_with_runner(rbi=0)
    single.stolen_bases = {2}
    single.reached = 4  # robó 2da y anotó después
    states = compute_innings(team)
    bat, run = batter_line(jacob, states, team), batter_line(ramon, states, team)
    assert (bat.pa, bat.ab, bat.h, bat.r, bat.sb) == (1, 1, 1, 0, 0)
    assert (run.pa, run.ab, run.h, run.r, run.sb) == (0, 0, 0, 1, 1)
    assert states[0].runs == 1  # la carrera de la entrada no cambia
    # Sin repartir (sin team): todo es del bateador, como antes.
    assert batter_line(jacob, states).r == 1


def test_steals_before_the_change_stay_with_batter():
    team, jacob, ramon, single = team_with_runner()
    single.stolen_bases = {2, 3}
    single.reached = 3
    single.set_pinch_runner(1, 2)  # entró en 2da: el robo de 2da fue del bateador
    states = compute_innings(team)
    assert batter_line(jacob, states, team).sb == 1
    assert batter_line(ramon, states, team).sb == 1


def test_pickoff_and_lob_go_to_runner():
    team, jacob, ramon, single = team_with_runner()
    single.out_on_base = single.picked_off = True
    states = compute_innings(team)
    assert batter_line(ramon, states, team).pk == 1
    assert batter_line(jacob, states, team).pk == 0

    team, jacob, ramon, single = team_with_runner()
    for slot in (1, 2, 3):  # tres outs: Ramón se queda en 1ra
        team.lineup[slot][0].plays[1] = play("K")
    states = compute_innings(team)
    assert states[0].complete and states[0].lob == 1
    assert batter_line(ramon, states, team).lob == 1
    assert batter_line(jacob, states, team).lob == 0


def test_runner_bats_from_next_time_slot_comes_up():
    team, jacob, ramon, _ = team_with_runner()
    assert team.active_batter(0, 1) is jacob  # en la entrada del cambio, el turno es de Jacob
    assert team.active_batter(0, 2) is ramon
    states = compute_innings(team)
    assert cell_state(team, states, jacob, 0, 1) == CELL_PLAYED
    assert cell_state(team, states, ramon, 0, 1) == CELL_PINCH_RUN
    assert cell_state(team, states, jacob, 0, 2) == CELL_INACTIVE
    assert cell_state(team, states, ramon, 0, 2) == CELL_EMPTY


def test_pinch_base_limited_to_where_batter_got():
    p = play("1B")
    p.set_pinch_runner(1, 3)
    assert p.pinch_base == 1  # no pasa de donde llegó
    p.reached = 3
    p.set_pinch_runner(1, 3)
    assert p.pinch_base == 3
    p.reached = 2
    assert p.fix_pinch_runner() and p.pinch_base == 2
    p.set_result("K")  # ya no se embasó: sin corredor
    assert p.pinch_runner is None and p.pinch_base == 0
    hr = play("HR")
    hr.set_pinch_runner(1)
    assert not hr.has_pinch_runner


def test_storage_round_trip_and_old_games():
    team, jacob, ramon, single = team_with_runner()
    data = game_to_dict(SavedGame(away=team))
    loaded = game_from_dict(data).away
    p = loaded.lineup[0][0].plays[1]
    assert (p.pinch_runner, p.pinch_base) == (1, 1)
    assert loaded.pinch_runner_of(0, p) is loaded.lineup[0][1]
    old = play_to_dict(play("1B"))
    del old["pinch_runner"], old["pinch_base"]  # partido guardado antes del cambio
    p = play_from_dict(old)
    assert p.pinch_runner is None and not p.has_pinch_runner


# ------------------------------------------------------------------ interfaz
@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def press(editor, text):
    for btn in editor.window().findChildren(QPushButton):
        if ((btn.text() == text or btn.property("code") == text)  # "GO" aunque diga "RO"
                and btn.isVisible() and btn.isEnabled()):
            btn.click()
            return
    raise AssertionError(f"botón {text!r} no disponible")


def test_assign_from_editor_cells_and_undo(app):
    team = TeamGame(name="X")
    team.lineup[0][0].name = "Jacob"
    ramon = Batter(name="Ramón")
    team.lineup[0].append(ramon)
    panel = LineupPanel(team)
    panel.show()
    table, editor = panel.table, panel.editor
    jacob = team.lineup[0][0]
    table.set_current(jacob, 1)
    press(editor, "1B")
    press(editor, "Ramón")                # corre por Jacob desde 1ra
    single = jacob.plays[1]
    assert (single.pinch_runner, single.pinch_base) == (1, 1)
    assert ramon.entered_inning == 1      # entra al juego en esa entrada
    press(editor, "SB 2")
    rows = table._rows()
    jacob_row = next(r for r, (_, _, b) in enumerate(rows) if b is jacob)
    ramon_row = next(r for r, (_, _, b) in enumerate(rows) if b is ramon)
    assert table.item(jacob_row, FIRST_INNING_COL).text() == "1B\nCE"
    assert table.item(ramon_row, FIRST_INNING_COL).text() == "CE\nBR2"  # SB (bases robadas) en español
    # Clic en la casilla del corredor: abre la jugada del bateador.
    table.set_current(team.lineup[1][0], 1)
    table._on_cell_clicked(ramon_row, FIRST_INNING_COL)
    assert table.current()[0] is jacob

    editor.undo_button.click()            # deshace el robo
    editor.undo_button.click()            # deshace el corredor emergente
    assert jacob.plays[1].pinch_runner is None and ramon.entered_inning is None
    editor.redo_button.click()
    assert jacob.plays[1].pinch_runner == 1 and ramon.entered_inning == 1

    press(editor, "Ramón")                # otro clic lo quita
    assert jacob.plays[1].pinch_runner is None and ramon.entered_inning is None
    press(editor, "Ramón")
    editor._clear()                       # limpiar la jugada también lo quita
    assert ramon.entered_inning is None
    assert team.active_batter(0, 1) is jacob


def test_removing_runner_sub_clears_reference(app):
    team, jacob, ramon, single = team_with_runner()
    panel = LineupPanel(team)
    table = panel.table
    table.select_batter(ramon)
    table.remove_selected()
    QApplication.processEvents()
    assert single.pinch_runner is None


def test_pdf_export_with_pinch_runner(app, tmp_path):
    from boxscore.pdf_export import export_pdf
    team, jacob, ramon, single = team_with_runner()
    single.stolen_bases, single.reached = {2}, 4
    path = export_pdf(tmp_path / "pr.pdf", team, TeamGame(name="B"))
    assert path.exists() and path.stat().st_size > 0
