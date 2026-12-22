from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QCloseEvent, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from boxscore import i18n
from boxscore.app_info import APP_NAME, APP_VERSION, DEFAULT_LOGIN_USER, SITE_URL, build_text
from boxscore.ejp_api import ApiError, EjpClient, GameDetail, Tournament
from boxscore.ejp_sync import game_innings, game_team, lineup_problems, scorecard_payload
from boxscore.models import INNINGS, TeamGame
from boxscore.pdf_export import default_file_name, export_glossary, export_pdf, glossary_file_name
from boxscore.photos import PHOTO_UPLOAD_SIZE, photo_bytes
from boxscore.scorecard import (
    current_matchup,
    extra_inning_problem,
    game_situation,
    last_played_cell,
    last_played_inning,
    pending_cell,
)
from boxscore.rosters import FILE_NAME as ROSTERS_FILE, RosterStore
from boxscore.session_store import FILE_NAME as SESSION_FILE, SavedSession, SessionStore
from boxscore.storage import GameStorage, SavedGame, current_cell
from boxscore.widgets.crud_window import CrudWindow
from boxscore.widgets.game_selector import GameSelector
from boxscore.widgets.line_score import DEFAULT_SCOREBOARD_MODE, LineScoreHeader
from boxscore.widgets.lineup_table import LineupPanel
from boxscore.widgets.login_dialog import LoginDialog
from boxscore.widgets.pdf_preview import PdfPreviewWindow
from boxscore.widgets.players_window import PlayersWindow
from boxscore.widgets.schedule_window import ScheduleWindow
from boxscore.widgets.scoreboard_window import ScoreboardWindow
from boxscore.widgets.pitching_table import PitchingPanel
from boxscore.widgets.roster_panel import RosterPanel
from boxscore.widgets.scorecard_window import BATTING_VIEW, ROSTER_VIEW, ScorecardWindow
from boxscore.widgets.teams_window import TeamsWindow

AWAY_TAB, HOME_TAB = 0, 1


SAVE_DELAY_MS = 300  # agrupa ráfagas de cambios en una sola escritura
SYNC_DELAY_MS = 1500  # y en un solo envío a eljuegoperfecto.com
PHOTO_RETRY_MS = 30_000  # reintento de las fotos que no se pudieron enviar


