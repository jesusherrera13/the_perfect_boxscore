import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit

from boxscore.main_window import HOME_TAB, MainWindow
from boxscore.models import Pitcher, PlateAppearance, TeamGame, innings_pitched
from boxscore.scorecard import pitcher_at, pitching_lines, pitching_totals
from boxscore.storage import GameStorage, team_from_dict, team_to_dict
from boxscore.widgets.pitching_table import COL_NAME, FIRST_STAT_COL
from boxscore.widgets.scorecard_window import BATTING_VIEW, PITCHING_VIEW


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def play(result, **kw):
    p = PlateAppearance()
    p.set_result(result)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def batting_team():
    """1ra: 1B, 2B (anota el del 1B), K, GO, BB, HR (2 carreras), FO.
    2da (abre el 8): 3B, HBP, K, K, K... (3 outs con 8, 9 y 1 tras el 3B y el HBP)."""
    team = TeamGame(name="SUTERM")
    b = [slot[0] for slot in team.lineup]
    for i, x in enumerate(b):
        x.name = f"Bateador {i + 1}"
    b[0].plays[1] = play("1B", reached=4)
    b[1].plays[1] = play("2B")
    b[2].plays[1] = play("K")
    b[3].plays[1] = play("GO")
    b[4].plays[1] = play("BB", reached=4)  # anota con el HR
    b[5].plays[1] = play("HR")
    b[6].plays[1] = play("FO")
    # 2da: abre el 8 (índice 7)
    b[7].plays[2] = play("3B")
    b[8].plays[2] = play("HBP")
    b[0].plays[2] = play("K")
    b[1].plays[2] = play("ꓘ")
    b[2].plays[2] = play("GO")
    return team


def test_innings_pitched_format():
    assert innings_pitched(0) == "0"
    assert innings_pitched(5) == "1.2"
    assert innings_pitched(6) == "2"


def test_starter_gets_everything_without_relievers():
    lines = pitching_lines([Pitcher(name="Abridor")], batting_team())
    (line,) = lines
    assert line.ip == "2"
    assert (line.h, line.singles, line.doubles, line.triples, line.hr) == (4, 1, 1, 1, 1)
    assert line.r == 3 and line.k == 3 and line.bb == 1 and line.hbp == 1


def test_reliever_takes_turns_from_inning_and_outs():
    starter = Pitcher(name="Abridor")
    # Entra en la 1ra con 2 outs: le toca desde el BB.
    reliever = Pitcher(name="Relevista", entered_inning=1, entered_outs=2)
    lines = pitching_lines([starter, reliever], batting_team())
    first, second = lines
    assert first.ip == "0.2" and first.h == 2 and first.r == 1 and first.k == 1
    assert second.ip == "1.1" and second.bb == 1 and second.hr == 1 and second.r == 2
    assert second.triples == 1 and second.hbp == 1 and second.k == 2
    total, typed = pitching_totals([starter, reliever], lines)
    assert total.outs == 6 and total.r == 3 and typed["er"] == 3


def test_pitcher_at_ignores_relievers_without_entry():
    a, b = Pitcher(), Pitcher(entered_inning=None)
    assert pitcher_at([a, b], 5, 0) is a
    c = Pitcher(entered_inning=3, entered_outs=1)
    assert pitcher_at([a, c], 3, 0) is a and pitcher_at([a, c], 3, 1) is c


def test_er_override_and_storage_round_trip():
    team = TeamGame(name="Familia")
    team.pitchers = [Pitcher(name="Datica", er=2, pitches=80, balks=1),
                     Pitcher(player_id=7, entered_inning=5, entered_outs=2)]
    copy = team_from_dict(team_to_dict(team), "X")
    assert [(p.name, p.er, p.pitches, p.balks) for p in copy.pitchers][0] == ("Datica", 2, 80, 1)
    assert (copy.pitchers[1].player_id, copy.pitchers[1].entered_inning,
            copy.pitchers[1].entered_outs, copy.pitchers[1].er) == (7, 5, 2, None)
    # Partidos de antes: solo el abridor en blanco.
    assert len(team_from_dict({"name": "Y"}, "Y").pitchers) == 1


def test_tabs_counts_and_reliever_capture(app, tmp_path):
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    w.home.lineup = batting_team().lineup
    w.away.name, w.home.name = "Familia", "SUTERM"
    w._build(w.snapshot())
    sc = w.scorecard
    assert sc.team_counts[1].text() == "9" and sc.team_counts[0].text() == "0"
    assert sc.view == BATTING_VIEW and w.editor_stack.isVisible()

    sc.view_tabs.setCurrentIndex(PITCHING_VIEW)
    assert not w.editor_stack.isVisible() and sc.pitching_stack.isVisible()
    assert sc.pitching_stack.currentWidget() is w.away_pitching
    panel = w.away_pitching
    assert "SUTERM" in panel.note.text()
    assert panel.table.item(0, FIRST_STAT_COL).text() == "2"  # IN del abridor
    assert sc.pitcher_count.text() == "1"

    panel.add_button.click()
    assert sc.pitcher_count.text() == "2" and len(w.away.pitchers) == 2
    cell = panel.table.cellWidget(1, COL_NAME)
    name = cell.findChild(QComboBox, "pitcherName")
    assert name.lineEdit().placeholderText() == "Relevista 1 (provisional)"
    assert name.property("provisional") is True
    cell.findChild(QComboBox, "enteredOuts").setCurrentIndex(2)  # 1ra, 2 outs
    assert panel.table.item(1, FIRST_STAT_COL).text() == "1.1"
    assert panel.table.item(0, FIRST_STAT_COL).text() == "0.2"
    total_row = panel.table.rowCount() - 1
    assert panel.table.item(total_row, FIRST_STAT_COL).text() == "2"
    # ER: vacío = R (3 en total); corregida a 0 en el relevista
    er_col = FIRST_STAT_COL + 7
    er = panel.table.cellWidget(1, er_col)
    assert isinstance(er, QLineEdit) and er.placeholderText() == "2"
    er.setText("0")
    er.textEdited.emit("0")
    assert panel.table.item(total_row, er_col).text() == "1"
    name.setEditText("Osuna Ulises")
    assert w.away.pitchers[1].name == "Osuna Ulises" and name.property("provisional") is False

    # Cambiar de equipo muestra a sus lanzadores
    sc.tabs.setCurrentIndex(HOME_TAB)
    assert sc.pitching_stack.currentWidget() is w.home_pitching and sc.pitcher_count.text() == "1"
    sc.view_tabs.setCurrentIndex(BATTING_VIEW)
    assert w.editor_stack.isVisible()

    w.save()
    again = MainWindow(GameStorage(tmp_path / "partido.json"))
    assert [p.name for p in again.away.pitchers] == ["", "Osuna Ulises"]
    assert again.away.pitchers[1].er == 0 and again.away.pitchers[1].entered_outs == 2
    w.close(); again.close()
