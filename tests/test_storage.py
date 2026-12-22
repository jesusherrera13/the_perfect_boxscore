import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from boxscore.main_window import HOME_TAB, MainWindow
from boxscore.storage import GameStorage
from boxscore.style import load_fonts, load_stylesheet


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


def test_game_is_restored_after_reopening(app, tmp_path):
    storage = GameStorage(tmp_path / "partido.json")
    w = MainWindow(storage)
    w.show()
    w.show_scorecard()
    table, editor = w.away_table, w.away_panel.editor
    w.header.set_team_name("away", "Tigres")
    w.home.errors = 2
    w.header.set_team_color("home", "#00aa55")
    w.away.lineup[0][0].name = "Jacob"
    table.set_current(w.away.lineup[0][0], 1)
    press(editor, "1B"); press(editor, "SB 2"); press(editor, "SB 3")
    editor.next_button.click()
    press(editor, "HR")
    editor.next_button.click()            # turno 3 pendiente de capturar
    w.tabs.setCurrentIndex(HOME_TAB)
    w.close()                                # guarda al cerrar
    assert storage.path.exists()

    r = MainWindow(GameStorage(storage.path))
    r.show()
    jacob = r.away.lineup[0][0]
    assert r.away.name == "Tigres" and r.home.errors == 2
    assert jacob.name == "Jacob"                    # jugadores: capitalizados
    assert jacob.plays[1].result == "1B" and jacob.plays[1].stolen_bases == {2, 3}
    assert r.away.lineup[1][0].plays[1].result == "HR"
    assert r.away_table.line().runs == 1 and r.away_table.line().runs_by_inning[0] == 1
    assert r.header.rows["away"]["name"].text() == "Tigres" and r.home.color == "#00aa55"
    cur = r.away_table.current()
    assert cur is not None and cur[1:] == (2, 1)   # vuelve al turno 3, entrada 1
    assert r.tabs.currentIndex() == HOME_TAB


def test_corrupt_file_starts_new_game(app, tmp_path):
    path = tmp_path / "partido.json"
    path.write_text("{no es json", encoding="utf-8")
    w = MainWindow(GameStorage(path))
    assert w.away.name == "VISITANTE"
    assert not path.exists() and (tmp_path / "partido.danado.json").exists()


def test_autosave_after_change(app, tmp_path):
    storage = GameStorage(tmp_path / "partido.json")
    w = MainWindow(storage)
    w.show()
    w.show_scorecard()
    w.away.lineup[0][0].name = "A"
    w.away_table.set_current(w.away.lineup[0][0], 1)
    press(w.away_panel.editor, "K")
    w._save_timer.timeout.emit()   # simula que vence el temporizador
    data = json.loads(storage.path.read_text(encoding="utf-8"))
    assert data["away"]["lineup"][0][0]["plays"]["1"]["result"] == "K"


