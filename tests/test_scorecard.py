from boxscore.models import Batter, PlateAppearance, TeamGame
from boxscore.scorecard import (
    CELL_EMPTY,
    CELL_INACTIVE,
    CELL_NEXT_INNING,
    CELL_PLAYED,
    CELL_SKIPPED,
    batter_line,
    cell_state,
    compute_innings,
    next_cell,
    previous_cell,
)


def play(result, notation="", **kw):
    p = PlateAppearance()
    p.set_result(result)
    p.notation = notation
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def example_team():
    """1ra entrada del ejemplo: 3 sencillos (uno out en base) y DP de Carlos
    (Tyler es el corredor puesto out)."""
    team = TeamGame(name="Athletics")
    names = ["Jacob", "Tyler", "Shea", "Carlos", "Donovan", "Tommy", "Jeff", "Lawrence", "Darell"]
    for slot, name in zip(team.lineup, names):
        slot[0].name = name
    b = [slot[0] for slot in team.lineup]
    b[0].plays[1] = play("1B")
    b[1].plays[1] = play("1B", "9")
    b[2].plays[1] = play("1B", "7", out_on_base=True)
    b[3].plays[1] = play("DP", "4-6-3", dp_runner=1)
    return team, b


def test_third_out_closes_inning_and_marks_next_leadoff():
    team, b = example_team()
    states = compute_innings(team)
    first = states[0]
    assert first.complete and first.outs == 3
    assert first.batted == [0, 1, 2, 3]
    assert first.third_out_slot == 3
    assert first.next_leadoff == 4  # Donovan abre la 2da
    assert first.lob == 1  # Jacob queda en base (Tyler fue out en el DP)
    assert first.hits == 3 and first.runs == 0

    assert cell_state(team, states, b[3], 3, 1) == CELL_PLAYED
    assert cell_state(team, states, b[4], 4, 1) == CELL_NEXT_INNING  # → 2ª
    for slot in range(5, 9):
        assert cell_state(team, states, b[slot], slot, 1) == CELL_SKIPPED
    assert cell_state(team, states, b[4], 4, 2) == CELL_EMPTY
    assert states[1].leadoff == 4 and states[1].next_to_bat == 4


def test_next_and_previous_navigation():
    team, _ = example_team()
    states = compute_innings(team)
    assert next_cell(states, 0, 1) == (1, 1)
    assert next_cell(states, 3, 1) == (4, 2)  # tras el 3er out: Donovan en la 2da
    assert previous_cell(states, 4, 2) == (3, 1)
    assert previous_cell(states, 0, 1) is None


def test_batter_stats_from_plays():
    team, b = example_team()
    b[0].plays[1].reached = 4  # Jacob anotó después
    b[0].plays[3] = play("BB")
    b[3].plays[1].rbi = 1
    states = compute_innings(team)
    jacob = batter_line(b[0], states)
    assert (jacob.ab, jacob.h, jacob.r, jacob.bb, jacob.lob) == (1, 1, 1, 1, 0)
    tyler = batter_line(b[1], states)
    assert (tyler.ab, tyler.h, tyler.lob) == (1, 1, 0)  # out en el DP
    carlos = batter_line(b[3], states)
    assert (carlos.ab, carlos.h, carlos.rbi) == (1, 0, 1)
    assert states[0].runs == 1 and states[0].lob == 0


def test_substitute_takes_slot_from_entered_inning():
    team, b = example_team()
    sub = Batter(name="Alika", entered_inning=2)
    team.lineup[0].append(sub)
    states = compute_innings(team)
    assert cell_state(team, states, b[0], 0, 1) == CELL_PLAYED
    assert cell_state(team, states, b[0], 0, 2) == CELL_INACTIVE
    assert cell_state(team, states, sub, 0, 1) == CELL_INACTIVE
    assert cell_state(team, states, sub, 0, 2) == CELL_EMPTY


def test_labels():
    assert play("1B", "9").label() == "1B-9"
    assert play("GO", "6-3").label() == "6-3"
    assert play("FO", "8").label() == "F8"
    assert play("DP", "4-6-3").label() == "4-6-3 DP"
    assert play("K").label() == "K"
    assert play("SF", "8").label() == "SF8"


def test_double_play_without_runner_counts_one_out():
    """Un DP sin indicar al corredor ("3U DP") cuenta solo el out del bateador;
    al indicar al corredor suma el 2º."""
    team = TeamGame(name="X")
    b = [slot[0] for slot in team.lineup]
    b[0].plays[1] = play("1B")
    b[1].plays[1] = play("K")
    b[2].plays[1] = play("DP", "3U")
    first = compute_innings(team)[0]
    assert first.outs == 2 and not first.complete and first.next_to_bat == 3
    b[2].plays[1].dp_runner = 0
    first = compute_innings(team)[0]
    assert first.outs == 3 and first.complete and first.dp_outs == {0: 2}


def fc_team():
    """2da entrada: K del 6to, IH del 7mo, 1B del 8vo, K del 9no y FC del 1ro con
    out forzado del 8vo en segunda (el 3er out)."""
    team = TeamGame(name="Venados")
    b = [slot[0] for slot in team.lineup]
    for slot, result in enumerate(["K", "BB", "GO", "BB", "K"]):
        b[slot].plays[1] = play(result)
    b[5].plays[2] = play("K")
    b[6].plays[2] = play("IH", reached=2)
    b[7].plays[2] = play("1B")
    b[8].plays[2] = play("K")
    b[0].plays[2] = play("FC", "6", dp_runner=7)
    return team, b


def test_fc_runner_out_closes_inning_on_the_fc_batter():
    team, b = fc_team()
    states = compute_innings(team)
    second = states[1]
    assert second.leadoff == 5 and second.batted == [5, 6, 7, 8, 0]
    assert second.complete and second.third_out_slot == 0
    assert second.next_leadoff == 1                      # abre la 3ra el 2do, no el 1ro
    assert b[7].plays[2].dp_out and b[7].plays[2].dp_label(3) == "FC③"
    assert second.lob == 2                               # el 7mo y el del FC
    assert cell_state(team, states, b[1], 1, 2) == CELL_NEXT_INNING
    assert states[2].leadoff == 1


def test_fc_without_runner_does_not_add_an_out():
    team, b = fc_team()
    b[0].plays[2].dp_runner = None
    second = compute_innings(team)[1]
    assert not second.complete and second.outs == 2 and second.next_to_bat == 1