class MainWindow(QMainWindow):
    # Resultado de un envío a eljuegoperfecto.com (hilo de red -> ventana):
    # (id del partido, cuerpo enviado en JSON, GameDetail devuelto o None, error).
    _sync_done = Signal(int, str, object, str)
    _photo_done = Signal(object, str, str, str)  # (Batter, tipo, foto enviada "jugador|ruta…", error o "")
    _season_done = Signal(object, object, str)  # (torneo, {player_id: SeasonLine} o None, error o "")

    def __init__(self, storage: GameStorage | None = None, client: EjpClient | None = None,
                 rosters: RosterStore | None = None) -> None:
        """``storage`` = dónde se guarda el partido (None = sin persistencia).
        ``client`` = API de eljuegoperfecto.com; ``rosters`` = rosters guardados
        en la computadora (por omisión, junto al partido)."""
        super().__init__()
        self.client = client or EjpClient()
        if rosters is None:
            rosters = (RosterStore(storage.path.with_name(ROSTERS_FILE)) if storage is not None
                       else RosterStore(persist=False))
        self.rosters = rosters
        self._game_ref: tuple[int | None, int | None] = (None, None)  # (torneo, partido)
        self._finished: bool | None = None  # botón Terminar (ver SavedGame.finished)
        self._last_user = DEFAULT_LOGIN_USER
        # Sesión recordada (casilla «Recordar» del login), junto al partido.
        self.sessions = (SessionStore(storage.path.with_name(SESSION_FILE))
                         if storage is not None else None)
        self._remember = False
        self._last_ref: tuple[int | None, int | None] = (None, None)  # último (torneo, partido) usado
        self.setWindowTitle(APP_NAME)
        # Archivo va primero en la barra de menús.
        self.file_menu = self.menuBar().addMenu("Archivo")
        self.login_action = self.file_menu.addAction("Login…", self.show_login)
        self.login_action.setShortcut(QKeySequence("Ctrl+L"))
        self.logout_action = self.file_menu.addAction("Cerrar sesión", self.logout)
        self.logout_action.setEnabled(False)
        self.logout_action.setVisible(False)
        self.file_menu.addSeparator()
        self.quit_action = self.file_menu.addAction("Salir", self.close)
        self.quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        # Módulos: catálogos del usuario en eljuegoperfecto.com (sólo con sesión).
        self.modules_menu = i18n.bind(self.menuBar().addMenu(""), "Módulos", "setTitle")
        self.players_action = i18n.bind(self.modules_menu.addAction(""), "Jugadores")
        self.players_action.triggered.connect(lambda *_: self.show_players())
        self.teams_action = i18n.bind(self.modules_menu.addAction(""), "Equipos")
        self.teams_action.triggered.connect(lambda *_: self.show_teams())
        self.schedule_action = i18n.bind(self.modules_menu.addAction(""), "Calendario")
        self.schedule_action.triggered.connect(lambda *_: self.show_schedule())
        self.modules_menu.menuAction().setVisible(False)
        self._tournaments: list[Tournament] = []
        help_menu = self.menuBar().addMenu("Ayuda")
        self.about_action = help_menu.addAction("Acerca de", self.show_about)

        self.storage = storage
        self.scoreboard: ScoreboardWindow | None = None
        self._pdf_dir: str | None = None  # última carpeta usada al exportar
        self.pdf_preview: PdfPreviewWindow | None = None
        # PDFs de la vista previa (se borran al cerrar la app).
        self._preview_dir = tempfile.TemporaryDirectory(
            prefix="perfect_boxscore_", ignore_cleanup_errors=True)
        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save)
        # Sincronización con eljuegoperfecto.com: con sesión y un partido del
        # sitio, cada cambio de jugadores o jugadas se manda (agrupado) en un
        # hilo aparte; sólo si cambió algo desde el último envío.
        self._sync_timer = QTimer(self, singleShot=True, interval=SYNC_DELAY_MS)
        self._sync_timer.timeout.connect(self.sync)
        self._last_pushed: str | None = None  # cuerpo del último envío (o del partido cargado)
        self._sync_busy = False
        self._sync_again = False
        self._sync_runner = lambda job: threading.Thread(target=job, daemon=True).start()
        self._sync_done.connect(self._on_sync_done)
        self._photo_done.connect(self._on_photo_done)
        self._photo_busy: set[tuple[int, str]] = set()   # (id() del bateador, tipo) enviándose
        self._season_done.connect(self._on_season_done)
        self._season: dict = {}          # bateo de la temporada del torneo del partido
        self._season_tournament = None   # torneo de esos datos
        self._season_wanted = False      # alguien abrió la vista Temporada
        self._season_busy = False
        # Las fotos pendientes (p. ej. un envío que falló) se reintentan solas.
        self._photo_timer = QTimer(self, interval=PHOTO_RETRY_MS)
        self._photo_timer.timeout.connect(self.sync_pending_photos)
        self._photo_timer.start()
        self._photo_failed: set[str] = set()  # fotos que no se pudieron leer (no se reintentan)
        self.sync_label = QLabel(objectName="syncLabel")
        self.statusBar().addPermanentWidget(self.sync_label)
        # Fila 1: datos del juego (equipos, exportar, OBS).
        # Fila 2: pestañas de los equipos con su scorecard | captura de la jugada.
        self.scorecard = ScorecardWindow(embedded=True)
        self.tabs = self.scorecard.tabs  # pestañas de equipo
        # Captura de la jugada del equipo de la pestaña activa.
        self.editor_stack = QStackedWidget(objectName="editorStack")
        self.tabs.currentChanged.connect(self.editor_stack.setCurrentIndex)
        self.tabs.currentChanged.connect(lambda *_: QTimer.singleShot(0, self._align_editor))
        # Lanzadores y Roster: no hay jugada que capturar (se oculta la captura).
        self.scorecard.view_changed.connect(lambda *_: self._refresh_editor_visibility())
        # Roster: se consulta en el sitio al abrir la pestaña (o al cambiar de equipo).
        self.scorecard.view_changed.connect(lambda *_: self._refresh_roster_view())
        self.tabs.currentChanged.connect(lambda *_: self._refresh_roster_view())
        self.header: LineScoreHeader | None = None
        self.compact = False
        central = QWidget()
        self.rows_layout = QVBoxLayout(central)
        self.rows_layout.setSpacing(8)
        # Torneo / Partido de eljuegoperfecto.com, arriba del marcador (con sesión).
        self.selector = GameSelector()
        self.selector.tournament_selected.connect(self.select_tournament)
        self.selector.game_selected.connect(self.select_game)
        self.selector.finish_requested.connect(self.toggle_finished)
        self.selector.hide()
        self.rows_layout.addWidget(self.selector)
        columns = QHBoxLayout()
        self.columns = columns
        columns.setSpacing(12)
        columns.addWidget(self.scorecard)
        # Botones de la jugada (Anterior · Siguiente · Limpiar · Deshacer · Rehacer)
        # del equipo de la pestaña activa, encima de la captura.
        self.play_bar_stack = QStackedWidget(objectName="editorStack")
        self.tabs.currentChanged.connect(self.play_bar_stack.setCurrentIndex)
        self.right_column = QVBoxLayout()
        self.right_column.setSpacing(0)
        # Los botones van en la fila de Subir · Bajar y la captura empieza a la
        # altura de la tabla de jugadores (_align_editor).
        self._play_bar_offset = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum,
                                            QSizePolicy.Policy.Fixed)
        self._editor_offset = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.right_column.addItem(self._play_bar_offset)
        self.right_column.addWidget(self.play_bar_stack)
        self.right_column.addItem(self._editor_offset)
        self.right_column.addWidget(self.editor_stack)
        self.right_column.addStretch(1)
        columns.addLayout(self.right_column)
        columns.addStretch(1)  # la captura queda junto a la tabla
        self.rows_layout.addLayout(columns, 1)
        self.setCentralWidget(central)
        if storage is not None:
            self.tabs.currentChanged.connect(self._schedule_save)
        self._build((storage.load() if storage else None) or SavedGame())
        self.resize(self.sizeHint().width(), 900)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            self._align_editor()
        return super().eventFilter(obj, event)

    def _align_editor(self) -> None:
        """Baja la captura para que empiece a la altura de la tabla del equipo activo."""
        panel = self.home_panel if self.tabs.currentIndex() == HOME_TAB else self.away_panel
        table = panel.table
        if not table.isVisible():
            return
        bar = max(panel.remove_button.mapTo(self.scorecard, QPoint(0, 0)).y(), 0)
        top = max(table.mapTo(self.scorecard, QPoint(0, 0)).y(), 0)
        below_bar = max(top - bar - self.play_bar_stack.sizeHint().height(), 0)
        changed = False
        for spacer, height in ((self._play_bar_offset, bar), (self._editor_offset, below_bar)):
            if spacer.sizeHint().height() != height:
                spacer.changeSize(0, height, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                changed = True
        if changed:
            self.right_column.invalidate()

    def about_text(self) -> str:
        return (f"<h3>{APP_NAME}</h3>"
                f"<p>Versión {APP_VERSION}</p>"
                f'<p><a href="{SITE_URL}">{SITE_URL}</a></p>'
                f"<p>{build_text()}</p>")

    def show_about(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(f"Acerca de {APP_NAME}")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.setText(self.about_text())
        box.exec()

    def _build(self, saved: SavedGame) -> None:
        """Arma marcador y scorecards a partir del partido (nuevo o guardado).

        Arriba, los datos del juego; abajo, el scorecard de cada equipo en
        pestañas (izquierda) y la captura de la jugada (derecha)."""
        self.away = saved.away
        self.home = saved.home
        self._game_ref = (saved.tournament_id, saved.game_id)
        self._finished = saved.finished
        i18n.set_language(saved.language)  # antes de armar los widgets

        if self.header is not None:  # "Nuevo juego": se reemplaza el de antes
            self.rows_layout.removeWidget(self.header)
            self.header.deleteLater()
        self.header = LineScoreHeader(self.away, self.home)
        self.rows_layout.insertWidget(self.rows_layout.indexOf(self.selector) + 1, self.header)
        self.away_panel = LineupPanel(self.away, embed_editor=False)
        self.home_panel = LineupPanel(self.home, embed_editor=False)
        self.away_table = self.away_panel.table
        self.home_table = self.home_panel.table
        for table in (self.away_table, self.home_table):  # al moverse, se realinea la captura
            table.installEventFilter(self)
        # Lanzadores de cada equipo: lo que recibieron sale de los turnos del contrario.
        self.away_pitching = PitchingPanel(self.away, self.home)
        self.home_pitching = PitchingPanel(self.home, self.away)
        self.home_table.stats_changed.connect(self.away_pitching.refresh_stats)
        self.away_table.stats_changed.connect(self.home_pitching.refresh_stats)
        # Roster de cada equipo en el torneo del sitio (editar y quitar jugadores).
        self.away_roster = RosterPanel(self.away)
        self.home_roster = RosterPanel(self.home)
        for roster in (self.away_roster, self.home_roster):
            roster.backend = self._roster_backend
            roster.warn = self._roster_warn
            roster.roster_changed.connect(self._on_roster_changed)
        self._apply_rosters()
        self.scorecard.set_panels(self.away_panel, self.home_panel,
                                  self.away_pitching, self.home_pitching,
                                  self.away_roster, self.home_roster)
        while self.editor_stack.count():
            old = self.editor_stack.widget(0)
            self.editor_stack.removeWidget(old)
            old.deleteLater()
        while self.play_bar_stack.count():  # los botones del partido anterior
            old = self.play_bar_stack.widget(0)
            self.play_bar_stack.removeWidget(old)
            old.deleteLater()
        self.editor_stack.addWidget(self.away_panel.editor)
        self.editor_stack.addWidget(self.home_panel.editor)
        self.header.team_name_changed.connect(self._update_tab_titles)
        self.header.language_changed.connect(self.set_language)
        self.header.new_game_requested.connect(self._confirm_new_game)
        self.header.scoreboard_requested.connect(self.show_scoreboard)
        if self.scoreboard is not None:  # el botón del modo abierto sigue marcado
            self.header.obs_buttons[self.scoreboard.mode].setChecked(True)
        self.header.pdf_requested.connect(self.show_pdf_preview)
        self.header.glossary_requested.connect(self.show_glossary_preview)
        self.header.team_name_changed.connect(lambda *_: self._refresh_editors())
        self.header.team_name_changed.connect(lambda *_: self._apply_rosters())
        self._update_tab_titles(self.away.name, self.home.name)
        # Solo se captura en el scorecard del equipo al bat: al cerrar una media
        # entrada se desbloquea el otro equipo.
        self.away_table.game_outs = self.home_table.game_outs = self._game_outs
        # Si el local ya va ganando al cerrar el visitante la 9ª, el juego
        # termina: la baja de la 9ª se bloquea (y en el marcador va una X).
        away_table = self.away_table
        self.home_table.rival_states = lambda: away_table.states
        self.away_table.final_inning = self.home_table.final_inning = self._final_inning
        self.away_table.refresh()
        self.home_table.refresh()
        self.home_table.stats_changed.connect(self._on_home_stats_changed)
        self.away_table.stats_changed.connect(self.home_table.refresh)
        self.away_table.stats_changed.connect(self.home_panel._refresh_editor)
        self.home_table.stats_changed.connect(self.away_panel._refresh_editor)
        self.away_panel._refresh_editor()
        self.home_panel._refresh_editor()
        # R/H/E, entrada, bases y cuenta en el recuadro de datos del partido.
        for table in (self.away_table, self.home_table):
            table.stats_changed.connect(self._refresh_header)
            table.current_changed.connect(self._refresh_header)
        for panel in (self.away_panel, self.home_panel):
            panel.editor.balls_count.valueChanged.connect(self._refresh_header)
            panel.editor.strikes_count.valueChanged.connect(self._refresh_header)
            panel.add_inning_requested.connect(self.add_extra_inning)
            panel.remove_inning_requested.connect(self.remove_extra_inning)
        for source in (self.away_table, self.home_table, self.away_pitching, self.home_pitching):
            source.data_changed.connect(self._refresh_header)  # nombres del pitcher y bateadores
        self.header.errors_changed.connect(self._refresh_header)
        # Vista compacta / completa (los dos equipos van sincronizados).
        self.away_panel.slim_button.toggled.connect(self._set_compact)
        # Un solo botón para los dos, enseguida de "Nuevo juego" (el del local se
        # sincroniza con el del visitante).
        self.header.add_view_button(self.away_panel.take_slim_button())
        self.home_panel.take_slim_button().hide()

        self._restore(saved)
        self._set_compact(self.away_table.slim)  # tras "Nuevo juego" vuelve a la del panel
        self._refresh_header()
        self.editor_stack.setCurrentIndex(self.tabs.currentIndex())
        if self.scoreboard is not None:
            self.scoreboard.bind(self)  # tras "Nuevo juego" se conecta al partido nuevo
        if self.storage is not None:
            for table in (self.away_table, self.home_table):
                for signal in (table.stats_changed, table.current_changed, table.data_changed):
                    signal.connect(self._schedule_save)
            self.header.team_name_changed.connect(self._schedule_save)
            self.header.errors_changed.connect(self._schedule_save)
            for pitching in (self.away_pitching, self.home_pitching):
                pitching.data_changed.connect(self._schedule_save)
            self.header.team_color_changed.connect(self._schedule_save)
        for table in (self.away_table, self.home_table):
            table.stats_changed.connect(self._schedule_sync)
            table.data_changed.connect(self._schedule_sync)
            table.photo_changed.connect(self.sync_photo)
        for panel in (self.away_panel, self.home_panel):
            panel.season_requested = self.refresh_season
        self._show_season()
        self.header.team_name_changed.connect(self._schedule_sync)
        self.header.errors_changed.connect(self._schedule_sync)
        for pitching in (self.away_pitching, self.home_pitching):
            pitching.data_changed.connect(self._schedule_sync)

    # ------------------------------------------------- eljuegoperfecto.com
    def _update_title(self) -> None:
        session = self.client.session
        self.setWindowTitle(f"{APP_NAME} — {session.user_name}" if session else APP_NAME)

    def _api(self, call, *args, retry: bool = False):
        """Llama a la API con cursor de espera. Ante un error avisa y regresa
        None; si la sesión expiró, deja la app como sin sesión. Con ``retry``
        el aviso ofrece reintentar."""
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = call(*args)
        except ApiError as exc:
            QGuiApplication.restoreOverrideCursor()
            if retry and self.client.session is not None:
                buttons = QMessageBox.StandardButton
                if QMessageBox.warning(self, APP_NAME, str(exc), buttons.Retry | buttons.Cancel,
                                       buttons.Retry) == buttons.Retry:
                    return self._api(call, *args, retry=True)
                return None
            QMessageBox.warning(self, APP_NAME, str(exc))
            if self.client.session is None:
                self._set_logged_in(False)
            return None
        QGuiApplication.restoreOverrideCursor()
        return result

    def start_session(self) -> None:
        """Al abrir la app: entra con la sesión recordada y vuelve al último
        torneo y partido; si no hay (o ya expiró), muestra el login."""
        saved = self.sessions.load() if self.sessions is not None else None
        if saved is not None and saved.base_url == getattr(self.client, "base_url", ""):
            self.client.session = saved.session
            self._remember = True
            self._last_user = saved.usuario or self._last_user
            self._last_ref = (saved.tournament_id, saved.game_id)
            self._set_logged_in(True)
            self.load_tournaments()
        if self.client.session is None:
            self._login()  # el partido guardado se conserva: no hay nada que confirmar

    def _save_session(self) -> None:
        """Guarda la sesión con el último torneo y partido, si se pidió recordarla."""
        if self.sessions is None or not self._remember or self.client.session is None:
            return
        try:
            self.sessions.save(SavedSession(self.client.session, self._last_user,
                                            getattr(self.client, "base_url", ""), *self._last_ref))
        except OSError as exc:
            self.statusBar().showMessage(f"No se pudo recordar la sesión: {exc}", 8000)

    def _forget_session(self) -> None:
        if self.sessions is None:
            return
        try:
            self.sessions.clear()
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"No se pudo borrar la sesión guardada:\n{exc}")

    def show_login(self) -> None:
        if self.client.session is not None:
            return
        if self._has_captured_data() and QMessageBox.question(
                self, "Login",
                "Al iniciar sesión se perderán los cambios que tengas capturados.\n\n"
                "¿Continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._login()

    def _login(self) -> None:
        dialog = LoginDialog(self.client, self, usuario=self._last_user, remember=self._remember)
        if dialog.exec() != LoginDialog.DialogCode.Accepted:
            return
        self._last_user = dialog.user_edit.text().strip()
        self._remember = dialog.remember_check.isChecked()
        self._save_session()
        self._set_logged_in(True)
        self.load_tournaments()

    def logout(self) -> None:
        self.client.logout()
        self._remember = False
        self._last_ref = (None, None)
        self._set_logged_in(False)

    def _set_logged_in(self, logged: bool) -> None:
        self.login_action.setVisible(not logged)
        self.login_action.setEnabled(not logged)
        self.logout_action.setVisible(logged)
        self.logout_action.setEnabled(logged)
        self.selector.setVisible(logged)
        self.modules_menu.menuAction().setVisible(logged)
        if not logged:
            self._forget_session()  # se cerró o expiró: el token ya no sirve
            self._tournaments = []
            self.selector.set_tournaments([])
            self._sync_timer.stop()
            self._set_sync_status("")
        else:
            # Lo que ya está en la computadora no se sube sólo por iniciar
            # sesión: se manda con el siguiente cambio. Las fotos pendientes sí.
            self._last_pushed = self._sync_body()
            QTimer.singleShot(0, self.sync_pending_photos)
            if self._season_wanted:
                QTimer.singleShot(0, self.refresh_season)
        self._show_season()
        self._update_title()
        self._refresh_roster_view()

    # ---------------------------------------- Jugadores, Equipos y Calendario
    def show_players(self) -> None:
        self._open_catalog(PlayersWindow(self.client, self))

    def show_teams(self) -> None:
        self._open_catalog(TeamsWindow(self.client, self, self._tournaments,
                                       self._catalog_tournament()))

    def show_schedule(self) -> None:
        """Calendario del torneo elegido arriba (o del primero si no hay)."""
        if self._sync_timer.isActive():  # que el sitio tenga lo último antes de editar
            self._sync_timer.stop()
            self.flush_sync()
        window = ScheduleWindow(self.client, self, self._tournaments, self._catalog_tournament(),
                                self._game_ref[1])
        self._open_catalog(window)

    def _catalog_tournament(self) -> int | None:
        return self.selector.tournament_id() or self._game_ref[0]

    def _open_catalog(self, window: CrudWindow) -> None:
        """Abre la ventana; si se guardó algo, se vuelven a consultar los partidos
        y los rosters que usa el scorecard."""
        if window.reload():
            window.exec()
        window.deleteLater()
        if self.client.session is None:  # la sesión expiró
            self._set_logged_in(False)
        elif window.changed:
            self._reload_site_data(getattr(window, "open_game_changed", False))

    def _reload_site_data(self, reload_game: bool = False) -> None:
        game_id = self._game_ref[1]
        if reload_game and game_id is not None:  # cambiaron los equipos del partido abierto
            self._sync_timer.stop()
            detail = self._api(self.client.game, game_id)
            if detail is not None:
                self.load_game(detail)
        tournament_id = self.selector.tournament_id()
        if tournament_id is not None:
            self.select_tournament(tournament_id, keep_game=self.selector.game_id())
        for panel in (self.away_roster, self.home_roster):
            panel._loaded_key = None  # la pestaña Roster se vuelve a consultar
        self._refresh_roster_view()

    # ---------------------------------------------------------------- roster
    def _roster_backend(self):
        """Para la pestaña Roster: (cliente, torneo) o el texto de lo que falta."""
        if self.client.session is None:
            return i18n.tr("Inicia sesión (Archivo › Login…) para ver el roster.")
        if self._game_ref[0] is None:
            return i18n.tr("Elige un partido de eljuegoperfecto.com para ver el roster.")
        return self.client, self._game_ref[0]

    def _roster_warn(self, title: str, text: str) -> None:
        if text:
            QMessageBox.warning(self, title, text)
        if self.client.session is None and self.logout_action.isVisible():  # la sesión expiró
            self._set_logged_in(False)

    def _refresh_roster_view(self) -> None:
        """Si está abierta la pestaña Roster, consulta el roster del equipo activo."""
        if self.scorecard.view != ROSTER_VIEW or not hasattr(self, "away_roster"):
            return
        panel = self.home_roster if self.tabs.currentIndex() == HOME_TAB else self.away_roster
        QTimer.singleShot(0, panel.reload)

    def _on_roster_changed(self, team_id: int, entries: list) -> None:
        """Lo que se ve en la pestaña Roster queda también en los rosters guardados
        (los que ofrecen el scorecard y los lanzadores)."""
        name = next((t.name for t in (self.away, self.home) if t.team_id == team_id), "")
        if team_id in self.rosters.teams:
            name = self.rosters.teams[team_id]["name"] or name
        self.rosters.update(team_id, name, [e.to_roster_player() for e in entries])
        self._save_rosters()
        self._apply_rosters()

    def load_tournaments(self) -> None:
        tournaments = self._api(self.client.tournaments, retry=True)
        if tournaments is None:
            return
        self._tournaments = tournaments
        tournament_id, game_id = self._game_ref
        reopen = None  # último partido usado, si el abierto está en blanco
        if game_id is None and tournament_id is None:
            tournament_id, reopen = self._last_ref
            if self._has_captured_data():
                reopen = None
        known = tournament_id in {t.id for t in tournaments}
        self.selector.set_tournaments(tournaments, tournament_id if known else None)
        if known:  # el partido abierto viene de un torneo: se preselecciona
            self.select_tournament(tournament_id, keep_game=game_id or reopen)
            if reopen is not None and self.selector.game_id() == reopen:
                self.select_game(reopen)

    def select_tournament(self, tournament_id: int | None, keep_game: int | None = None) -> None:
        """Carga los partidos del torneo y guarda sus rosters en la computadora."""
        if tournament_id is None:
            self.selector.set_games([])
            self._last_ref = (None, None)
            self._save_session()
            return
        games = self._api(self.client.games, tournament_id)
        if games is None:
            return
        self.selector.set_games(games, keep_game)
        self._last_ref = (tournament_id, self.selector.game_id())
        self._save_session()
        rosters = self._api(self.client.rosters, tournament_id)
        if rosters:
            for team, players in rosters:
                self.rosters.update(team.id, team.name, players)
            self._save_rosters()
            self._apply_rosters()

    def select_game(self, game_id: int | None) -> None:
        """Trae el partido: equipos, rosters, lineup y jugadas."""
        if game_id is None:
            return
        detail = self._api(self.client.game, game_id)
        if detail is None:
            self.selector.select_game(self._game_ref[1])
            return
        for side in (detail.away, detail.home):
            if side.roster:
                self.rosters.update(side.team.id, side.team.name, side.roster)
        self._save_rosters()
        if self._game_ref[1] == detail.info.id:  # ya es el partido abierto
            self._apply_rosters()
            self._refresh_roster_view()
            self.statusBar().showMessage("Rosters actualizados.", 6000)
            return
        if self._has_captured_data() and QMessageBox.question(
                self, "Cargar partido",
                f"Se reemplazará el partido actual por:\n{detail.info.label()}\n\n"
                "Lo capturado se perderá. ¿Continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.selector.select_game(self._game_ref[1])
            return
        self.load_game(detail)

    def load_game(self, detail: GameDetail) -> None:
        """Arma el partido con los equipos y el lineup que trae el servidor."""
        self._save_timer.stop()
        innings = game_innings(detail)
        saved = SavedGame(away=game_team(detail.away, detail.info.away_errors, innings),
                          home=game_team(detail.home, detail.info.home_errors, innings),
                          finished=detail.info.finished or None,
                          tournament_id=detail.info.tournament_id or self.selector.tournament_id(),
                          game_id=detail.info.id)
        self._build(saved)
        self.selector.select_game(detail.info.id)
        self._last_ref = self._game_ref
        self._save_session()
        self.save()
        self._sync_timer.stop()
        self._last_pushed = self._sync_body()  # lo que se cargó ya está en el sitio
        self._set_sync_status("Sincronizado con eljuegoperfecto.com")
        self._refresh_roster_view()
        loaded = len(detail.away.batting) + len(detail.home.batting)
        self.statusBar().showMessage(
            f"Partido cargado: {detail.info.label()}"
            + (f" · {loaded} jugadores con estadísticas" if loaded else ""), 8000)

    # ------------------------------------------- terminar y extra innings
    def _final_inning(self) -> int | None:
        """Última entrada jugada si el partido se dio por terminado; None = sigue."""
        return (last_played_inning(self.away, self.home) or None) if self._finished else None

    def toggle_finished(self) -> None:
        """Botón Terminar: el partido queda como Final con las entradas jugadas
        (pactado a menos entradas, por tiempo…). Si ya lo estaba, lo reanuda."""
        if not self._finished:
            away, home = self.away_table.line().runs, self.home_table.line().runs
            if QMessageBox.question(
                    self, i18n.tr("Terminar partido"),
                    i18n.tr("El partido quedará como Final con {n} entradas:\n"
                            "{away} {away_runs} - {home_runs} {home}\n\n"
                            "Ya no se podrá capturar en las entradas que faltan. "
                            "Con «Reanudar» se vuelve a abrir.\n\n¿Terminar?").format(
                        n=last_played_inning(self.away, self.home), away=self.away.name,
                        away_runs=away, home_runs=home, home=self.home.name),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        self._finished = not self._finished
        self.away_table.refresh()
        self.home_table.refresh()
        self._game_changed()

    def add_extra_inning(self) -> None:
        """Agrega un extra inning a los dos equipos y pasa a su primer bateador."""
        if self._finished or extra_inning_problem(self.away_table.states,
                                                  self.home_table.states)[0]:
            return
        for team in (self.away, self.home):
            team.add_inning()
        self._innings_changed()
        self.tabs.setCurrentIndex(AWAY_TAB)

    def remove_extra_inning(self) -> None:
        """Quita el último extra inning de los dos equipos, con aviso."""
        last = self.away.innings
        if self._finished or last <= INNINGS:
            return
        if QMessageBox.warning(
                self, i18n.tr("Quitar extra inning"),
                i18n.tr("Se quitará la {inning} entrada y se borrarán las estadísticas capturadas "
                        "en ella de los dos equipos: jugadas, carreras y relevistas que entraron "
                        "en esa entrada.\n\nNo se puede deshacer. ¿Quitarla?").format(
                    inning=i18n.inning(last)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        for team in (self.away, self.home):
            team.remove_extra_inning()
        self._innings_changed()

    def _innings_changed(self) -> None:
        for table in (self.away_table, self.home_table):
            table.innings_changed()
        for pitching in (self.away_pitching, self.home_pitching):
            pitching.rebuild()  # entradas que se pueden elegir para el relevista
            pitching.pitchers_changed.emit()
        for table in (self.away_table, self.home_table):
            # Al turno que sigue o, si ya no hay (se quitó la entrada), a la última jugada.
            cell = pending_cell(table.states) or last_played_cell(table.states)
            if cell is not None:
                table.set_current(table.team.active_batter(*cell), cell[1])
        self._game_changed()

    def _game_changed(self) -> None:
        """Refresca marcador y capturas, y guarda y sincroniza el partido."""
        for table in (self.away_table, self.home_table):
            table.stats_changed.emit()

    def _on_home_stats_changed(self) -> None:
        if self._finished:  # la última entrada jugada pudo cambiar
            self.away_table.refresh()

    def _refresh_game_buttons(self) -> None:
        """Terminar y ± Extra, según cómo va el partido."""
        finished = bool(self._finished)
        self.selector.set_finished(finished, last_played_inning(self.away, self.home) > 0)
        last = self.away.innings
        problem, n = extra_inning_problem(self.away_table.states, self.home_table.states)
        if finished:
            problem = "El partido ya terminó: presiona «Reanudar» para agregar o quitar entradas."
        add_tip = i18n.tr("Agrega la {inning} entrada a los dos equipos").format(
            inning=i18n.inning(last + 1))
        if finished:
            remove_tip = i18n.tr(problem)
        elif last > INNINGS:
            remove_tip = i18n.tr("Quita la {inning} entrada de los dos equipos").format(
                inning=i18n.inning(last))
        else:
            remove_tip = i18n.tr("El partido no tiene extra innings")
        for panel in (self.away_panel, self.home_panel):
            panel.set_extra_innings(i18n.tr(problem).format(n=n), add_tip, remove_tip,
                                    last > INNINGS and not finished)

    def _has_captured_data(self) -> bool:
        for team in (self.away, self.home):
            for batter in team.batters():
                if batter.name.strip() or any(p.is_set for p in batter.plays.values()):
                    return True
        return False

    def _save_rosters(self) -> None:
        try:
            self.rosters.save()
        except OSError as exc:
            self.statusBar().showMessage(f"No se pudieron guardar los rosters: {exc}", 8000)

    def _apply_rosters(self) -> None:
        """Cada scorecard ofrece el roster guardado de su equipo."""
        for team, table in ((self.away, self.away_table), (self.home, self.home_table)):
            players = self.rosters.players(team.team_id, team.name)
            if players != table.roster:
                table.set_roster(players)
        for team, pitching in ((self.away, getattr(self, "away_pitching", None)),
                               (self.home, getattr(self, "home_pitching", None))):
            if pitching is not None:
                pitching.set_roster(self.rosters.players(team.team_id, team.name))

    # ------------------------------------------------------------ nuevo juego
    def _confirm_new_game(self) -> None:
        answer = QMessageBox.question(
            self,
            "Nuevo juego",
            "Se borrará el partido actual (jugadas, lineups y marcador).\n"
            "¿Empezar un juego nuevo?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.new_game()

    def new_game(self) -> None:
        """Descarta el partido actual y arma uno en blanco."""
        self._save_timer.stop()
        if self.storage is not None:
            self.storage.clear()
        self._last_ref = (self._last_ref[0], None)  # al abrir no se regresa al partido descartado
        self._save_session()
        lang = i18n.language()  # el juego nuevo sigue en el idioma elegido
        self._build(SavedGame(away=TeamGame(name=self._default_name("away", lang)),
                              home=TeamGame(name=self._default_name("home", lang)),
                              language=lang))

    # ------------------------------------------------------------------ idioma
    @staticmethod
    def _default_name(key: str, lang: str) -> str:
        """Nombre del equipo en un juego nuevo: VISITANTE / LOCAL (AWAY / HOME)."""
        text = "VISITANTE" if key == "away" else "LOCAL"
        return i18n.EN_TEXTS[text] if lang == i18n.EN else text

    def set_language(self, lang: str) -> None:
        """Cambia el idioma de las etiquetas y de la nomenclatura de las
        estadísticas (las jugadas guardadas no cambian)."""
        old = i18n.language()
        i18n.set_language(lang)
        lang = i18n.language()
        self.header.set_language(lang)
        if lang == old:
            return
        # Los nombres por omisión (VISITANTE / LOCAL) también se traducen.
        # Se cambian tal cual (en mayúsculas, sin capitalizar como al escribirlos).
        renamed = False
        for key, team in (("away", self.away), ("home", self.home)):
            if team.name.casefold() == self._default_name(key, old).casefold():
                team.name = self._default_name(key, lang)
                self.header.rows[key]["name"].setText(team.name)
                renamed = True
        if renamed:
            self.header.team_name_changed.emit(self.away.name, self.home.name)
        self._refresh_header()
        self._refresh_editors()
        self._schedule_save()

    # ------------------------------------------------------------ persistencia
    def _restore(self, saved: SavedGame) -> None:
        """Regresa a la pestaña en que se dejó el partido y pone cada equipo en
        el turno donde va el juego (siguiente bateador por capturar). Si el
        juego ya terminó, vuelve a la última casilla activa guardada."""
        for key, table in (("away", self.away_table), ("home", self.home_table)):
            pending = pending_cell(table.states)
            if pending is not None:
                slot, inning = pending
                target = (table.team.active_batter(slot, inning), inning)
            else:
                cell = saved.current.get(key)
                target = cell.resolve(table.team) if cell else None
            if target is not None:
                table.set_current(*target)
        self.tabs.setCurrentIndex(saved.tab if saved.tab in (AWAY_TAB, HOME_TAB) else AWAY_TAB)

    def snapshot(self) -> SavedGame:
        current = {}
        for key, table in (("away", self.away_table), ("home", self.home_table)):
            cur = table.current()
            current[key] = current_cell(table.team, cur[0], cur[2]) if cur else None
        return SavedGame(away=self.away, home=self.home, current=current,
                         tab=self.tabs.currentIndex(), tournament_id=self._game_ref[0],
                         game_id=self._game_ref[1], language=i18n.language(),
                         finished=self._finished)

    def _schedule_save(self, *_) -> None:
        self._save_timer.start()

    def save(self) -> None:
        if self.storage is None:
            return
        self._save_timer.stop()
        try:
            self.storage.save(self.snapshot())
        except OSError as exc:
            self.statusBar().showMessage(f"No se pudo guardar el partido: {exc}", 8000)

    # ------------------------------------------- sincronización con el sitio
    def _sync_body(self) -> str | None:
        """Scorecard en el formato del servidor (JSON), o None si el partido
        no es de eljuegoperfecto.com."""
        if self._game_ref[1] is None:
            return None
        try:
            payload = scorecard_payload(self.away, self.home, self._finished)
        except ValueError:
            return None
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

    def _schedule_sync(self, *_) -> None:
        if self.client.session is not None and self._game_ref[1] is not None:
            self._set_sync_status("Cambios por enviar…")
            self._sync_timer.start()

    def sync(self) -> None:
        """Manda el lineup y las jugadas a eljuegoperfecto.com si cambiaron
        (y las fotos que falten)."""
        self._sync_timer.stop()
        self.sync_pending_photos()
        game_id = self._game_ref[1]
        if self.client.session is None or game_id is None:
            return
        body = self._sync_body()
        if body is None or body == self._last_pushed:
            if body is not None and not self._sync_busy:
                self._set_sync_status(self._synced_text())
            return
        problems = lineup_problems(self.away, self.home)
        if problems:  # el servidor rechazaría todo el envío: se avisa sin mandarlo
            self._set_sync_status("No se sincronizó: " + " ".join(problems), error=True)
            return
        if self._sync_busy:  # al terminar el envío en curso se manda de nuevo
            self._sync_again = True
            return
        self._sync_busy = True
        self._set_sync_status("Enviando a eljuegoperfecto.com…")
        payload = json.loads(body)

        def job() -> None:
            try:
                detail = self.client.save_game(game_id, payload)
            except ApiError as exc:
                message = str(exc)
                if exc.status in (404, 405):  # el sitio aún no tiene PUT /boxscore/games/{id}
                    message = ("eljuegoperfecto.com todavía no acepta cambios desde la app "
                               "(falta actualizar el sitio).")
                self._sync_done.emit(game_id, body, None, message)
            except Exception as exc:  # noqa: BLE001 - no debe tirar el hilo
                self._sync_done.emit(game_id, body, None, f"Error inesperado: {exc}")
            else:
                self._sync_done.emit(game_id, body, detail, "")

        self._sync_runner(job)

    def _set_sync_status(self, text: str, error: bool = False) -> None:
        """Estado de la sincronización abajo a la derecha (en rojo si falló)."""
        self.sync_label.setText(f"⚠ {text}" if error else text)
        self.sync_label.setToolTip(text if error else "")
        self.sync_label.setStyleSheet("color: #ff6b6b; font-weight: bold;" if error else "")

    @staticmethod
    def _synced_text() -> str:
        return f"Sincronizado con eljuegoperfecto.com {time.strftime('%H:%M:%S')}"

    def _on_sync_done(self, game_id: int, body: str, detail, error: str) -> None:
        self._sync_busy = False
        if error:
            self._set_sync_status(f"No se sincronizó: {error}", error=True)
            if self.client.session is None:  # la sesión expiró
                self._sync_again = False
                self._set_logged_in(False)
                return
        elif game_id == self._game_ref[1]:
            self._last_pushed = body
            if self._finished is False and json.loads(body).get("finished") is False:
                # El sitio ya sabe que se reanudó: no se le repite en cada envío (si
                # después lo marcan Final en la web, la app no lo cambia).
                unchanged = self._sync_body() == body
                self._finished = None
                if unchanged:
                    self._last_pushed = self._sync_body()
                self._schedule_save()
            self._set_sync_status(self._synced_text())
            if self._season_wanted:  # la temporada incluye lo que se acaba de guardar
                self.refresh_season()
        again, self._sync_again = self._sync_again, False
        if again:
            self.sync()

    # Fotos del jugador: se suben recortadas a vertical y reducidas (el sitio las guarda en WebP).
    PHOTO_UPLOAD_SIZE = PHOTO_UPLOAD_SIZE  # perfil (vista Juego)
    CARD_UPLOAD_SIZE = (600, 840)        # tarjeta de temporada (vista Temporada)
    PHOTO_KINDS = ("photo", "card")

    def sync_photo(self, batter, kind: str = "photo") -> None:
        """Manda al sitio la foto (de perfil o de tarjeta) que se puso o quitó en
        Game Stats, si el jugador es del roster de eljuegoperfecto.com, hay sesión
        y falta enviarla."""
        player_id = batter.player_id
        busy = (id(batter), kind)
        if (self.client.session is None or not batter.photo_pending_for(kind)
                or busy in self._photo_busy):
            return
        key = batter.photo_key_for(kind)
        if f"{kind}:{key}" in self._photo_failed:
            return
        card = kind == "card"
        what = "la foto de tarjeta" if card else "la foto"
        path = batter.card_photo if card else batter.photo
        content = None
        if path:
            content = photo_bytes(path, self.CARD_UPLOAD_SIZE if card else self.PHOTO_UPLOAD_SIZE)
            if content is None:
                self._photo_failed.add(f"{kind}:{key}")
                self._set_sync_status(f"No se pudo leer {what} de {batter.name}.", error=True)
                return
        self._photo_busy.add(busy)
        self._set_sync_status(f"Enviando {what} de {batter.name or 'el jugador'}…")
        prefix = "card_photo" if card else "photo"
        client = self.client

        def job() -> None:
            try:
                if content is None:
                    getattr(client, f"delete_{prefix}")(player_id)
                else:
                    getattr(client, f"upload_{prefix}")(player_id, content)
            except ApiError as exc:
                self._photo_done.emit(batter, kind, key, str(exc))
            except Exception as exc:  # noqa: BLE001 - no debe tirar el hilo
                self._photo_done.emit(batter, kind, key, f"Error inesperado: {exc}")
            else:
                self._photo_done.emit(batter, kind, key, "")

        self._sync_runner(job)

    def sync_pending_photos(self) -> None:
        """Fotos de los jugadores del partido que aún no están en el sitio
        (puestas sin sesión, antes de que el sitio las aceptara o con error)."""
        if self.client.session is None:
            return
        for team in (self.away, self.home):
            for batter in team.batters():
                for kind in self.PHOTO_KINDS:
                    self.sync_photo(batter, kind)

    def _on_photo_done(self, batter, kind: str, key: str, error: str) -> None:
        self._photo_busy.discard((id(batter), kind))
        name = batter.name or "el jugador"
        what = "la foto de tarjeta" if kind == "card" else "la foto"
        if error:
            self._set_sync_status(f"No se envió {what} de {name}: {error}", error=True)
            if self.client.session is None:
                self._set_logged_in(False)
            return
        batter.mark_photo_sent(kind, key)
        self._schedule_save()
        label = "Foto de tarjeta" if kind == "card" else "Foto"
        self._set_sync_status(f"{label} de {name} enviada a eljuegoperfecto.com "
                              f"{time.strftime('%H:%M:%S')}")
        if batter.photo_pending_for(kind):  # se cambió otra vez mientras se enviaba
            self.sync_photo(batter, kind)

    # --------------------------------------------------- vista Temporada
    def refresh_season(self) -> None:
        """Consulta el bateo de la temporada del torneo del partido (en un hilo)
        para la vista Temporada de Game Stats."""
        self._season_wanted = True
        tournament_id = self._game_ref[0]
        if self.client.session is None or tournament_id is None:
            self._season = {}
            self._season_tournament = None
            self._show_season()
            return
        if self._season_busy:
            return
        self._season_busy = True
        if self._season_tournament != tournament_id:
            self._season = {}
            self._show_season("Cargando la temporada…")

        def job() -> None:
            try:
                season = self.client.season_stats(tournament_id)
            except ApiError as exc:
                self._season_done.emit(tournament_id, None, str(exc))
            except Exception as exc:  # noqa: BLE001 - no debe tirar el hilo
                self._season_done.emit(tournament_id, None, f"Error inesperado: {exc}")
            else:
                self._season_done.emit(tournament_id, season, "")

        self._sync_runner(job)

    def _on_season_done(self, tournament_id, season, error: str) -> None:
        self._season_busy = False
        if error:
            self._show_season(f"No se pudo consultar la temporada: {error}")
            if self.client.session is None:
                self._set_logged_in(False)
            return
        self._season, self._season_tournament = season, tournament_id
        self._show_season()

    def _show_season(self, note: str | None = None) -> None:
        """Pasa la temporada a los dos equipos (con su aviso, si no hay datos)."""
        if note is None:
            if self.client.session is None or self._game_ref[0] is None:
                note = "Inicia sesión y elige un partido de eljuegoperfecto.com para ver la temporada."
            elif self._season_tournament != self._game_ref[0]:
                note = "Cargando la temporada…" if self._season_busy else ""
            else:
                note = ""
        season = self._season if self._season_tournament == self._game_ref[0] else {}
        for panel in (self.away_panel, self.home_panel):
            panel.set_season(season, note)

    def flush_sync(self) -> None:
        """Al cerrar: manda lo pendiente (sin hilo) si hay sesión y no hay envío en curso."""
        if self._sync_busy or self.client.session is None or self._game_ref[1] is None:
            return
        self._sync_runner, runner = (lambda job: job()), self._sync_runner
        try:
            self.sync()
        finally:
            self._sync_runner = runner

    # -------------------------------------------------------------------- PDF
    def show_pdf_preview(self, innings: bool = True) -> None:
        """Genera el PDF en un archivo temporal y lo muestra en una ventana de
        vista previa; desde ahí se guarda (el mismo archivo que se ve).

        ``innings``: True = PDF Scorecard (con entradas), False = PDF Scoreboard.
        """
        kind = "Scorecard" if innings else "Scoreboard"
        path = Path(self._preview_dir.name) / default_file_name(self.away, self.home, innings)
        if self.pdf_preview is not None:
            self.pdf_preview.close()
        try:
            export_pdf(path, self.away, self.home, innings, bool(self._finished))
        except OSError as exc:
            QMessageBox.warning(self, "Vista previa", f"No se pudo generar el PDF:\n{exc}")
            return
        preview = PdfPreviewWindow(
            path, f"PDF {kind}", lambda: self.export_pdf(innings, source=path, open_after=False), self)
        preview.destroyed.connect(
            lambda *_: setattr(self, "pdf_preview", None) if self.pdf_preview is preview else None)
        self.pdf_preview = preview
        preview.show()
        preview.raise_()
        preview.activateWindow()

    def show_glossary_preview(self) -> None:
        """Vista previa del PDF del glosario de las jugadas (abreviaturas en el
        idioma elegido, descripción en español); desde ahí se guarda."""
        path = Path(self._preview_dir.name) / glossary_file_name()
        if self.pdf_preview is not None:
            self.pdf_preview.close()
        try:
            export_glossary(path)
        except OSError as exc:
            QMessageBox.warning(self, "Vista previa", f"No se pudo generar el PDF:\n{exc}")
            return
        preview = PdfPreviewWindow(path, "Glosario de jugadas",
                                   lambda: self.save_glossary(path), self)
        preview.destroyed.connect(
            lambda *_: setattr(self, "pdf_preview", None) if self.pdf_preview is preview else None)
        self.pdf_preview = preview
        preview.show()
        preview.raise_()
        preview.activateWindow()

    def save_glossary(self, source: Path) -> None:
        """Pide dónde guardar el glosario (el PDF de la vista previa) y lo copia."""
        folder = self._pdf_dir or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar glosario en PDF", str(Path(folder) / source.name), "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            shutil.copyfile(source, path)
        except OSError as exc:
            QMessageBox.warning(self, "Guardar PDF", f"No se pudo guardar el PDF:\n{exc}")
            return
        self._pdf_dir = str(Path(path).parent)
        self.statusBar().showMessage(f"PDF guardado en {path}", 8000)
        if self.pdf_preview is not None:
            self.pdf_preview.mark_saved(path)

    def export_pdf(self, innings: bool = True, source: Path | None = None,
                   open_after: bool = True) -> None:
        """Pide dónde guardar y guarda el PDF (y lo abre si ``open_after``).

        ``innings``: True = PDF Scorecard (con entradas), False = PDF Scoreboard.
        ``source``: PDF ya generado (el de la vista previa) que solo se copia.
        """
        kind = "scorecards" if innings else "scoreboard"
        folder = self._pdf_dir or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            f"Exportar {kind} a PDF",
            str(Path(folder) / default_file_name(self.away, self.home, innings)),
            "PDF (*.pdf)",
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            if source is not None:
                shutil.copyfile(source, path)
            else:
                export_pdf(path, self.away, self.home, innings, bool(self._finished))
        except OSError as exc:
            QMessageBox.warning(self, "Exportar PDF", f"No se pudo guardar el PDF:\n{exc}")
            return
        self._pdf_dir = str(Path(path).parent)
        self.statusBar().showMessage(f"PDF guardado en {path}", 8000)
        if open_after:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        elif self.pdf_preview is not None:
            self.pdf_preview.mark_saved(path)

    # ------------------------------------------------------------ marcador OBS
    def open_default_scoreboard(self) -> None:
        """Al iniciar: abre el marcador OBS en modo Default, sin quitarle el
        foco a la ventana principal."""
        self.header.obs_buttons[DEFAULT_SCOREBOARD_MODE].setChecked(True)
        self.show_scoreboard(DEFAULT_SCOREBOARD_MODE)
        self.raise_()
        self.activateWindow()

    def show_scorecard(self) -> None:
        """El scorecard va en la ventana principal: la trae al frente."""
        self.show()
        self.raise_()
        self.activateWindow()

    def show_scoreboard(self, mode: str = "linescore") -> None:
        """Abre (o trae al frente) la ventana compacta del marcador en ``mode``
        ("linescore", "score" o "slim")."""
        if self.scoreboard is None:
            # Ventana independiente (sin dueño): no queda siempre encima de la
            # principal; se cierra con ella (closeEvent).
            self.scoreboard = ScoreboardWindow()
            self.scoreboard.bind(self)
        self.scoreboard.set_mode(mode)
        self.scoreboard.show()
        self.scoreboard.raise_()
        self.scoreboard.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.pdf_preview is not None:
            self.pdf_preview.close()
        if self.scoreboard is not None:
            self.scoreboard.close()
        self.save()
        self.flush_sync()
        super().closeEvent(event)

    def _update_tab_titles(self, away: str, home: str) -> None:
        self.scorecard.set_team_names(away, home)

    # ---------------------------------------------------------- vista compacta
    def _set_compact(self, compact: bool) -> None:
        """Vista compacta: datos arriba (botones debajo del marcador); abajo la
        tabla angosta con la captura justo a su derecha, dentro de la pestaña.
        La ventana se ajusta a su contenido y no se puede maximizar.
        Vista completa: scorecard a la izquierda y captura a la derecha."""
        self.header.set_compact(compact)
        panels = (self.away_panel, self.home_panel)
        for panel in panels:  # outs: en el conteo de los datos del juego
            panel.editor.outs_display.set_hidden(compact)
        if compact:
            for panel in panels:
                panel.dock_editor()
        else:
            for i, panel in enumerate(panels):
                self.editor_stack.insertWidget(i, panel.editor)
                self.play_bar_stack.insertWidget(i, panel.play_buttons)
            self.editor_stack.setCurrentIndex(self.tabs.currentIndex())
            self.play_bar_stack.setCurrentIndex(self.tabs.currentIndex())
        changed = compact != self.compact
        self.compact = compact
        self._refresh_editor_visibility()
        if changed and self.isVisible():
            if compact:
                self._full_size = self.size()
            self._set_maximizable(not compact)
            QTimer.singleShot(0, self._pack if compact else self._restore_full_size)

    def _set_maximizable(self, enabled: bool) -> None:
        if not enabled and self.isMaximized():
            self.showNormal()
        if bool(self.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint) != enabled:
            self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, enabled)
            self.show()  # cambiar las banderas oculta la ventana

    def _pack(self) -> None:
        """Vista compacta: la ventana toma el ancho justo de su contenido."""
        if self.compact:
            self.centralWidget().layout().activate()
            self.resize(self.minimumSizeHint().width(), self.height())

    def _restore_full_size(self) -> None:
        if not self.compact and getattr(self, "_full_size", None) is not None:
            self.resize(self._full_size)

    def _refresh_editor_visibility(self) -> None:
        """La captura de la jugada solo se ve en la vista completa de Bateadores."""
        full = not self.compact and self.scorecard.view == BATTING_VIEW
        self.editor_stack.setVisible(full)
        self.play_bar_stack.setVisible(full)

    def _refresh_header(self, *_) -> None:
        """R/H/E de cada equipo, entrada, bases y cuenta en el recuadro de datos."""
        totals = {}
        for key, team, table in (("away", self.away, self.away_table),
                                 ("home", self.home, self.home_table)):
            line = table.line()
            totals[key] = (line.runs, line.hits, team.errors)
        game = (self.away, self.away_table.states, self.home, self.home_table.states)
        self.header.turn_bar.show_matchup(current_matchup(*game))
        self._refresh_game_buttons()
        sit = game_situation(*game)
        if sit is None:
            self.header.show_game(totals, i18n.tr("Final"), frozenset(), 0, 0, 0)
            return
        arrow = "▲" if sit.batting == "away" else "▼"
        editor = (self.away_panel if sit.batting == "away" else self.home_panel).editor
        self.header.show_game(totals, f"{arrow} {i18n.inning(sit.inning)}", sit.bases,
                              editor.balls_count.value(), editor.strikes_count.value(), sit.outs)

    def _game_outs(self) -> int:
        sit = game_situation(self.away, self.away_table.states, self.home, self.home_table.states)
        return sit.outs if sit else 0

    def _refresh_editors(self) -> None:
        """El título del panel de captura incluye el nombre del equipo."""
        self.away_panel._refresh_editor()
        self.home_panel._refresh_editor()
