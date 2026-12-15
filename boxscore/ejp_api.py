"""Cliente de la API de El Juego Perfecto (``/api/boxscore/*``).

La app se identifica con el encabezado ``X-Client: the-perfect-boxscore``; el
login (usuario o correo + contraseña) devuelve un token de Sanctum que se manda
como ``Authorization: Bearer`` en las demás consultas.

Las ventanas Jugadores, Equipos y Calendario usan las mismas rutas que el panel
de administración del sitio (``/api/players``, ``/api/teams`` y
``/api/tournaments/*``), con el token de la app y las mismas reglas: cada
usuario ve y cambia sólo lo suyo; los administradores, todo.

La URL base se puede cambiar con la variable de entorno ``PBS_API_URL`` (por
ejemplo ``http://127.0.0.1:8000/api`` para el backend local).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field

from boxscore.models import SeasonLine
from boxscore.app_info import APP_NAME, APP_VERSION, SITE_URL

CLIENT_HEADER = "X-Client"
CLIENT_ID = "the-perfect-boxscore"
TIMEOUT_S = 15
USER_AGENT = f"{APP_NAME.replace(' ', '')}/{APP_VERSION}"


def default_base_url() -> str:
    return os.environ.get("PBS_API_URL", f"{SITE_URL}/api").rstrip("/")


class ApiError(Exception):
    """Error de la API con un mensaje para mostrar al usuario."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ datos
@dataclass
class RosterPlayer:
    player_id: int
    name: str
    number: str = ""
    position: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> RosterPlayer:
        return cls(int(d["player_id"]), str(d.get("name") or ""),
                   str(d.get("number") or ""), str(d.get("position") or ""))

    def to_dict(self) -> dict:
        return {"player_id": self.player_id, "name": self.name,
                "number": self.number, "position": self.position}

    def label(self) -> str:
        """'#7 Jesús Herrera (2B)' para la lista del scorecard."""
        num = f"#{self.number} " if self.number else ""
        pos = f" ({self.position})" if self.position else ""
        return f"{num}{self.name}{pos}"


@dataclass
class TeamInfo:
    id: int
    name: str
    short_name: str = ""
    abreviation: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> TeamInfo:
        return cls(int(d["id"]), str(d.get("name") or ""),
                   str(d.get("short_name") or ""), str(d.get("abreviation") or ""))


@dataclass
class Tournament:
    id: int
    name: str
    start_date: str = ""
    total_innings: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> Tournament:
        innings = d.get("total_innings")
        return cls(int(d["id"]), str(d.get("name") or ""), str(d.get("start_date") or ""),
                   None if innings is None else int(innings))


@dataclass
class GameInfo:
    id: int
    tournament_id: int
    away: TeamInfo
    home: TeamInfo
    game_date: str = ""
    status_name: str = ""
    game_number: int = 0
    away_errors: int | None = None
    home_errors: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> GameInfo:
        def opt(key):
            return None if d.get(key) is None else int(d[key])
        return cls(int(d["id"]), int(d.get("tournament_id") or 0),
                   TeamInfo.from_dict(d["away_team"]), TeamInfo.from_dict(d["home_team"]),
                   str(d.get("game_date") or ""), str(d.get("status_name") or ""),
                   int(d.get("game_number") or 0), opt("away_errors"), opt("home_errors"))

    def label(self) -> str:
        """'J1 · 2026-12-05 19:00 · Venados @ Tomateros (Final)'."""
        number = f"J{self.game_number} · " if self.game_number else ""
        when = f"{self.game_date} · " if self.game_date else ""
        status = f" ({self.status_name})" if self.status_name else ""
        return f"{number}{when}{self.away.name} @ {self.home.name}{status}"


STAT_KEYS = ["pa", "ab", "r", "h", "doubles", "triples", "hr", "rbi", "bb", "k", "hbp", "sf", "sh",
             "sb", "lob"]

# Códigos de jugada de EJPMX -> los del scorecard (ponches: S tirándole, C cantado).
SERVER_RESULTS = {"KS": "K", "KC": "ꓘ", "KDS": "K+", "KDC": "ꓘ+"}


