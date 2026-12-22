"""Persistencia del partido en un archivo JSON.

Se guarda todo lo capturado: nombres de equipos, errores, lineup (titulares y
sustitutos), jugadas por entrada, la casilla activa de cada equipo y la pestaña
abierta. Al abrir la aplicación se restaura el partido tal como se dejó.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from boxscore.models import INNINGS, MAX_INNINGS, Batter, PlateAppearance, Pitcher, TeamGame

FORMAT_VERSION = 1
APP_DIR_NAME = "PerfectBoxscore"
OLD_APP_DIR_NAMES = ["PerfectBoxScore"]  # nombres anteriores de la carpeta de datos
FILE_NAME = "partido.json"
PORTABLE_MARKER = "portable"  # archivo vacío junto a la app que activa el modo portable


def app_dir() -> Path:
    """Carpeta de la aplicación (igual en Windows, Linux y macOS).

    - Empaquetada (PyInstaller, cx_Freeze...): carpeta del ejecutable; en macOS,
      la carpeta que contiene el ``.app`` (no se escribe dentro del bundle).
    - Desde el código: carpeta del proyecto (donde está ``main.py``).
    """
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        for parent in exe.parents:
            if parent.suffix == ".app":
                return parent.parent
        return exe.parent
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Carpeta de datos del usuario según el sistema."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_DATA_HOME")
        root = Path(base) if base else Path.home() / ".local" / "share"
    return root / APP_DIR_NAME


def is_portable() -> bool:
    """Modo portable: hay un archivo ``portable`` junto a la aplicación."""
    return (app_dir() / PORTABLE_MARKER).is_file()


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".pbs_write_test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def default_path() -> Path:
    """Archivo del partido.

    - Normal: carpeta de datos del usuario (siempre se puede escribir y las
      actualizaciones de la app no la tocan).
    - Portable (archivo ``portable`` junto a la app): junto a la aplicación, para
      que el partido viaje con ella. Si esa carpeta no se puede escribir, se usa
      la del usuario.
    """
    if is_portable() and _writable(app_dir()):
        return app_dir() / FILE_NAME
    return user_data_dir() / FILE_NAME


# ---------------------------------------------------------------- serializar
def _opt_int(value) -> int | None:
    return None if value is None else int(value)


def play_to_dict(play: PlateAppearance) -> dict:
    return {
        "result": play.result,
        "notation": play.notation,
        "reached": play.reached,
        "out_on_base": play.out_on_base,
        "picked_off": play.picked_off,
        "pickoff_notation": play.pickoff_notation,
        "tag_out_notation": play.tag_out_notation,
        "dp_runner": play.dp_runner,
        "dp_notation": play.dp_notation,
        "rbi": play.rbi,
        "stolen_bases": sorted(play.stolen_bases),
        "pinch_runner": play.pinch_runner,
        "pinch_base": play.pinch_base,
    }


def play_from_dict(data: dict) -> PlateAppearance:
    return PlateAppearance(
        result=str(data.get("result", "")),
        notation=str(data.get("notation", "")),
        reached=int(data.get("reached", 0)),
        out_on_base=bool(data.get("out_on_base", False)),
        picked_off=bool(data.get("picked_off", False)),
        pickoff_notation=str(data.get("pickoff_notation", "")),
        tag_out_notation=str(data.get("tag_out_notation", "")),
        dp_runner=None if data.get("dp_runner") is None else int(data["dp_runner"]),
        dp_notation=str(data.get("dp_notation", "")),
        rbi=int(data.get("rbi", 0)),
        stolen_bases={int(b) for b in data.get("stolen_bases", [])},
        # Partidos guardados antes del corredor emergente: sin él.
        pinch_runner=None if data.get("pinch_runner") is None else int(data["pinch_runner"]),
        pinch_base=int(data.get("pinch_base", 0)),
    )


def batter_to_dict(batter: Batter) -> dict:
    return {
        "name": batter.name,
        "position": batter.position,
        "entered_inning": batter.entered_inning,
        "photo": batter.photo,
        "photo_sent": batter.photo_sent,
        "card_photo": batter.card_photo,
        "card_photo_sent": batter.card_photo_sent,
        "player_id": batter.player_id,
        # Solo jugadas capturadas; las llaves JSON son texto.
        "plays": {str(i): play_to_dict(p) for i, p in sorted(batter.plays.items()) if p.is_set},
    }


def batter_from_dict(data: dict) -> Batter:
    entered = data.get("entered_inning")
    return Batter(
        name=str(data.get("name", "")),  # se capitaliza al mostrarse en el lineup
        position=str(data.get("position", "")),
        entered_inning=None if entered is None else int(entered),
        plays={int(i): play_from_dict(p) for i, p in data.get("plays", {}).items()},
        photo=str(data.get("photo", "")),
        player_id=_opt_int(data.get("player_id")),
        photo_sent=str(data.get("photo_sent", "")),
        card_photo=str(data.get("card_photo", "")),
        card_photo_sent=str(data.get("card_photo_sent", "")),
    )


def pitcher_to_dict(pitcher: Pitcher) -> dict:
    return {
        "name": pitcher.name,
        "player_id": pitcher.player_id,
        "entered_inning": pitcher.entered_inning,
        "entered_outs": pitcher.entered_outs,
        "er": pitcher.er,
        "pitches": pitcher.pitches,
        "balks": pitcher.balks,
    }


def pitcher_from_dict(data: dict) -> Pitcher:
    return Pitcher(
        name=str(data.get("name", "")),
        player_id=_opt_int(data.get("player_id")),
        entered_inning=_opt_int(data.get("entered_inning")),
        entered_outs=min(max(int(data.get("entered_outs") or 0), 0), 2),
        er=_opt_int(data.get("er")),
        pitches=int(data.get("pitches") or 0),
        balks=int(data.get("balks") or 0),
    )


def team_to_dict(team: TeamGame) -> dict:
    return {
        "name": team.name,
        "errors": team.errors,
        "color": team.color,
        "team_id": team.team_id,
        # Entrada de cada columna del scorecard (más de 9 si el orden dio la vuelta).
        "columns": list(team.columns),
        "lineup": [[batter_to_dict(b) for b in slot] for slot in team.lineup],
        # Abridor y relevistas (lo que recibieron se calcula del scorecard).
        "pitchers": [pitcher_to_dict(p) for p in team.pitchers],
    }


def team_from_dict(data: dict, default_name: str) -> TeamGame:
    # El nombre queda como se guardó (se capitaliza al salir del campo).
    team = TeamGame(name=str(data.get("name", default_name)), errors=int(data.get("errors", 0)),
                    color=str(data.get("color", "")), team_id=_opt_int(data.get("team_id")))
    lineup = [[batter_from_dict(b) for b in slot] for slot in data.get("lineup", [])]
    columns = _columns_from(data.get("columns"))
    if columns is not None:
        team.columns = columns
    # Partidos de antes de los lanzadores: solo el abridor, en blanco.
    pitchers = [pitcher_from_dict(p) for p in data.get("pitchers") or []]
    if pitchers:
        team.pitchers = pitchers
    # Cada turno necesita al menos su titular.
    for i, slot in enumerate(lineup[: len(team.lineup)]):
        if slot:
            team.lineup[i] = slot
    return team


def _columns_from(value) -> list[int] | None:
    """Columnas guardadas si son válidas (las entradas 1..9 en orden, cada una
    una o más veces, y los extra innings que haya); None = las de omisión (partidos de antes: una por entrada)."""
    try:
        columns = [int(c) for c in value]
    except (TypeError, ValueError):
        return None
    last = max(columns, default=0)
    if (not INNINGS <= last <= MAX_INNINGS or sorted(set(columns)) != list(range(1, last + 1))
            or columns != sorted(columns)):
        return None
    return columns


# ------------------------------------------------------------------ partido
@dataclass
class CurrentCell:
    """Casilla activa: turno, índice dentro del turno (0 = titular) y entrada."""

    slot: int
    sub: int
    inning: int

    def resolve(self, team: TeamGame) -> tuple[Batter, int] | None:
        try:
            return team.lineup[self.slot][self.sub], self.inning
        except IndexError:
            return None


@dataclass
class SavedGame:
    away: TeamGame = field(default_factory=lambda: TeamGame(name="VISITANTE"))
    home: TeamGame = field(default_factory=lambda: TeamGame(name="LOCAL"))
    current: dict[str, CurrentCell | None] = field(
        default_factory=lambda: {"away": None, "home": None}
    )
    tab: int = 0
    # Partido y torneo de eljuegoperfecto.com (None = partido capturado a mano).
    game_id: int | None = None
    tournament_id: int | None = None
    # Idioma de las etiquetas y de la nomenclatura ("es" / "en").
    language: str = "es"
    # Botón Terminar: True = terminado, False = se reanudó (falta avisar al
    # sitio), None = no se ha tocado (el sitio decide el estado).
    finished: bool | None = None


def current_cell(team: TeamGame, batter: Batter | None, inning: int) -> CurrentCell | None:
    if batter is None:
        return None
    for slot_idx, slot in enumerate(team.lineup):
        for sub_idx, b in enumerate(slot):
            if b is batter:
                return CurrentCell(slot_idx, sub_idx, inning)
    return None


def game_to_dict(game: SavedGame) -> dict:
    return {
        "version": FORMAT_VERSION,
        "tab": game.tab,
        "game_id": game.game_id,
        "tournament_id": game.tournament_id,
        "language": game.language,
        "finished": game.finished,
        "away": team_to_dict(game.away),
        "home": team_to_dict(game.home),
        "current": {
            key: None if cell is None else {"slot": cell.slot, "sub": cell.sub, "inning": cell.inning}
            for key, cell in game.current.items()
        },
    }


def game_from_dict(data: dict) -> SavedGame:
    current = {}
    for key in ("away", "home"):
        cell = (data.get("current") or {}).get(key)
        current[key] = (
            CurrentCell(int(cell["slot"]), int(cell["sub"]), int(cell["inning"])) if cell else None
        )
    return SavedGame(
        away=team_from_dict(data.get("away", {}), "VISITANTE"),
        home=team_from_dict(data.get("home", {}), "LOCAL"),
        current=current,
        tab=int(data.get("tab", 0)),
        game_id=_opt_int(data.get("game_id")),
        tournament_id=_opt_int(data.get("tournament_id")),
        language=data.get("language") if data.get("language") in ("es", "en") else "es",
        finished=data.get("finished") if isinstance(data.get("finished"), bool) else None,
    )


def migrate_old_data_dir() -> None:
    """La app se llamaba «Perfect Box Score»: la carpeta de datos pasa de
    ``PerfectBoxScore`` a ``PerfectBoxscore`` sin perder el partido guardado.

    En Windows y macOS las mayúsculas no distinguen carpetas: es la misma, así
    que solo se corrige el nombre. En Linux se mueve la carpeta (o el partido,
    si la nueva ya existe sin él)."""
    new = user_data_dir()
    root = new.parent
    try:
        names = set(os.listdir(root))
    except OSError:
        return
    for old_name in OLD_APP_DIR_NAMES:
        if old_name not in names or old_name == new.name:
            continue
        old = root / old_name
        try:
            if new.name not in names and new.exists():
                # Misma carpeta (sistema sin distinción de mayúsculas): renombrar en 2 pasos.
                tmp = root / f"{new.name}.renombrando"
                old.rename(tmp)
                tmp.rename(new)
            elif not new.exists():
                old.rename(new)
            elif (old / FILE_NAME).exists() and not (new / FILE_NAME).exists():
                shutil.move(str(old / FILE_NAME), str(new / FILE_NAME))
        except OSError:
            pass  # se queda como estaba; se intenta otra vez al abrir
        return


class GameStorage:
    """Lee y escribe el partido en un archivo JSON."""

    def __init__(self, path: Path | str | None = None):
        if path:
            self.path = Path(path)
        else:
            self.path = default_path()
            migrate_old_data_dir()
            self._migrate_legacy()

    def _migrate_legacy(self) -> None:
        """Fuera del modo portable, mueve a la carpeta del usuario un partido que
        haya quedado guardado junto a la aplicación (versión anterior)."""
        if is_portable():
            return
        legacy = app_dir() / FILE_NAME
        if self.path.exists() or not legacy.exists() or legacy.resolve() == self.path.resolve():
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(legacy), str(self.path))
        except OSError:
            pass  # se queda donde estaba; el partido empieza en blanco

    def load(self) -> SavedGame | None:
        """Partido guardado, o None si no hay archivo o está dañado."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return game_from_dict(data)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            # Archivo dañado: se conserva una copia y se empieza de cero.
            try:
                self.path.replace(self.path.with_suffix(".danado.json"))
            except OSError:
                pass
            return None

    def save(self, game: SavedGame) -> None:
        """Escritura atómica: primero a un temporal y luego se reemplaza."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(game_to_dict(game), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