def test_new_game_clears_saved_game(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    storage = GameStorage(tmp_path / "partido.json")
    w = MainWindow(storage)
    w.show()
    w.show_scorecard()
    w.away.lineup[0][0].name = "A"
    w.away_table.set_current(w.away.lineup[0][0], 1)
    press(w.away_panel.editor, "HR")
    w.save()
    assert storage.path.exists()

    # "No" conserva el partido
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    w.header.new_game_button.click()
    assert w.away_table.line().runs == 1 and storage.path.exists()

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w.header.new_game_button.click()
    app.processEvents()
    assert not storage.path.exists()
    first = w.away.lineup[0][0]
    assert first.name == "" and not any(p.is_set for p in first.plays.values())
    assert w.away_table.line().runs == 0
    assert w.away_table.current()[1:] == (0, 1)   # listo en turno 1, entrada 1

    # El juego nuevo sigue guardándose
    w.away_table.set_current(w.away.lineup[0][0], 1)
    press(w.away_panel.editor, "K")
    w.close()
    r = MainWindow(GameStorage(storage.path))
    assert r.away.lineup[0][0].plays[1].result == "K"


def test_default_path_is_user_data_dir(tmp_path, monkeypatch):
    from boxscore import storage

    monkeypatch.setattr(storage, "app_dir", lambda: tmp_path / "app")
    assert storage.default_path() == storage.user_data_dir() / "partido.json"


def test_user_data_dir_per_os(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    from boxscore import storage

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    cases = {
        "win32": tmp_path / "Roaming",
        "darwin": tmp_path / "Library" / "Application Support",
        "linux": tmp_path / ".local" / "share",
    }
    for platform, root in cases.items():
        monkeypatch.setattr(sys, "platform", platform)
        assert storage.user_data_dir() == root / "PerfectBoxscore"


def test_app_dir_when_packaged(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    from boxscore import storage

    assert storage.app_dir() == Path(storage.__file__).resolve().parent.parent
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    exe = tmp_path / "dist" / "PerfectBoxscore.exe"
    monkeypatch.setattr(sys, "executable", str(exe))
    assert storage.app_dir() == exe.parent.resolve()
    # macOS: junto al .app, no dentro del bundle
    mac_exe = tmp_path / "Apps" / "Perfect.app" / "Contents" / "MacOS" / "Perfect"
    monkeypatch.setattr(sys, "executable", str(mac_exe))
    assert storage.app_dir() == (tmp_path / "Apps").resolve()


def test_portable_mode_saves_next_to_the_app(tmp_path, monkeypatch):
    from boxscore import storage

    app = tmp_path / "app"
    app.mkdir()
    (app / "portable").touch()
    monkeypatch.setattr(storage, "app_dir", lambda: app)
    assert storage.default_path() == app / "partido.json"

    # Portable pero sin permiso de escritura: carpeta del usuario
    monkeypatch.setattr(storage, "_writable", lambda folder: False)
    assert storage.default_path() == storage.user_data_dir() / "partido.json"


def test_file_next_to_app_is_moved_to_user_dir(tmp_path, monkeypatch):
    from boxscore import storage

    app, user = tmp_path / "app", tmp_path / "user"
    app.mkdir()
    (app / "partido.json").write_text('{"away": {"name": "Tigres"}}', encoding="utf-8")
    monkeypatch.setattr(storage, "app_dir", lambda: app)
    monkeypatch.setattr(storage, "user_data_dir", lambda: user)
    s = storage.GameStorage()
    assert s.path == user / "partido.json" and not (app / "partido.json").exists()
    assert s.load().away.name == "Tigres"


def test_portable_mode_does_not_move_its_file(tmp_path, monkeypatch):
    from boxscore import storage

    app, user = tmp_path / "app", tmp_path / "user"
    app.mkdir()
    (app / "portable").touch()
    (app / "partido.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(storage, "app_dir", lambda: app)
    monkeypatch.setattr(storage, "user_data_dir", lambda: user)
    assert storage.GameStorage().path == app / "partido.json"
    assert (app / "partido.json").exists() and not user.exists()


def test_reopen_focuses_next_batter_to_capture(app, tmp_path):
    storage = GameStorage(tmp_path / "partido.json")
    w = MainWindow(storage)
    w.show()
    w.show_scorecard()
    table, editor = w.away_table, w.away_panel.editor
    assert table.current()[1:] == (0, 1)            # juego nuevo: turno 1, entrada 1
    press(editor, "K"); editor.next_button.click()
    press(editor, "K"); editor.next_button.click()
    press(editor, "K")                               # 3er out en el turno 3, sin avanzar
    w.tabs.setCurrentIndex(HOME_TAB)
    press(w.home_panel.editor, "GO")                 # local: captura turno 1 sin avanzar
    w.close()

    r = MainWindow(GameStorage(storage.path))
    assert r.away_table.current()[1:] == (3, 2)      # turno 4 abre la 2ª entrada
    assert r.home_table.current()[1:] == (1, 1)      # turno 2, entrada 1


def test_old_data_dir_is_renamed(tmp_path, monkeypatch):
    """La carpeta «PerfectBoxScore» pasa a «PerfectBoxscore» con el partido."""
    import os

    from boxscore import storage

    root = tmp_path / "Roaming"
    old = root / "PerfectBoxScore"
    old.mkdir(parents=True)
    (old / "partido.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(storage, "user_data_dir", lambda: root / "PerfectBoxscore")
    storage.migrate_old_data_dir()
    assert os.listdir(root) == ["PerfectBoxscore"]
    assert (root / "PerfectBoxscore" / "partido.json").read_text(encoding="utf-8") == "{}"
    storage.migrate_old_data_dir()                # ya migrada: no hace nada
    assert os.listdir(root) == ["PerfectBoxscore"]


def test_scoreboard_window_is_independent(app, tmp_path):
    """El marcador OBS es una ventana independiente: no queda siempre encima de
    la principal (ya no hay opción "Siempre encima") y se cierra con ella."""
    from PySide6.QtCore import Qt

    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    w.show_scorecard()
    w.show_scoreboard("score")
    board = w.scoreboard
    on_top = Qt.WindowType.WindowStaysOnTopHint
    assert board.parentWidget() is None and board.isWindow()
    assert not board.windowFlags() & on_top
    assert not hasattr(w.header, "on_top_check")
    w.new_game()                                  # sigue abierto tras "Nuevo juego"
    assert board.isVisible() and not board.windowFlags() & on_top
    w.close()
    assert not board.isVisible()                  # se cierra con la principal


def test_header_shows_totals_and_situation(app, tmp_path):
    """El recuadro de datos muestra R/H/E junto a cada equipo y, en la fila de
    "Nuevo juego", la entrada, las bases y la cuenta con círculos."""
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    h = w.header
    assert [lbl.text() for lbl in h.rows["away"]["totals"]] == ["0", "0", "0"]
    h.show_game({"away": (10, 11, 0), "home": (8, 14, 1)}, "▲ 6ª", frozenset({1, 3}), 2, 1, 1)
    assert [lbl.text() for lbl in h.rows["home"]["totals"]] == ["8", "14", "1"]
    assert h.inning_label.text() == "▲ 6ª" and h.bases.bases == frozenset({1, 3})
    assert (h.balls.value, h.strikes.value, h.outs.value) == (2, 1, 1)
    w.close()


def test_main_window_two_columns(app, tmp_path):
    """La principal va en dos columnas: datos del juego y captura de la jugada
    a la izquierda; pestañas con el scorecard de cada equipo a la derecha."""
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    for widget in (w.header, w.away_panel.editor, w.away_table, w.home_panel.editor, w.home_table):
        assert widget.window() is w
    assert w.scorecard.isVisible() and not hasattr(w.header, "scorecard_button")
    w.tabs.setCurrentIndex(HOME_TAB)
    assert w.scorecard.stack.currentWidget() is w.home_panel
    old = w.away_table
    w.new_game()                                  # paneles nuevos en la misma ventana
    assert w.away_table is not old and w.away_table.window() is w
    assert w.scorecard.stack.count() == 2 and w.editor_stack.count() == 2
    assert w.editor_stack.currentWidget() is w.away_panel.editor
    w.close()


def test_slim_shows_only_the_inning_in_play(app, tmp_path):
    """Slim (barra del Scorecard): solo la entrada en juego, con ◀ ▶ entre las jugadas."""
    from boxscore.widgets.lineup_table import FIRST_INNING_COL
    from boxscore.models import INNINGS

    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    w.show_scorecard()
    panel, table = w.away_panel, w.away_table
    for _ in range(3):                            # cierra la 1ra alta
        table.apply_count("K")
    for _ in range(3):                            # y la 1ra baja: va la 2da
        w.home_table.apply_count("K")

    def shown():
        return [i + 1 for i in range(INNINGS) if not table.isColumnHidden(FIRST_INNING_COL + i)]

    assert not panel.prev_inning_button.isVisible()
    width = table.width()
    panel.slim_button.click()
    assert table.current_inning() == 2 and shown() == [2]
    assert table.width() < width                  # la tabla se angosta
    assert panel.prev_inning_button.isVisible() and not panel.next_inning_button.isEnabled()
    panel.prev_inning_button.click()
    assert shown() == [1] and not panel.prev_inning_button.isEnabled()
    panel.next_inning_button.click()
    assert shown() == [2]
    panel.slim_button.click()                     # vuelven todas
    assert shown() == list(range(1, INNINGS + 1)) and not panel.prev_inning_button.isVisible()
    assert w.header.findChildren(type(panel.slim_button), "") is not None
    assert all(b.text() != "Slim" for b in w.header.findChildren(type(panel.slim_button)))
    w.close()


def test_compact_view_button_text_sync_and_fit(app, tmp_path):
    """El botón (solo icono) alterna la vista compacta / completa: su tooltip
    dice a qué vista cambia; aplica a los dos equipos y la ventana Scorecard
    ajusta su ancho."""
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    w.show_scorecard()
    away, home = w.away_panel, w.home_panel
    assert away.slim_button.text() == "" and "compacta" in away.slim_button.toolTip()
    full = w.scorecard.width()
    away.slim_button.click()
    assert "completa" in away.slim_button.toolTip() and "completa" in home.slim_button.toolTip()
    assert home.table.slim
    w.scorecard.fit_width()
    assert w.scorecard.width() <= full
    # Compacta: la barra de la jugada y la cuenta siguen en el panel.
    ed = away.editor
    assert ed.clear_button.window() is w and ed.balls_count.window() is w
    away.slim_button.click()
    assert "compacta" in away.slim_button.toolTip() and not home.table.slim
    # Completa: la cuenta va en su propia fila, entre la barra y el scorecard.
    top = lambda widget: widget.mapTo(away, widget.rect().topLeft()).y()
    assert top(away.up_button) < top(ed.balls_count) < away.table.geometry().top()
    w.close()


def test_play_buttons_over_the_editor_in_the_move_buttons_row(app, tmp_path):
    """Anterior · Siguiente · Limpiar · Deshacer · Rehacer van en la fila de
    Subir · Bajar · Sustituto · Quitar · ± Extra, encima de la captura (en las dos vistas)."""
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    load_fonts()  # con la letra y el estilo reales: el ancho de ± Extra depende de ellos
    w.setStyleSheet(load_stylesheet())
    w.resize(1700, 900)
    w.show()
    panel, ed = w.away_panel, w.away_panel.editor
    w.away_table.set_current(w.away.lineup[0][0], 1)

    def settle():
        for _ in range(5):
            app.processEvents()

    def pos(widget):
        return widget.mapTo(w, widget.rect().topLeft())

    row = panel.play_buttons.layout()
    assert [row.itemAt(i).widget() for i in range(row.count())] == [
        ed.prev_button, ed.next_button, ed.clear_button, ed.undo_button, ed.redo_button]
    for compact in (False, True):
        if compact:
            panel.slim_button.click()
        settle()
        # Misma fila (con el estilo real, Subir queda 1 px abajo de Quitar).
        assert abs(pos(ed.prev_button).y() - pos(panel.up_button).y()) <= 1
        assert pos(ed.prev_button).x() == pos(ed).x()                   # encima de la captura
        assert pos(panel.remove_button).x() < pos(ed.prev_button).x()
    w.close()


def test_compact_view_button_follows_new_game_button(app, tmp_path):
    """Un solo botón de vista, en la barra de los datos del juego, enseguida de
    "Nuevo juego"; ya no está en la barra de cada equipo."""
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()

    def widgets():
        bar = w.header._buttons
        return [bar.itemAt(i).widget() for i in range(bar.count()) if bar.itemAt(i).widget()]

    toggle = w.away_panel.slim_button
    items = widgets()
    assert items.index(toggle) == items.index(w.header.new_game_button) + 2  # tras el separador
    assert toggle.isVisible() and not w.home_panel.slim_button.isVisible()
    assert w.away_panel._bar.indexOf(toggle) == -1
    toggle.click()
    assert w.compact and w.home_table.slim and toggle.isVisible()
    toggle.click()
    assert not w.compact and not w.home_table.slim
    w.new_game()  # el partido nuevo vuelve a ponerlo en su lugar
    assert w.away_panel.slim_button in widgets() and not w.away_panel.slim_button.isHidden()
    assert w.home_panel.slim_button.isHidden()
    w.close()


def test_main_window_only_teams(app, tmp_path):
    """La principal solo tiene los equipos: el nombre se aplica al salir del
    campo y el color se ve en la ventana del marcador."""
    from boxscore.widgets.line_score import team_color

    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    h = w.header
    assert not hasattr(h, "inning_headers") and not hasattr(h, "count_label")
    names = []
    h.team_name_changed.connect(lambda a, b: names.append((a, b)))
    line = h.rows["away"]["name"]
    line.setText("tig")
    line.setText("tigres")
    assert line.text() == "tigres"                # mientras se escribe no cambia
    assert w.away.name == "VISITANTE" and names == []  # aún escribiendo: no se aplica
    line.editingFinished.emit()                   # al salir del campo (on blur)
    assert line.text() == "Tigres"                # se capitaliza
    assert w.away.name == "Tigres" and names == [("Tigres", w.home.name)]
    line.editingFinished.emit()                   # sin cambios: no se repite
    assert len(names) == 1
    assert w.scorecard.tabs.tabText(0) == "Tigres"

    h.obs_buttons["score"].click()
    sb = w.scoreboard
    assert team_color(w.home, "home") in sb.rows["home"]["name"].styleSheet()
    h.set_team_color("home", "#12ab34")
    assert w.home.color == "#12ab34" and "#12ab34" in sb.rows["home"]["name"].styleSheet()
    assert "#12ab34" in h.rows["home"]["color"].styleSheet()
    w.close()


def test_startup_opens_default_scoreboard(app, tmp_path):
    """Al iniciar se abre el marcador OBS "Default" (no siempre encima); los radios
    van en el orden Default, Linescore, Score, Slim y ya no hay columna E."""
    from PySide6.QtCore import Qt

    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    h = w.header
    # Botones solo con icono, en el orden Default, Linescore, Slim (nombre en el tooltip).
    assert all(b.text() == "" and b.isCheckable() for b in h.obs_buttons.values())
    assert [b.toolTip().split(":")[0] for b in h.obs_buttons.values()] == [
        "Default", "Linescore", "Slim"]
    assert "errors" not in h.rows["away"]
    w.open_default_scoreboard()
    sb = w.scoreboard
    assert sb.isVisible() and sb.mode == "score" and h.obs_buttons["score"].isChecked()
    assert not sb.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert "score_left" not in h.obs_buttons
    h.obs_buttons["slim"].click()
    assert sb.mode == "slim"
    w.new_game()                                  # el radio elegido sigue marcado
    assert w.header.obs_buttons["slim"].isChecked()
    w.close()


def test_names_are_capitalized_on_blur(app, tmp_path):
    """Equipos y jugadores se capitalizan al salir del campo, respetando
    acentos y la ñ; mientras se escribe el texto no cambia."""
    storage = GameStorage(tmp_path / "partido.json")
    w = MainWindow(storage)
    w.show()
    line = w.header.rows["away"]["name"]
    line.setText("COBRAS pacífico")
    assert line.text() == "COBRAS pacífico"
    line.editingFinished.emit()
    assert line.text() == w.away.name == "Cobras Pacífico"
    from PySide6.QtWidgets import QLineEdit

    name = w.away_table.cellWidget(0, 0).findChild(QLineEdit)
    name.setText("JOSÉ PEÑA müller o'neil")
    assert name.text() == "JOSÉ PEÑA müller o'neil"   # mientras se escribe no cambia
    name.editingFinished.emit()
    assert name.text() == "José Peña Müller O'Neil"
    assert w.away.lineup[0][0].name == "José Peña Müller O'Neil"
    w.close()


def test_layout_rows_and_columns_in_both_views(app, tmp_path):
    """Datos del juego en una fila arriba; abajo, scorecard (izquierda) y
    captura (derecha). La vista compacta conserva la distribución, angosta
    la tabla y oculta B / S / O de los datos."""
    w = MainWindow(GameStorage(tmp_path / "partido.json"))
    w.show()
    h, p = w.header, w.away_panel
    assert w.editor_stack.indexOf(p.editor) == 0

    def check_layout():
        app.processEvents()
        def geo(widget):
            return widget.mapTo(w, widget.rect().topLeft())
        assert w.rows_layout.indexOf(h) == w.rows_layout.indexOf(w.selector) + 1
        assert geo(h).y() + h.height() <= geo(w.scorecard).y()        # datos arriba
        ed, table = p.editor, p.table
        assert abs(geo(ed).y() - geo(table).y()) <= 1                  # a la altura de la tabla
        if w.compact:  # justo a la derecha de la tabla, dentro de la pestaña
            assert not w.editor_stack.isVisible() and ed.window() is w and ed.isVisible()
            assert 0 <= geo(ed).x() - (geo(table).x() + table.width()) <= 12
            assert not w.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
            assert w.width() == w.minimumSizeHint().width()             # ajustada al contenido
        else:          # en su columna, a la derecha del scorecard
            assert geo(w.scorecard).x() < geo(w.editor_stack).x()
            assert w.editor_stack.isVisible() and w.editor_stack.currentWidget() is ed
            assert w.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
        obs, name = h.obs_buttons["score"], h.rows["home"]["name"]
        if w.compact:  # botones en una fila debajo del marcador
            assert geo(obs).y() > geo(name).y() + name.height()
            assert abs(geo(h.new_game_button).y() - geo(obs).y()) <= 2
        else:          # equipos, cuenta y botones en una sola fila
            assert geo(name).x() < geo(obs).x()
            assert h.height() < 140

    check_layout()
    p.slim_button.click()
    assert w.compact
    for _ in range(3):
        app.processEvents()
    check_layout()
    assert h.bases.isVisible()                         # la entrada y las bases se quedan
    # Entrada sobre el diamante y, a su derecha, el conteo apilado (B, S, O).
    assert h.count_stack.isVisible()
    bases_right = h.bases.mapTo(h, h.bases.rect().topRight()).x()
    assert bases_right < h.count_stack.mapTo(h, h.count_stack.rect().topLeft()).x()
    assert h.inning_label.y() < h.bases.y()
    assert h.balls.y() < h.strikes.y() < h.outs.y()
    assert (h.balls.maximum, h.strikes.maximum, h.outs.maximum) == (3, 2, 2)
    assert not p.editor.outs_display.isVisible()
    # la barra de la jugada, la cuenta y ◀ ▶ se quedan en el panel
    assert p.count_bar.window() is w and p.count_bar.isVisible()
    assert p.play_buttons.window() is w and p.inning_nav.window() is w
    from PySide6.QtWidgets import QPushButton          # sin botones de Game Stats
    assert not any(b.isVisible() for b in p.table.findChildren(QPushButton, "rowStatsButton"))
    from boxscore.widgets.lineup_table import COL_POS  # sin la columna Pos
    assert p.table.isColumnHidden(COL_POS)
    app.processEvents()
    nav, balls = p.inning_nav, p.editor.balls_count
    assert nav.isVisible()
    # Bolas y strikes al inicio del renglón; ◀ ▶ después.
    assert balls.mapTo(p.count_bar, balls.rect().topLeft()).x() <= 8
    strikes = p.editor.strikes_count                   # en el renglón de bolas y strikes
    assert strikes.mapTo(w, strikes.rect().topRight()).x() < nav.mapTo(w, nav.rect().topLeft()).x()
    assert nav.parentWidget() is p.count_bar
    assert abs(nav.mapTo(w, nav.rect().center()).y()
               - strikes.mapTo(w, strikes.rect().center()).y()) <= 2
    w.tabs.setCurrentIndex(1)
    p.slim_button.click()                              # de vuelta a la completa
    assert not w.compact and not w.away_table.slim
    assert h.count_stack.isVisible()                   # el mismo conteo en la completa
    bases_right = h.bases.mapTo(h, h.bases.rect().topRight()).x()
    assert bases_right < h.count_stack.mapTo(h, h.count_stack.rect().topLeft()).x()
    assert w.editor_stack.indexOf(w.away_panel.editor) == 0
    assert w.editor_stack.indexOf(w.home_panel.editor) == 1
    assert w.editor_stack.currentIndex() == 1 and w.editor_stack.isVisible()
    assert p.count_bar.window() is w                   # de vuelta en el panel
    assert not p.inning_nav.isVisible()
    assert all(b.isVisible() for b in w.home_table.findChildren(QPushButton, "rowStatsButton"))
    assert not p.table.isColumnHidden(COL_POS)
    p.slim_button.click()
    w.new_game()                                       # el juego nuevo empieza en completa
    assert not w.compact and w.editor_stack.count() == 2 and w.editor_stack.isVisible()
    w.close()


def test_help_menu_about(app, tmp_path, monkeypatch):
    from boxscore import app_info

    window = MainWindow(None)
    assert window.windowTitle() == "The Perfect Boxscore"
    menus = [a.text() for a in window.menuBar().actions() if a.isVisible()]
    assert menus == ["Archivo", "Ayuda"]
    assert window.about_action.text() == "Acerca de"
    monkeypatch.setattr(app_info, "BUILD_DATE", "16/11/2026")
    text = window.about_text()
    for part in ("The Perfect Boxscore", "Versión 1.0", "https://www.eljuegoperfecto.com",
                 "Fecha de compilación del ejecutable: Mazatlán, Sinaloa 16/11/2026"):
        assert part in text


def test_no_stray_windows_flash_on_startup(app, tmp_path):
    """Al abrir la app (y al cambiar de vista o empezar un juego nuevo) solo se
    muestran ventanas de verdad: ningún botón o etiqueta sin padre se abre un
    instante como ventana propia (se veía como un parpadeo)."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget
    from boxscore.widgets.scoreboard_window import ScoreboardWindow

    shown = []

    class Spy(QObject):
        def eventFilter(self, obj, event):
            if (event.type() == QEvent.Type.Show and isinstance(obj, QWidget)
                    and obj.isWindow()):
                shown.append(type(obj).__name__)
            return False

    spy = Spy()
    app.installEventFilter(spy)
    try:
        w = MainWindow(GameStorage(tmp_path / "partido.json"))
        w.storage = None
        w.show()
        w.away_panel.slim_button.click()
        w.away_panel.slim_button.click()
        w.new_game()
        app.processEvents()
    finally:
        app.removeEventFilter(spy)
    assert set(shown) <= {"MainWindow", ScoreboardWindow.__name__}, shown
    w.close()