@dataclass
class PlayInfo:
    """Turno al bat capturado en el servidor (game_plate_appearances)."""

    inning: int
    result: str
    notation: str = ""
    rbi: int = 0
    bases: int = 0
    scored: bool = False
    out_on_base: bool = False
    sequence: int = 1
    out_type: str = ""       # PK revire, PC pisa y corre
    out_notation: str = ""
    stolen_bases: set[int] = field(default_factory=set)
    dp_notation: str = ""
    # Renglones (``BattingLine.row``) del otro out del DP y del corredor emergente.
    dp_runner_order: int | None = None
    runner_order: int | None = None
    runner_base: int = 0
    # Renglón del bateador en cuyo turno fue el out en base (corredor forzado en un FC).
    out_during_order: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> PlayInfo:
        def opt(key):
            return None if d.get(key) is None else int(d[key])
        result = str(d.get("result") or "")
        steals = {int(c) for c in str(d.get("stolen_bases") or "") if c in "234"}
        return cls(int(d["inning"]), SERVER_RESULTS.get(result, result),
                   str(d.get("notation") or ""), int(d.get("rbi") or 0), int(d.get("bases") or 0),
                   bool(d.get("scored")), bool(d.get("out_on_base")), int(d.get("sequence") or 1),
                   str(d.get("out_type") or ""), str(d.get("out_notation") or ""), steals,
                   str(d.get("dp_notation") or ""), opt("dp_runner_order"), opt("runner_order"),
                   int(d.get("runner_base") or 0), opt("out_during_order"))


@dataclass
class BattingLine:
    """Renglón de estadísticas de un jugador en el partido (del servidor).
    ``player_id`` None = renglón sin jugador del roster (nombre provisional)."""

    player_id: int | None
    name: str
    number: str = ""
    batting_order: int | None = None
    sub_order: int = 0
    position: str = ""
    stats: dict[str, int] = field(default_factory=dict)
    entered_inning: int | None = None
    plays: list[PlayInfo] = field(default_factory=list)
    row: int | None = None  # renglón en el servidor (1.., los cambios cuentan)

    @classmethod
    def from_dict(cls, d: dict) -> BattingLine:
        order, entered = d.get("batting_order"), d.get("entered_inning")
        return cls(None if d.get("player_id") is None else int(d["player_id"]),
                   str(d.get("name") or ""), str(d.get("number") or ""),
                   None if order is None else int(order), int(d.get("sub_order") or 0),
                   str(d.get("position") or ""),
                   {k: int(d.get(k) or 0) for k in STAT_KEYS},
                   None if entered is None else int(entered),
                   [PlayInfo.from_dict(p) for p in d.get("plays", [])],
                   None if d.get("row") is None else int(d["row"]))


@dataclass
class PitchingInfo:
    """Lanzador del equipo en el servidor (game_pitching_lines), en orden: el
    abridor primero. Lo que recibió se recalcula en la app del scorecard."""

    player_id: int | None
    name: str
    entered_inning: int | None = None
    entered_outs: int = 0
    er: int | None = None
    pitches: int = 0
    balks: int = 0

    @classmethod
    def from_dict(cls, d: dict) -> PitchingInfo:
        def opt(key):
            return None if d.get(key) is None else int(d[key])
        return cls(opt("player_id"), str(d.get("name") or ""), opt("entered_inning"),
                   int(d.get("entered_outs") or 0), opt("er"),
                   int(d.get("pitches") or 0), int(d.get("balks") or 0))


@dataclass
class GameSide:
    team: TeamInfo
    roster: list[RosterPlayer]
    batting: list[BattingLine]
    pitching: list[PitchingInfo] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> GameSide:
        return cls(TeamInfo.from_dict(d["team"]),
                   [RosterPlayer.from_dict(p) for p in d.get("roster", [])],
                   [BattingLine.from_dict(b) for b in d.get("batting", [])],
                   [PitchingInfo.from_dict(p) for p in d.get("pitching") or []])


@dataclass
class GameDetail:
    info: GameInfo
    away: GameSide
    home: GameSide

    @classmethod
    def from_dict(cls, d: dict) -> GameDetail:
        return cls(GameInfo.from_dict(d), GameSide.from_dict(d["away"]), GameSide.from_dict(d["home"]))


