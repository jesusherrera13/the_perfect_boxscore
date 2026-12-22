import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from boxscore.main_window import MainWindow
from boxscore.models import Batter, TeamGame
from boxscore.widgets.lineup_table import (
    FIRST_INNING_COL,
    FIRST_STAT_COL,
    LineupPanel,
    LineupTable,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def flush(app):
    app.processEvents()  # ejecuta el rebuild diferido (QTimer 0)


def press(editor, text):
    """Hace clic en el botón del panel de captura (o de su barra) con ese texto
    (o con ese código de jugada: "GO" aunque en español diga "RO")."""
    for btn in editor.window().findChildren(QPushButton):
        if ((btn.text() == text or btn.property("code") == text)
                and btn.isVisible() and btn.isEnabled()):
            btn.click()
            return
    raise AssertionError(f"botón {text!r} no disponible")


def cell(table, row, inning):
    return table.item(row, FIRST_INNING_COL + inning - 1)


def test_capture_flow_third_out_moves_to_next_inning(app):
    w = MainWindow()
    w.show()
    w.show_scorecard()
    panel, table, editor = w.away_panel, w.away_table, w.away_panel.editor
    names = ["Jacob", "Tyler", "Shea", "Carlos", "Donovan", "Tommy", "Jeff", "Lawrence", "Darell"]
    for slot, name in zip(w.away.lineup, names):
        slot[0].name = name

    table.set_current(w.away.lineup[0][0], 1)
    assert table.current()[0].name == "Jacob" and table.current()[2] == 1
    press(editor, "1B")                 # Jacob: sencillo, llega a 1ra
    assert w.away.lineup[0][0].plays[1].reached == 1
    editor.next_button.click()
    assert table.current()[0].name == "Tyler"
    press(editor, "1B"); press(editor, "9")
    editor.next_button.click()
    press(editor, "1B"); press(editor, "7"); press(editor, "✕  Out en base")
    editor.next_button.click()
    assert table.current()[0].name == "Carlos"
    assert editor.outs_display.value() == 1
    press(editor, "DP")
    editor.play.notation = "4-6-3"; editor.changed.emit()
    # Tyler fue el otro out del DP (Jacob queda en base).
    next(b for b in editor.dp_group.buttons() if "Tyler" in b.text()).click()
    assert cell(table, 3, 1).text() == "4-6-3 DP"

    # 3er out: Donovan marcado "→ 2ª"; las demás casillas siguen libres
    assert cell(table, 4, 1).text() == "→ 2ª"
    for row in range(4, 9):
        assert cell(table, row, 1).flags() & Qt.ItemFlag.ItemIsEnabled
    editor.next_button.click()
    assert table.current()[0].name == "Donovan" and table.current()[2] == 2
    assert editor.outs_display.value() == 0

    # Estadísticas y marcador
    from boxscore.widgets.lineup_table import STATS
    lob_col = FIRST_STAT_COL + [attr for _, attr in STATS].index("lob")
    assert table.item(0, lob_col).text() == "1"  # LOB de Jacob
    assert w.away_table.line().hits == 3
    assert w.away_table.line().runs_by_inning[0] == 0

    # Jacob anota después: R en su fila y en el marcador
    table.set_current(w.away.lineup[0][0], 1)
    press(editor, "Home")
    assert table.item(0, FIRST_STAT_COL + 1).text() == "1"
    assert w.away_table.line().runs == 1


def test_action_bar_moves_and_substitutes(app):
    team = TeamGame(name="X")
    team.lineup[0][0].name = "A"
    team.lineup[1][0].name = "B"
    panel = LineupPanel(team)
    table = panel.table
    assert table.rowCount() == 11  # 9 + Totales + LOB
    table._select_row(0)
    panel.add_button.click()
    flush(app)
    assert table.rowCount() == 12 and table.selected_position() == (0, 1)
    table._select_row(0)
    panel.down_button.click()
    flush(app)
    assert [s[0].name for s in team.lineup[:2]] == ["B", "A"]
    table._select_row(2)
    panel.remove_button.click()
    flush(app)
    assert table.rowCount() == 11


def test_substitute_cells_follow_entered_inning(app):
    team = TeamGame(name="X")
    sub = Batter(name="Sub", entered_inning=3)
    team.lineup[0].append(sub)
    table = LineupTable(team)
    assert cell(table, 0, 2).flags() & Qt.ItemFlag.ItemIsEnabled      # titular en la 2da
    assert not cell(table, 0, 3).flags() & Qt.ItemFlag.ItemIsEnabled  # ya salió en la 3ra
    assert cell(table, 1, 3).flags() & Qt.ItemFlag.ItemIsEnabled      # sustituto en la 3ra
    assert not cell(table, 1, 2).flags() & Qt.ItemFlag.ItemIsEnabled


def test_ground_out_builds_play_from_two_position_rows(app):
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    table.set_current(table.team.lineup[0][0], 1)
    # Sin jugada no se ve la anotación (ni corrido ni impulsadas).
    assert not editor.notation_section.isVisible()
    assert not editor.generic_notation.isHidden() and editor.go_builder.isHidden()

    press(editor, "GO")
    assert editor.go_builder.isVisible() and not editor.generic_notation.isVisible()
    assert not editor.ground_out_notation.isVisible()
    assert [b.text() for b in editor.go_fielder_buttons] == list("123456789")
    assert [b.text() for b in editor.go_receiver_buttons] == list("123456789")
    assert not any(b.isEnabled() for b in editor.go_receiver_buttons)  # primero quien fildea

    def play():
        return table.team.lineup[0][0].plays[1]

    def checked(btns):
        return [b.text() for b in btns if b.isChecked()]

    editor.go_fielder_buttons[5].click()   # fildea el 6
    assert play().notation == "6"
    editor.go_receiver_buttons[2].click()  # tira al 3
    assert play().notation == "6-3" and play().label() == "6-3" and play().outs == 1
    assert checked(editor.go_fielder_buttons) == ["6"]
    assert checked(editor.go_receiver_buttons) == ["3"]
    editor.go_fielder_buttons[8].click()   # cambia quien fildea, conserva a quien tira
    assert play().notation == "9-3"
    editor.go_receiver_buttons[0].click()  # 9-1
    assert play().notation == "9-1"
    editor.go_fielder_buttons[2].click()
    editor.go_receiver_buttons[2].click()  # misma posición: desatendido
    assert play().notation == "3U"
    assert checked(editor.go_fielder_buttons) == checked(editor.go_receiver_buttons) == ["3"]

    press(editor, "DP")  # la parte del bateador en un DP usa las combinaciones
    assert editor.ground_out_notation.isVisible() and not editor.go_builder.isVisible()
    press(editor, "1B")  # otra jugada: regresan las posiciones
    assert editor.generic_notation.isVisible() and not editor.go_builder.isVisible()
    assert not hasattr(editor, "notation_edit")  # sin el campo "Otra..."


def test_ground_out_hides_running_and_splits_position_rows(app):
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    table.set_current(table.team.lineup[0][0], 1)
    # Bateador out o jonrón: sin corrido ni robos (como en RO).
    for result in ("K", "ꓘ", "GO", "FO", "LO", "DP", "SF", "SH", "HR"):
        press(editor, "1B")
        assert editor.running_caption.isVisible() and editor.running_row.isVisible()
        press(editor, result)
        assert not editor.running_caption.isVisible(), result
        assert not editor.running_row.isVisible(), result
    # Se embasó: sí corre.
    for result in ("1B", "IH", "2B", "3B", "BB", "IBB", "HBP", "K+", "ꓘ+", "FC", "ROE"):
        press(editor, result)
        assert editor.running_caption.isVisible() and editor.running_row.isVisible(), result

    editor.set_tall(True)  # en columna: fildea y tira a en dos renglones (5 + 4)
    press(editor, "GO")
    assert not editor.running_row.isVisible()
    for btns in (editor.go_fielder_buttons, editor.go_receiver_buttons):
        assert len({b.y() for b in btns[:5]}) == 1 and len({b.y() for b in btns[5:]}) == 1
        assert btns[5].y() > btns[0].y()


def test_parse_and_build_ground_out():
    from boxscore.widgets.play_editor import build_ground_out, parse_ground_out

    assert parse_ground_out("6-3") == ("6", "3")
    assert parse_ground_out("3U") == ("3", "3")
    assert parse_ground_out("6") == ("6", "")
    assert parse_ground_out("6-4-3") == ("", "")
    assert build_ground_out("9", "1") == "9-1"
    assert build_ground_out("4", "4") == "4U"
    assert build_ground_out("5", "") == "5"


def test_only_current_cell_is_highlighted(app):
    from boxscore.widgets.diamond import CURRENT_ROLE

    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table = panel.table
    table.set_current(table.team.lineup[0][0], 1)
    for _ in range(8):
        press(panel.editor, "BB")  # sin jugada no se puede avanzar
        panel.editor.next_button.click()
    for _ in range(7):
        panel.editor.prev_button.click()
    current = [r for r in range(9) if cell(table, r, 1).data(CURRENT_ROLE)]
    assert current == [1]  # solo el Bateador 2


def test_free_navigation_without_play(app):
    """Captura libre: se avanza o se salta a cualquier casilla sin jugada."""
    w = MainWindow()
    w.show()
    w.show_scorecard()
    table, editor = w.away_table, w.away_panel.editor
    first, second = w.away.lineup[0][0], w.away.lineup[1][0]
    table.set_current(first, 1)
    assert editor.next_button.isEnabled()
    table.go(+1)                                  # sin jugada: también avanza
    assert table.current()[0] is second
    table._on_cell_clicked(5, FIRST_INNING_COL + 3)   # cualquier casilla, otra entrada
    assert table.current()[0] is w.away.lineup[5][0] and table.current()[2] == 4
    press(editor, "1B")
    assert w.away.lineup[5][0].plays[4].result == "1B"
    table._on_cell_clicked(0, FIRST_INNING_COL)
    assert table.current()[0] is first


def test_stolen_bases_several_in_same_turn(app):
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    batter = table.team.lineup[0][0]
    table.set_current(batter, 1)
    assert not editor.steal_buttons[2].isEnabled()   # sin jugada no hay robo
    press(editor, "1B")
    press(editor, "SB 2")
    press(editor, "SB 3")
    play = batter.plays[1]
    assert play.stolen_bases == {2, 3} and play.reached == 3
    assert table.item(0, FIRST_STAT_COL + 6).text() == "2"   # SB
    press(editor, "SB H")
    assert play.scored and table.item(0, FIRST_STAT_COL + 6).text() == "3"
    press(editor, "SB 3")                                    # quitar un robo
    assert play.stolen_bases == {2, 4}
    press(editor, "K")                                       # out: sin robos
    assert play.stolen_bases == set() and table.item(0, FIRST_STAT_COL + 6).text() == "0"


def test_stolen_bases_shown_in_cell(app):
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    table.set_current(table.team.lineup[0][0], 1)
    press(editor, "1B")
    press(editor, "SB 2")
    press(editor, "SB 3")
    assert cell(table, 0, 1).text() == "1B\nBR2·3"  # SB (bases robadas) en español
    from boxscore.widgets.diamond import DIAMOND_ROLE
    assert cell(table, 0, 1).data(DIAMOND_ROLE).stolen == {2, 3}


def test_out_plays_have_no_diamond(app):
    from boxscore.widgets.diamond import DIAMOND_ROLE

    team = TeamGame(name="X")
    team.lineup[0][0].play(1).set_result("K")
    team.lineup[1][0].play(1).set_result("1B")
    team.lineup[2][0].play(1).set_result("GO")
    table = LineupTable(team)
    assert cell(table, 0, 1).data(DIAMOND_ROLE) is None
    assert cell(table, 0, 1).text() == "K"
    assert cell(table, 1, 1).data(DIAMOND_ROLE) is not None
    assert cell(table, 2, 1).data(DIAMOND_ROLE) is None


def test_play_editor_follows_active_tab(app):
    """La columna izquierda muestra el panel (barra + tabla) del equipo de la
    pestaña activa; la columna derecha, su captura de la jugada."""
    w = MainWindow()
    w.show()
    w.show_scorecard()
    assert w.scorecard.stack.currentWidget() is w.away_panel
    w.tabs.setCurrentIndex(1)
    assert w.scorecard.stack.currentWidget() is w.home_panel
    assert w.editor_stack.currentWidget() is w.home_panel.editor
    w.tabs.setCurrentIndex(0)
    assert w.editor_stack.currentWidget() is w.away_panel.editor
    # La captura va en la columna derecha, a la derecha del scorecard.
    editor, table = w.away_panel.editor, w.away_table
    right = table.mapTo(w, table.rect().topRight()).x()
    assert right < editor.mapTo(w, editor.rect().topLeft()).x()
    assert editor.mapTo(w, editor.rect().topLeft()).y() > w.header.mapTo(w, w.header.rect().bottomLeft()).y()
    assert editor.tall


def test_rows_are_compact_and_locked(app):
    from PySide6.QtWidgets import QHeaderView

    from boxscore.widgets.lineup_table import ROW_HEIGHT

    table = LineupTable(TeamGame(name="X"))
    header = table.verticalHeader()
    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Fixed
    assert table.rowHeight(0) == ROW_HEIGHT <= 42


def test_avg_column(app):
    from boxscore.widgets.lineup_table import HEADERS

    team = TeamGame(name="X")
    team.lineup[0][0].play(1).set_result("1B")
    team.lineup[0][0].play(2).set_result("K")
    team.lineup[0][0].play(3).set_result("BB")      # no cuenta como AB
    team.lineup[1][0].play(1).set_result("HR")
    table = LineupTable(team)
    col = HEADERS.index("AVG")
    assert table.item(0, col).text() == ".500"      # 1 H en 2 AB
    assert table.item(1, col).text() == "1.000"
    assert table.item(2, col).text() == ".000"      # sin turnos
    assert table.item(9, col).text() == ".667"      # Totales: 2 H en 3 AB


def test_pickoff_out(app):
    """PK: out por revire con su secuencia; cuenta como out en base y en la columna PK."""
    from boxscore.storage import play_from_dict, play_to_dict
    from boxscore.widgets.lineup_table import STATS

    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    batter = table.team.lineup[0][0]
    table.set_current(batter, 1)
    assert not editor.pickoff.isEnabled()          # sin jugada no hay revire
    press(editor, "1B")
    assert not editor.pickoff_edit.isVisible()
    press(editor, "PK")
    play = batter.plays[1]
    assert play.out_on_base and play.picked_off and play.outs == 1
    assert editor.out_on_base.isChecked() and editor.pickoff_edit.isVisible()
    editor.pickoff_edit.setText("1-3")
    editor.pickoff_edit.textEdited.emit("1-3")
    assert play.pickoff_label() == "PK 1-3"
    assert cell(table, 0, 1).text() == "1B\nPK 1-3"
    pk_col = FIRST_STAT_COL + [attr for _, attr in STATS].index("pk")
    assert table.item(0, pk_col).text() == "1"
    assert play_from_dict(play_to_dict(play)).pickoff_label() == "PK 1-3"
    press(editor, "✕  Out en base")                # ya no fue out: se quita el PK
    assert not play.picked_off and play.pickoff_notation == ""
    assert table.item(0, pk_col).text() == "0"


def test_both_teams_capture_freely(app):
    """Sin candado: el local captura aunque no haya terminado la alta."""
    w = MainWindow()
    w.show()
    w.show_scorecard()
    away, home = w.away_panel, w.home_panel
    w.tabs.setCurrentIndex(1)                     # pestaña del local
    home.table.set_current(home.table.team.lineup[0][0], 1)
    assert home.editor.body.isEnabled() and home.editor.balls_count.isEnabled()
    assert "🔒" not in home.editor.title.text()
    press(home.editor, "K")
    assert home.table.team.lineup[0][0].plays[1].result == "K"
    w.tabs.setCurrentIndex(0)
    away.table.set_current(away.table.team.lineup[0][0], 3)
    assert away.editor.body.isEnabled()
    away.table.apply_count("BB")
    assert away.table.team.lineup[0][0].plays[3].result == "BB"


def test_outs_bar_matches_scoreboard(app):
    """La barra de Outs muestra los mismos outs que el marcador superior."""
    w = MainWindow()
    w.show()
    w.show_scorecard()
    away, home = w.away_panel, w.home_panel

    def k(panel):
        next(b for b in panel.editor.result_group.buttons() if b.text() == "K").click()

    away.table.set_current(away.table.team.lineup[0][0], 1)
    k(away)                                         # 1 out: se ve al capturar
    assert away.editor.outs_display.value() == 1
    away.table.go(+1)
    k(away)
    assert away.editor.outs_display.value() == 2
    home.table.set_current(home.table.team.lineup[0][0], 1)
    assert home.editor.outs_display.value() == 0    # outs de su propia entrada


def test_double_play_stat(app):
    """DP: el bateador que bateó para doble play suma en la columna DP y en Totales."""
    from boxscore.widgets.lineup_table import STATS

    team = TeamGame(name="X")
    team.lineup[0][0].play(1).set_result("1B")
    team.lineup[1][0].play(1).set_result("DP")
    team.lineup[1][0].play(1).notation = "6-4-3"
    team.lineup[1][0].play(1).dp_runner = 0
    table = LineupTable(team)
    dp_col = FIRST_STAT_COL + [attr for _, attr in STATS].index("dp")
    assert table.horizontalHeaderItem(dp_col).text() == "DP"
    assert table.item(0, dp_col).text() == "0"
    assert table.item(1, dp_col).text() == "1"
    assert table.item(len(team.batters()), dp_col).text() == "1"   # Totales
    assert cell(table, 1, 1).text() == "6-4-3 DP"
    assert table.states[0].outs == 2


def test_double_play_marks_runner(app):
    """DP con corredor en 1ra: el corredor queda out (DP①) sin sumar outs extra."""
    from boxscore.storage import play_from_dict, play_to_dict
    from boxscore.widgets.diamond import DIAMOND_ROLE

    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    table.set_current(lineup[0][0], 1)
    press(editor, "1B")
    table.go(+1)
    press(editor, "DP")                         # un solo corredor: se marca solo
    dp = lineup[1][0].plays[1]
    assert dp.dp_runner == 0 and editor.dp_row.isVisible()
    runner = lineup[0][0].plays[1]
    assert runner.dp_out and not runner.on_base
    assert table.states[0].outs == 2            # el DP cuenta 2, no 3
    assert table.states[0].dp_outs == {0: 1}
    assert cell(table, 0, 1).text() == "1B\nDP①"
    assert cell(table, 0, 1).data(DIAMOND_ROLE).out_on_base
    assert play_from_dict(play_to_dict(dp)).dp_runner == 0
    press(editor, "GO")                         # deja de ser DP: el corredor sigue en base
    assert dp.dp_runner is None and runner.on_base and not runner.dp_out


def test_double_play_choose_runner(app):
    """Con dos corredores se elige cuál fue el otro out."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    table.set_current(lineup[0][0], 1)
    press(editor, "2B")
    table.go(+1)
    press(editor, "BB")
    table.go(+1)
    press(editor, "DP")
    dp = lineup[2][0].plays[1]
    assert dp.dp_runner is None
    assert sorted(b.text() for b in editor.dp_group.buttons()) == ["1ra · Bateador 2", "2da · Bateador 1"]
    press(editor, "2da · Bateador 1")
    assert dp.dp_runner == 0 and lineup[0][0].plays[1].dp_out
    assert lineup[1][0].plays[1].on_base


def _runners_on_first_and_second(panel):
    """1B del 1ro (llega a 2da) y 1B del 2do: corredores en 1ra y 2da."""
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    table.set_current(lineup[0][0], 1)
    press(editor, "1B")
    press(editor, "2da")
    table.go(+1)
    press(editor, "1B")
    return table, editor, lineup


@pytest.mark.parametrize("out_first", [True, False])
def test_fc_out_marked_on_base_keeps_the_other_runner(app, out_first):
    """Corredores en 1ra y 2da, rola y out el que iba a 3ra ("Out en base", antes o
    después de capturar la bola ocupada): el de 1ra llega a 2da, no es out."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor, lineup = _runners_on_first_and_second(panel)
    first, second = lineup[0][0].plays[1], lineup[1][0].plays[1]

    def mark_out():
        table.set_current(lineup[0][0], 1)
        editor.out_on_base.click()

    if out_first:
        mark_out()
    table.set_current(lineup[2][0], 1)
    press(editor, "BO")
    if not out_first:
        mark_out()
        table.set_current(lineup[2][0], 1)        # vuelve a la bola ocupada
    fc = lineup[2][0].plays[1]
    assert fc.dp_runner is None and first.out_on_base
    table.set_current(lineup[1][0], 1)
    assert not second.dp_out and not editor.dp_out_button.isChecked()
    press(editor, "2da")
    assert second.on_base and second.reached == 2
    assert table.states[0].outs == 1 and not table.states[0].complete


def test_fc_runner_button_is_not_a_double_play_and_can_be_undone(app):
    """El forzado en una bola ocupada se ve como BO (no DP) y se puede quitar."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor, lineup = _runners_on_first_and_second(panel)
    table.go(+1)
    press(editor, "BO")
    fc, second = lineup[2][0].plays[1], lineup[1][0].plays[1]
    assert fc.dp_runner is None                   # dos corredores: se elige
    press(editor, "1ra · Bateador 2")
    table.set_current(lineup[1][0], 1)
    button = editor.dp_out_button
    assert second.dp_out and button.isChecked() and button.text() == "BO"
    assert not editor.dp_out_row.isVisible()
    button.click()
    assert fc.dp_runner is None and second.on_base
    assert button.text() == "DP" and not button.isChecked()


def test_fc_single_runner_after_a_pickoff_is_the_out(app):
    """El revire fue antes: el único corredor que queda es el out de la bola ocupada."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor, lineup = _runners_on_first_and_second(panel)
    table.set_current(lineup[0][0], 1)
    editor.pickoff.click()
    table.set_current(lineup[2][0], 1)
    press(editor, "BO")
    assert lineup[2][0].plays[1].dp_runner == 1 and table.states[0].outs == 2


def test_double_play_each_turn_gets_its_out(app):
    """DP 6-4 / 4-3: el corredor anota su out en su turno y el bateador el suyo."""
    from boxscore.storage import play_from_dict, play_to_dict

    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    table.set_current(lineup[0][0], 1)
    press(editor, "1B")
    assert not editor.dp_out_button.isEnabled()   # aún no hay DP después
    table.go(+1)
    press(editor, "DP")
    press(editor, "4-3")                          # parte del bateador
    dp = lineup[1][0].plays[1]
    assert dp.notation == "4-3" and dp.dp_runner == 0
    assert table.states[0].outs == 2              # 1 del corredor + 1 del bateador
    assert cell(table, 1, 1).text() == "4-3 DP"

    table.set_current(lineup[0][0], 1)            # vuelve al turno del corredor
    assert editor.dp_out_button.isChecked() and editor.dp_out_row.isVisible()
    press(editor, "6-4")
    runner = lineup[0][0].plays[1]
    assert runner.dp_notation == "6-4"
    assert cell(table, 0, 1).text() == "1B\n6-4 DP①"
    assert play_from_dict(play_to_dict(runner)).dp_notation == "6-4"

    editor.dp_out_button.click()                  # ya no fue out en el DP
    assert dp.dp_runner is None and runner.on_base
    editor.dp_out_button.click()                  # se vuelve a enlazar desde el corredor
    assert dp.dp_runner == 0 and runner.dp_out
    assert table.states[0].outs == 2


def test_undo_restores_cleared_play(app):
    """Deshacer recupera la jugada limpiada (y cualquier cambio previo)."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    assert not editor.undo_button.isEnabled()
    table.set_current(lineup[0][0], 1)
    press(editor, "1B")
    table.go(+1)
    press(editor, "DP")
    press(editor, "4-3")
    assert editor.clear_button.isEnabled()
    editor._clear()                               # limpia el DP de Kirk
    assert not lineup[1][0].plays[1].is_set
    editor.undo_button.click()                    # vuelve el DP con su anotación
    dp = lineup[1][0].plays[1]
    assert dp.result == "DP" and dp.notation == "4-3" and dp.dp_runner == 0
    assert table.current()[1:] == (1, 1)
    assert table.states[0].outs == 2
    editor.undo_button.click()                    # deshace "4-3"
    assert lineup[1][0].plays[1].notation == ""
    editor.undo_button.click()                    # deshace el DP (y su corredor)
    assert not lineup[1][0].plays[1].is_set and lineup[0][0].plays[1].on_base


def test_clear_any_play(app):
    """Se puede limpiar cualquier jugada capturada, no solo la última."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    table.set_current(lineup[0][0], 1)
    press(editor, "1B")
    table.go(+1)
    press(editor, "K")
    table.set_current(lineup[0][0], 1)            # jugada anterior: también
    assert editor.clear_button.isEnabled()
    editor.clear_button.click()
    assert not lineup[0][0].plays[1].is_set and lineup[1][0].plays[1].result == "K"
    assert not editor.clear_button.isEnabled()    # casilla sin jugada


def test_clear_without_confirm_and_redo(app):
    """Limpiar no pregunta; Rehacer vuelve a aplicar lo deshecho."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    lineup = table.team.lineup
    table.set_current(lineup[0][0], 1)
    press(editor, "1B")
    table.go(+1)
    press(editor, "K")
    assert not editor.redo_button.isEnabled()
    editor.clear_button.click()                   # sin diálogo
    assert not lineup[1][0].plays[1].is_set
    editor.undo_button.click()
    assert lineup[1][0].plays[1].result == "K"
    assert editor.redo_button.isEnabled()
    editor.redo_button.click()                    # vuelve a limpiarla
    assert not lineup[1][0].plays[1].is_set
    assert not editor.redo_button.isEnabled()
    editor.undo_button.click()
    press(editor, "GO")                           # cambio nuevo: ya no hay qué rehacer
    assert not editor.redo_button.isEnabled()


def test_line_out_only_infielders(app):
    """LO: solo se ofrecen 1, 3, 4, 5 y 6 en la anotación."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    table.set_current(table.team.lineup[0][0], 1)
    press(editor, "LO")
    shown = [b.text() for b in editor.notation_buttons if b.isVisible()]
    assert shown == ["1", "3", "4", "5", "6"]
    press(editor, "6")
    assert table.team.lineup[0][0].plays[1].label() == "L6"
    press(editor, "FO")                           # elevado: vuelven todas
    assert all(b.isVisible() for b in editor.notation_buttons)


def test_lineup_buttons_are_icon_only(app):
    panel = LineupPanel(TeamGame(name="X"))
    for btn in (panel.up_button, panel.down_button, panel.add_button, panel.remove_button):
        assert btn.text() == "" and not btn.icon().isNull() and btn.toolTip()


def test_game_stats_window_shows_photo_and_stats(app, tmp_path):
    """Las columnas AB … AVG van ocultas; cada registro del lineup tiene su botón
    "Game Stats", que abre una ventana con la foto y las estadísticas del jugador."""
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtWidgets import QPushButton

    from boxscore.widgets.lineup_table import COL_NAME, FIRST_STAT_COL, STATS

    panel = LineupPanel(TeamGame(name="UAS"))
    panel.show()
    table = panel.table
    assert all(table.isColumnHidden(c) for c in range(FIRST_STAT_COL, FIRST_STAT_COL + len(STATS)))
    assert not hasattr(panel, "stats_button") and not hasattr(panel, "stats_table")

    def stats_button(row):
        return table.cellWidget(row, COL_NAME).findChild(QPushButton, "rowStatsButton")

    btn = stats_button(0)                               # solo icono, en cada registro
    assert btn.text() == "" and not btn.icon().isNull() and "Game Stats" in btn.toolTip()
    jacob = table.team.lineup[0][0]
    jacob.name, jacob.position = "JACOB", "SS"
    table.set_current(jacob, 1)                          # turno 1, entrada 1
    press(panel.editor, "1B")

    stats_button(0).click()
    win = panel.stats_window
    assert win.isVisible() and win.name_label.text() == "JACOB"
    assert win.info_label.text() == "SS  ·  Turno 1  ·  UAS"
    cells = {h: win.table.item(0, c).text() for c, (h, _) in enumerate(STATS)}
    assert cells["AB"] == "1" and cells["H"] == "1" and cells["AVG"] == "1.000"
    assert win.photo.text() == "Sin foto" and not win.remove_photo_button.isEnabled()

    photo = tmp_path / "jacob.png"
    img = QPixmap(300, 400)
    img.fill(QColor("#336699"))
    img.save(str(photo))
    saved = []
    table.data_changed.connect(lambda: saved.append(1))
    win.set_photo(str(photo))
    assert jacob.photo == str(photo) and saved and not win.photo.pixmap().isNull()
    assert win.photo.pixmap().size().width() == 180       # recortada al recuadro
    win.remove_photo_button.click()
    assert jacob.photo == "" and win.photo.text() == "Sin foto"
    # Otro registro: la misma ventana muestra a ese jugador (no al del turno).
    table.team.lineup[1][0].name = "PEDRO"
    stats_button(1).click()
    assert panel.stats_window is win and win.name_label.text() == "PEDRO"
    assert "Turno 2" in win.info_label.text()
    cells = {h: win.table.item(0, c).text() for c, (h, _) in enumerate(STATS)}
    assert cells["AB"] == "0"


def test_double_play_3_2_3_out_at_home(app):
    """DP 3-2-3: el corredor de 3ra es out en home (3-2) y el bateador en 1ra (2-3)."""
    from boxscore.widgets.play_editor import DP_RUNNER_GROUPS

    codes = {c for line in DP_RUNNER_GROUPS for cap, group in line for c in group if cap == "en home"}
    assert {"3-2", "1-2", "5-2"} <= codes
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    runner, batter = table.team.lineup[0][0], table.team.lineup[1][0]
    table.set_current(runner, 1)
    press(editor, "3B")                       # el corredor llega a 3ra
    table.go(+1)
    press(editor, "DP")
    press(editor, "2-3")                      # parte del bateador: 2-3
    assert batter.plays[1].notation == "2-3"
    table.set_current(runner, 1)
    assert editor.dp_out_button.isChecked()   # único corredor: ya es el otro out
    press(editor, "3-2")                      # su parte: 3-2, out en home
    assert runner.plays[1].dp_out and runner.plays[1].dp_notation == "3-2"


def test_out_on_base_tag_up(app):
    """Out en base en pisa y corre: jardinero (7-9) tira al cuadro (1-4), p. ej. 7-2."""
    from boxscore.storage import play_from_dict, play_to_dict
    from boxscore.widgets.play_editor import TAG_OUT_CODES

    assert len(TAG_OUT_CODES) == 12 and "7-2" in TAG_OUT_CODES and "9-4" in TAG_OUT_CODES
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    batter = table.team.lineup[0][0]
    table.set_current(batter, 1)
    press(editor, "3B")
    assert not editor.tag_out_row.isVisible()
    press(editor, "✕  Out en base")
    assert editor.tag_out_row.isVisible()
    press(editor, "7-2")
    play = batter.plays[1]
    assert play.out_on_base and play.tag_out_notation == "7-2" and play.outs == 1
    assert cell(table, 0, 1).text() == "3B\nPC 7-2"
    assert play_from_dict(play_to_dict(play)).tag_out_notation == "7-2"
    press(editor, "PK")                        # fue por revire: se quita el pisa y corre
    assert play.tag_out_notation == "" and not editor.tag_out_row.isVisible()


def test_sections_follow_the_selected_play(app):
    """Anotación, Corrido e Impulsadas solo se ven si la jugada los puede tener."""
    panel = LineupPanel(TeamGame(name="X"))
    panel.show()
    table, editor = panel.table, panel.editor
    table.set_current(table.team.lineup[0][0], 1)

    def shown():
        return (editor.notation_section.isVisible(), editor.running_row.isVisible(),
                editor.rbi_row.isVisible())

    assert shown() == (False, False, False)                        # sin jugada
    expected = {
        # jugada: (anotación, corrido, impulsadas)
        "1B": (True, True, True), "HR": (True, False, True),
        "BB": (False, True, True), "HBP": (False, True, True),
        "K+": (False, True, False), "K": (False, False, False),
        "GO": (True, False, True), "FO": (True, False, False), "LO": (True, False, False),
        "DP": (True, False, False), "FC": (True, True, True), "ROE": (True, True, True),
        "SF": (True, False, True), "SH": (True, False, True),
    }
    for result, flags in expected.items():
        press(editor, result)
        assert shown() == flags, result
    assert editor.notation_caption.isVisible() == flags[0]
    assert editor.rbi_caption.isVisible() == flags[2]

    # Al cambiar a una jugada que no los admite, se borran CP y anotación.
    press(editor, "HR")
    press(editor, "8")
    play = table.team.lineup[0][0].plays[1]
    assert play.rbi == 1 and play.notation == "8"
    press(editor, "K")
    assert play.rbi == 0 and play.notation == "" and play.label() == "K"

    # En la disposición en columna también.
    editor.set_tall(True)
    press(editor, "K")
    assert shown() == (False, False, False)
    press(editor, "2B")
    assert shown() == (True, True, True)
