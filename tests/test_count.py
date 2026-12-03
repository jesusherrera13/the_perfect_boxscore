import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from boxscore.models import TeamGame
from boxscore.scorecard import apply_walk, compute_innings
from boxscore.widgets.lineup_table import LineupPanel
from boxscore.widgets.play_editor import COUNT_SECONDS


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def run_out_clock(editor):
    for _ in range(COUNT_SECONDS):
        editor._count_timer.timeout.emit()


def team_with(*plays):
    """Equipo con las jugadas (resultado, base) de los primeros turnos en la 1ra."""
    team = TeamGame(name="X")
    for slot, (result, reached) in enumerate(plays):
        play = team.lineup[slot][0].play(1)
        play.set_result(result)
        play.reached = reached
    return team


def reached(team, n):
    return [team.lineup[s][0].plays[1].reached for s in range(n)]


@pytest.mark.parametrize(
    "plays, after, rbi",
    [
        ([], [], 0),                                        # bases vacías
        ([("1B", 1)], [2], 0),                              # 1ra → 2da
        ([("2B", 2)], [2], 0),                              # en 2da no está forzado
        ([("1B", 3), ("1B", 1)], [3, 2], 0),                # 3ra no forzado; 1ra → 2da
        ([("2B", 2), ("1B", 1)], [3, 2], 0),                # 1ra y 2da → 2da y 3ra
        ([("3B", 3), ("2B", 2), ("1B", 1)], [4, 3, 2], 1),  # casa llena: anota, 1 RBI
    ],
)
def test_walk_forces_runners(plays, after, rbi):
    team = team_with(*plays)
    slot = len(plays)
    apply_walk(team, compute_innings(team), slot, 1)
    batter_play = team.lineup[slot][0].plays[1]
    assert batter_play.result == "BB" and batter_play.reached == 1
    assert reached(team, slot) == after
    assert batter_play.rbi == rbi


def test_four_balls_walk_after_countdown(app):
    team = team_with(("1B", 1))
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[1][0], 1)
    editor.balls_count.setValue(4)
    assert editor.count_status.text() == f"Base por bolas en {COUNT_SECONDS} s"
    assert not team.lineup[1][0].plays[1].is_set      # todavía no se aplica
    run_out_clock(editor)
    assert team.lineup[1][0].plays[1].result == "BB"
    assert team.lineup[0][0].plays[1].reached == 2
    assert table.current()[1:] == (2, 1)              # avanzó solo al turno 3
    assert editor.balls_count.value() == 0 and editor.balls_count.isEnabled()
    assert editor.count_status.text() == ""


def test_three_strikes_is_k_and_adds_an_out(app):
    team = TeamGame(name="X")
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[0][0], 1)
    editor.strikes_count.setValue(3)
    assert editor.count_status.text().startswith("Ponche en")
    run_out_clock(editor)
    assert team.lineup[0][0].plays[1].result == "K"
    assert table.states[0].outs == 1
    assert table.current()[1:] == (1, 1)              # avanzó solo al turno 2


def test_lowering_count_cancels_countdown(app):
    team = TeamGame(name="X")
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[0][0], 1)
    editor.strikes_count.setValue(3)
    editor.strikes_count.setValue(2)                   # corrección antes de 5 s
    assert not editor._count_timer.isActive() and editor.count_status.text() == ""
    run_out_clock(editor)
    assert not team.lineup[0][0].plays[1].is_set


def test_count_resets_when_changing_batter(app):
    team = TeamGame(name="X")
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[0][0], 1)
    editor.balls_count.setValue(2)
    editor.strikes_count.setValue(1)
    table.set_current(team.lineup[0][0], 2)
    assert (editor.balls_count.value(), editor.strikes_count.value()) == (0, 0)


def test_third_out_strikeout_moves_to_next_inning(app):
    team = team_with(("K", 0), ("GO", 0))
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[2][0], 1)
    editor.strikes_count.setValue(3)
    run_out_clock(editor)
    assert table.states[0].complete
    assert table.current()[1:] == (3, 2)              # turno 4 abre la 2ª entrada


def test_count_has_only_circles(app):
    from PySide6.QtWidgets import QPushButton

    team = TeamGame(name="X")
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[0][0], 1)
    balls = editor.balls_count
    assert not balls.findChildren(QPushButton)          # sin botones − / +
    balls.circles.clicked.emit(2)
    assert balls.value() == 2
    assert balls.circles.filled() == 2 and balls.circles.maximum == 4
    balls.circles.clicked.emit(1)
    assert balls.value() == 1
    strikes = editor.strikes_count
    assert not strikes.findChildren(QPushButton)
    strikes.circles.clicked.emit(3)
    assert strikes.value() == 3
    assert editor.count_status.text().startswith("Ponche en")


def test_clicking_circles_sets_count(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    team = TeamGame(name="X")
    panel = LineupPanel(team)
    panel.show()
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[0][0], 1)
    circles = editor.balls_count.circles

    def click(i):
        QTest.mouseClick(circles, Qt.MouseButton.LeftButton, pos=circles.circle_center(i).toPoint())

    click(2)
    assert editor.balls_count.value() == 3          # 3er círculo: 3 bolas
    click(2)
    assert editor.balls_count.value() == 2          # mismo círculo otra vez: se apaga
    click(0)
    assert editor.balls_count.value() == 1
    strikes = editor.strikes_count.circles
    QTest.mouseClick(strikes, Qt.MouseButton.LeftButton, pos=strikes.circle_center(2).toPoint())
    assert editor.strikes_count.value() == 3
    assert editor.count_status.text().startswith("Ponche en")
    # Los outs no se pueden cambiar con clic
    outs = editor.outs_display.circles
    QTest.mouseClick(outs, Qt.MouseButton.LeftButton, pos=outs.circle_center(1).toPoint())
    assert editor.outs_display.value() == 0


def test_clear_does_not_ask(app, monkeypatch):
    """Limpiar ya no pide confirmación (se puede deshacer)."""
    from PySide6.QtWidgets import QMessageBox

    team = team_with(("1B", 1))
    panel = LineupPanel(team)
    table, editor = panel.table, panel.editor
    table.set_current(team.lineup[0][0], 1)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a))
    editor.clear_button.click()
    assert not team.lineup[0][0].plays[1].is_set
    assert asked == []