@dataclass
class RosterEntry:
    """Jugador del roster de un equipo en el torneo (pestaña Roster)."""

    player_id: int
    first_name: str
    last_name: str = ""
    second_last_name: str = ""
    curp: str = ""
    birthdate: str = ""       # AAAA-MM-DD
    position_id: int | None = None
    position: str = ""
    added_at: str = ""
    deleted: bool = False     # eliminado del catálogo (sigue en el roster)

    @classmethod
    def from_dict(cls, d: dict) -> RosterEntry:
        pos = d.get("position_id")
        return cls(int(d["player_id"]), str(d.get("first_name") or ""),
                   str(d.get("last_name") or ""), str(d.get("second_last_name") or ""),
                   str(d.get("curp") or ""), str(d.get("birthdate") or "")[:10],
                   None if pos is None else int(pos), str(d.get("position") or ""),
                   str(d.get("added_at") or ""), bool(d.get("deleted")))

    @property
    def name(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name, self.second_last_name) if p)

    def to_roster_player(self) -> RosterPlayer:
        return RosterPlayer(self.player_id, self.name, "", self.position)


@dataclass
class FieldingPosition:
    id: int
    code: str
    name: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> FieldingPosition:
        return cls(int(d["id"]), str(d.get("code") or ""), str(d.get("name") or ""))


@dataclass
class TeamRoster:
    """Roster de un equipo: ``season_started`` = el torneo ya tiene partidos
    (quitar a un jugador es darlo de baja)."""

    team: TeamInfo
    players: list[RosterEntry]
    season_started: bool = False
    positions: list[FieldingPosition] = field(default_factory=list)
    movement: str = ""   # en la respuesta de quitar: "baja"

    @classmethod
    def from_dict(cls, d: dict, positions: list[FieldingPosition] | None = None) -> TeamRoster:
        movement = d.get("movement") or {}
        return cls(TeamInfo.from_dict(d["team"]),
                   [RosterEntry.from_dict(p) for p in d.get("data", [])],
                   bool(d.get("season_started")),
                   [FieldingPosition.from_dict(p) for p in d["positions"]]
                   if d.get("positions") is not None else list(positions or []),
                   str(movement.get("movement") or "") if isinstance(movement, dict) else "")


def _owner(d: dict) -> str:
    return str((d.get("user") or {}).get("name") or "")


@dataclass
class CatalogPlayer:
    """Jugador del catálogo del usuario (ventana Jugadores)."""

    id: int
    first_name: str
    last_name: str = ""
    second_last_name: str = ""
    curp: str = ""
    birthdate: str = ""       # AAAA-MM-DD
    is_active: bool = True
    owner: str = ""
    photo_url: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> CatalogPlayer:
        return cls(int(d["id"]), str(d.get("first_name") or ""), str(d.get("last_name") or ""),
                   str(d.get("second_last_name") or ""), str(d.get("curp") or ""),
                   str(d.get("birthdate") or "")[:10], bool(d.get("is_active", True)),
                   _owner(d), str(d.get("photo_url") or ""))

    @property
    def name(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name, self.second_last_name) if p)


@dataclass
class CatalogTeam:
    """Equipo del catálogo del usuario (ventana Equipos)."""

    id: int
    name: str
    short_name: str = ""
    abbreviation: str = ""
    is_active: bool = True
    owner: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> CatalogTeam:
        return cls(int(d["id"]), str(d.get("name") or ""), str(d.get("short_name") or ""),
                   str(d.get("abbreviation") or ""), bool(d.get("is_active", True)), _owner(d))


@dataclass
class ScheduledGame:
    """Partido del calendario del torneo (ventana Calendario)."""

    id: int
    game_number: int
    matchday: int
    round: int
    series: int
    series_game: int
    away: CatalogTeam
    home: CatalogTeam
    scheduled_at: str = ""    # AAAA-MM-DD HH:MM
    status: str = "scheduled"
    away_score: int | None = None
    home_score: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> ScheduledGame:
        def opt(key):
            return None if d.get(key) is None else int(d[key])
        return cls(int(d["id"]), opt("game_number") or 0, opt("matchday") or 0, opt("round") or 0,
                   opt("series") or 0, opt("series_game") or 0,
                   CatalogTeam.from_dict(d["away_team"]), CatalogTeam.from_dict(d["home_team"]),
                   str(d.get("scheduled_at") or "")[:16], str(d.get("status") or "scheduled"),
                   opt("away_score"), opt("home_score"))

    @property
    def date(self) -> str:
        return self.scheduled_at[:10]

    @property
    def time(self) -> str:
        return self.scheduled_at[11:16]

    @property
    def has_score(self) -> bool:
        return self.away_score is not None or self.home_score is not None


