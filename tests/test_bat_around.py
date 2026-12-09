"""Vuelta al orden: batean los 9 en la entrada sin 3 outs y la entrada sigue en
otra columna ("6 (2)")."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from boxscore.ejp_sync import team_batting
from boxscore.models import PlateAppearance, TeamGame
from boxscore.scorecard import (
    CELL_EMPTY,
    CELL_NEXT_INNING,
    compute_innings,
    missing_continuation,
    next_cell,
    pending_cell,
    previous_cell,
    runners_on_base,
    runs_by_inning,
)
from boxscore.storage import team_from_dict, team_to_dict
from boxscore.widgets.lineup_table import FIRST_INNING_COL, LineupTable


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def play(result, **kw):
    p = PlateAppearance()
    p.set_result(result)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def batting_around() -> TeamGame:
    """1ra entrada: los 9 batean con 2 outs; 4 anotan y quedan 3 en base
    (1ra, 2da y 3ra). Le toca otra vez al 1 en la misma entrada."""
    team = TeamGame(name="SUTERM")
    for i, slot in enumerate(team.lineup):
        slot[0].name = f"B{i + 1}"
    b = [slot[0] for slot in team.lineup]
    b[0].plays[1] = play("BB", reached=4)
    b[1].plays[1] = play("1B", reached=4)
    b[2].plays[1] = play("K")
    b[3].plays[1] = play("2B", reached=4)
    b[4].plays[1] = play("1B", reached=4)
    b[5].plays[1] = play("BB")              # 1ra -> luego 3ra
    b[5].plays[1].reached = 3
    b[6].plays[1] = play("BB")
    b[6].plays[1].reached = 2
    b[7].plays[1] = play("BB")              # 1ra
    b[8].plays[1] = play("FO")              # 2do out
    return team


def test_full_column_needs_continuation():
    team = batting_around()
    states = compute_innings(team)
    first = states[0]
    assert first.full and not first.complete and first.outs == 2
    assert missing_continuation(states) == 1
    # Sin la columna nueva no hay a dónde seguir.
    assert pending_cell(states) is None


def test_continuation_column_carries_outs_and_runners():
    team = batting_around()
    assert team.insert_column(1) == 2
    assert team.columns[:3] == [1, 1, 2] and team.n_columns == 10
    assert team.column_label(1) == "1" and team.column_label(2) == "1 (2)"
    assert team.column_label(3) == "2" and team.first_column(2) == 3
    states = compute_innings(team)
    cont = states[1]
    assert cont.inning == 1 and cont.column == 2
    assert cont.leadoff == 0 and cont.outs == 2 and cont.next_to_bat == 0
    assert pending_cell(states) == (0, 2)
    # Los corredores de la columna anterior siguen en base.
    assert sorted(runners_on_base(team, states, 0, 2)) == [1, 2, 3]
    assert next_cell(states, 8, 1) == (0, 2)
    assert previous_cell(states, 0, 2) == (8, 1)

    # El 1 batea otra vez en la misma entrada: rola, 3er out.
    b = [slot[0] for slot in team.lineup]
    b[0].plays[2] = play("GO")
    states = compute_innings(team)
    assert states[0].complete and states[1].complete and states[1].closes
    assert not states[0].closes
    assert states[1].lob == 3  # los 3 de la columna anterior
    assert states[0].lob == 0
    assert states[2].inning == 2 and states[2].leadoff == 1  # abre el 2
    assert next_cell(states, 0, 2) == (1, 3)
    from boxscore.scorecard import cell_state
    assert cell_state(team, states, b[1], 1, 2) == CELL_NEXT_INNING
    assert cell_state(team, states, b[1], 1, 3) == CELL_EMPTY
    # Carreras de la entrada: 4 (todas en la 1ra columna).
    assert runs_by_inning(states)[:2] == [4, None]


def test_storage_keeps_columns():
    team = batting_around()
    team.insert_column(1)
    team.lineup[0][0].plays[2] = play("GO")
    loaded = team_from_dict(team_to_dict(team), "X")
    assert loaded.columns == team.columns
    assert loaded.lineup[0][0].plays[2].result == "GO"
    # Partidos de antes (sin "columns"): una columna por entrada.
    data = team_to_dict(TeamGame(name="A"))
    del data["columns"]
    assert team_from_dict(data, "A").columns == list(range(1, 10))


def test_server_gets_the_inning_not_the_column():
    team = batting_around()
    team.insert_column(1)
    team.lineup[0][0].plays[2] = play("GO")
    team.lineup[1][0].plays[3] = play("K")  # 2da entrada, columna 3
    lines = team_batting(team, 1)
    assert [a["inning"] for a in lines[0]["plate_appearances"]] == [1, 1]
    assert [a["inning"] for a in lines[1]["plate_appearances"]] == [1, 2]


def test_table_adds_and_removes_the_column(app):
    team = batting_around()
    table = LineupTable(team)
    # Al cargar el lineup con los 9 bateados se agrega la columna "1 (2)".
    assert team.columns[:2] == [1, 1]
    assert table.horizontalHeaderItem(FIRST_INNING_COL + 1).text() == "1 (2)"
    assert table.columnCount() == FIRST_INNING_COL + 10
    # Corregir la jugada del 9 a un 3er out: la columna vacía ya no hace falta.
    b9 = team.lineup[8][0]
    table.set_current(b9, 1)
    b9.plays[1].set_result("K")
    team.lineup[7][0].plays[1].set_result("K")
    table.play_changed()
    assert team.columns == list(range(1, 10))
    assert table.columnCount() == FIRST_INNING_COL + 9
    # Deshacer regresa la jugada y la columna.
    table.undo()
    assert team.columns[:2] == [1, 1]
    assert table.horizontalHeaderItem(FIRST_INNING_COL + 1).text() == "1 (2)"


def test_next_after_ninth_batter_goes_to_new_column(app):
    team = batting_around()
    b9 = team.lineup[8][0]
    del b9.plays[1]
    table = LineupTable(team)
    assert team.columns == list(range(1, 10))  # aún faltaba el 9
    table.set_current(b9, 1)
    b9.play(1).set_result("FO")
    table.play_changed()
    assert team.columns[:2] == [1, 1]
    table.go(+1)
    batter, slot, column = table.current()
    assert batter is team.lineup[0][0] and slot == 0 and column == 2