@dataclass
class ImportRow:
    """Renglón de la vista previa de una carga desde Excel."""

    row: str
    action: str               # create, update, unchanged o skip
    errors: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> ImportRow:
        return cls(str(d.get("row") or ""), str(d.get("action") or ""),
                   [str(e) for e in d.get("errors") or []])


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> ImportResult:
        return cls(int(d.get("created") or 0), int(d.get("updated") or 0),
                   [str(e) for e in d.get("errors") or []])


@dataclass
class Session:
    token: str
    user_id: int
    user_name: str
    email: str = ""


# ------------------------------------------------------------------ cliente
class EjpClient:
    """Llamadas HTTP a la API (síncronas, con tiempo de espera)."""

    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or default_base_url()).rstrip("/")
        self.session: Session | None = None

    @property
    def logged_in(self) -> bool:
        return self.session is not None

    def _request(self, method: str, path: str, body: dict | None = None,
                 files: dict[str, tuple[str, bytes, str]] | None = None):
        """Respuesta JSON de la API (ver ``_send``)."""
        raw = self._send(method, path, body, files)
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            raise ApiError("El servidor respondió algo que no es JSON.") from None

    def _send(self, method: str, path: str, body: dict | None = None,
              files: dict[str, tuple[str, bytes, str]] | None = None) -> bytes:
        """``files``: {campo: (nombre, bytes, tipo)} se manda como multipart/form-data
        (junto con los campos de ``body``)."""
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            CLIENT_HEADER: CLIENT_ID,
        }
        data = None
        if files:
            boundary = f"----PerfectBoxscore{uuid.uuid4().hex}"
            parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                     f'{value}\r\n'.encode() for name, value in (body or {}).items()]
            for field_name, (file_name, content, content_type) in files.items():
                parts.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{field_name}"; '
                    f'filename="{file_name}"\r\nContent-Type: {content_type}\r\n\r\n'.encode()
                    + content + b"\r\n")
            data = b"".join(parts) + f"--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.session is not None:
            headers["Authorization"] = f"Bearer {self.session.token}"
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise ApiError(self._error_message(exc), exc.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(f"No se pudo conectar con {self.base_url}:\n{reason}") from None

    def _error_message(self, exc: urllib.error.HTTPError) -> str:
        message = ""
        try:
            payload = json.loads(exc.read().decode("utf-8"))
            message = payload.get("message", "")
            errors = payload.get("errors") or {}
            if errors:
                message = next(iter(errors.values()))[0]
        except (ValueError, AttributeError, IndexError, TypeError, OSError):
            pass
        if exc.code == 401 and self.session is not None:
            self.session = None  # token vencido o revocado
            return "La sesión expiró. Vuelve a iniciar sesión."
        if exc.code == 429:
            return "Demasiados intentos. Espera un minuto e inténtalo de nuevo."
        return message or f"Error {exc.code} del servidor."

    # ---------------------------------------------------------------- sesión
    def login(self, usuario: str, password: str) -> Session:
        self.session = None
        data = self._request("POST", "/boxscore/login",
                             {"usuario": usuario, "password": password})
        user = data.get("user") or {}
        if not data.get("token"):
            raise ApiError(data.get("message") or "El servidor no devolvió el token.")
        self.session = Session(str(data["token"]), int(user.get("id") or 0),
                               str(user.get("name") or usuario), str(user.get("email") or ""))
        return self.session

    def logout(self) -> None:
        if self.session is None:
            return
        try:
            self._request("POST", "/boxscore/logout", {})
        except ApiError:
            pass  # sin red: el token vence solo
        self.session = None

    # ------------------------------------------------------------- consultas
    def tournaments(self) -> list[Tournament]:
        return [Tournament.from_dict(t) for t in self._request("GET", "/boxscore/tournaments").get("data", [])]

    def games(self, tournament_id: int) -> list[GameInfo]:
        data = self._request("GET", f"/boxscore/tournaments/{int(tournament_id)}/games")
        return [GameInfo.from_dict(g) for g in data.get("data", [])]

    def rosters(self, tournament_id: int) -> list[tuple[TeamInfo, list[RosterPlayer]]]:
        data = self._request("GET", f"/boxscore/tournaments/{int(tournament_id)}/rosters")
        return [(TeamInfo.from_dict(t), [RosterPlayer.from_dict(p) for p in t.get("players", [])])
                for t in data.get("data", [])]

    def game(self, game_id: int) -> GameDetail:
        return GameDetail.from_dict(self._request("GET", f"/boxscore/games/{int(game_id)}")["data"])

    def upload_photo(self, player_id: int, content: bytes, file_name: str = "foto.jpg",
                     content_type: str = "image/jpeg") -> str | None:
        """Sube la foto del jugador (ventana Game Stats); regresa su URL en el sitio."""
        data = self._request("POST", f"/boxscore/players/{int(player_id)}/photo",
                             files={"photo": (file_name, content, content_type)})
        return data.get("photo_url")

    def delete_photo(self, player_id: int) -> None:
        self._request("DELETE", f"/boxscore/players/{int(player_id)}/photo")

    def upload_card_photo(self, player_id: int, content: bytes, file_name: str = "tarjeta.jpg",
                          content_type: str = "image/jpeg") -> str | None:
        """Sube la foto de la tarjeta de temporada (Game Stats, vista Temporada)."""
        data = self._request("POST", f"/boxscore/players/{int(player_id)}/card-photo",
                             files={"photo": (file_name, content, content_type)})
        return data.get("card_photo_url")

    def delete_card_photo(self, player_id: int) -> None:
        self._request("DELETE", f"/boxscore/players/{int(player_id)}/card-photo")

    def season_stats(self, tournament_id: int) -> dict[int, SeasonLine]:
        """Bateo de la temporada por jugador (suma de sus renglones por equipo)."""
        data = self._request("GET", f"/boxscore/tournaments/{int(tournament_id)}/stats/batting")
        season: dict[int, SeasonLine] = {}
        for row in data.get("data", []):
            line = SeasonLine(**{f: int(row.get(f) or 0) for f in ("g", "ab", "h", "hr", "rbi", "r")})
            pid = int(row["player_id"])
            season[pid] = season[pid] + line if pid in season else line
        return season

    # ---------------------------------------------------------------- roster
    def _roster_path(self, tournament_id: int, team_id: int) -> str:
        return f"/boxscore/tournaments/{int(tournament_id)}/teams/{int(team_id)}/roster"

    def team_roster(self, tournament_id: int, team_id: int) -> TeamRoster:
        """Roster del equipo en el torneo, con el catálogo de posiciones."""
        return TeamRoster.from_dict(self._request("GET", self._roster_path(tournament_id, team_id)))

    def update_roster_player(self, tournament_id: int, team_id: int, player_id: int,
                             changes: dict) -> RosterEntry:
        """Edita al jugador del roster. ``changes``: first_name, last_name,
        second_last_name, curp, birthdate y fielding_position_id (sólo lo que cambia)."""
        data = self._request("PUT", f"{self._roster_path(tournament_id, team_id)}/{int(player_id)}",
                             changes)
        return RosterEntry.from_dict(data["data"])

    def remove_roster_player(self, tournament_id: int, team_id: int,
                             player_id: int) -> TeamRoster:
        """Quita al jugador del roster (baja si la temporada ya empezó); regresa
        el roster que queda (sin posiciones)."""
        return TeamRoster.from_dict(self._request(
            "DELETE", f"{self._roster_path(tournament_id, team_id)}/{int(player_id)}"))

    # ------------------------------------------- catálogos (menús con sesión)
    def players(self) -> list[CatalogPlayer]:
        return [CatalogPlayer.from_dict(p) for p in self._request("GET", "/players")]

    def create_player(self, values: dict) -> CatalogPlayer:
        return CatalogPlayer.from_dict(self._request("POST", "/players", values))

    def update_player(self, player_id: int, changes: dict) -> CatalogPlayer:
        return CatalogPlayer.from_dict(self._request("PUT", f"/players/{int(player_id)}", changes))

    def delete_player(self, player_id: int) -> None:
        self._request("DELETE", f"/players/{int(player_id)}")

    def download(self, url: str) -> bytes:
        """Archivo público del sitio (la foto de un jugador); va sin el token."""
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ApiError(f"No se pudo descargar la foto:\n{exc}") from None

    def teams(self) -> list[CatalogTeam]:
        return [CatalogTeam.from_dict(t) for t in self._request("GET", "/teams")]

    def create_team(self, values: dict) -> CatalogTeam:
        return CatalogTeam.from_dict(self._request("POST", "/teams", values))

    def update_team(self, team_id: int, changes: dict) -> CatalogTeam:
        return CatalogTeam.from_dict(self._request("PUT", f"/teams/{int(team_id)}", changes))

    def delete_team(self, team_id: int) -> None:
        self._request("DELETE", f"/teams/{int(team_id)}")

    def template(self, catalog: str) -> bytes:
        """Plantilla de Excel del catálogo ("players" o "teams")."""
        return self._send("GET", f"/{catalog}/template")

    def _import_file(self, path: str, file_name: str, content: bytes, options: dict) -> dict:
        return self._request("POST", path, options,
                             files={"file": (file_name, content, "application/octet-stream")})

    def preview_players_import(self, file_name: str, content: bytes,
                               skip_identity: bool = False) -> list[ImportRow]:
        """Lo que haría la carga de jugadores, renglón por renglón (no guarda nada).
        ``skip_identity``: no exige CURP ni fecha de nacimiento."""
        data = self._import_file("/players/import/preview", file_name, content,
                                 {"skip_identity_validation": int(skip_identity)})
        return [ImportRow.from_dict(r) for r in data.get("rows", [])]

    def import_players(self, file_name: str, content: bytes,
                       skip_identity: bool = False) -> ImportResult:
        return ImportResult.from_dict(self._import_file(
            "/players/import", file_name, content, {"skip_identity_validation": int(skip_identity)}))

    def import_teams(self, file_name: str, content: bytes) -> ImportResult:
        return ImportResult.from_dict(self._import_file("/teams/import", file_name, content, {}))

    def tournament_teams(self, tournament_id: int) -> list[CatalogTeam]:
        """Equipos inscritos en el torneo."""
        return [CatalogTeam.from_dict(t)
                for t in self._request("GET", f"/tournaments/{int(tournament_id)}/teams")]

    def available_players(self, tournament_id: int, team_id: int) -> list[CatalogPlayer]:
        """Jugadores activos que no están en el roster de ningún equipo del torneo."""
        data = self._request("GET", f"/tournaments/{int(tournament_id)}/teams/{int(team_id)}/players")
        return [CatalogPlayer.from_dict(p) for p in data.get("available", [])]

    def add_roster_players(self, tournament_id: int, team_id: int, player_ids: list[int]) -> None:
        """Da de alta jugadores en el roster del equipo (queda en la bitácora del sitio)."""
        self._request("POST", f"/tournaments/{int(tournament_id)}/teams/{int(team_id)}/players",
                      {"player_ids": [int(p) for p in player_ids]})

    def schedule(self, tournament_id: int) -> list[ScheduledGame]:
        """Calendario del torneo, por jornada y fecha."""
        data = self._request("GET", f"/tournaments/{int(tournament_id)}/games")
        games = [ScheduledGame.from_dict(g) for g in data.get("games", [])]
        return sorted(games, key=lambda g: (g.matchday, g.scheduled_at, g.game_number))

    def update_scheduled_game(self, tournament_id: int, game_id: int, values: dict) -> None:
        """``values``: away_team_id, home_team_id, scheduled_at (AAAA-MM-DD HH:MM) y status."""
        self._request("PUT", f"/tournaments/{int(tournament_id)}/games/{int(game_id)}", values)

    def save_game(self, game_id: int, payload: dict) -> GameDetail:
        """Guarda el scorecard (ver ``boxscore.ejp_sync.scorecard_payload``)."""
        data = self._request("PUT", f"/boxscore/games/{int(game_id)}", payload)
        return GameDetail.from_dict(data["data"])
