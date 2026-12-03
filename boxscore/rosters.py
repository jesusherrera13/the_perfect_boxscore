"""Rosters de los equipos guardados en la computadora (``rosters.json``).

Se llenan al consultar torneos y partidos de eljuegoperfecto.com y quedan
disponibles aunque no haya sesión ni internet, para escoger jugadores desde el
scorecard. Se guardan junto al partido (misma carpeta que ``partido.json``).
"""
from __future__ import annotations

import json
from pathlib import Path

from boxscore.ejp_api import RosterPlayer
from boxscore.storage import default_path

FILE_NAME = "rosters.json"


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


class RosterStore:
    """Equipo (id del servidor) -> nombre y jugadores."""

    def __init__(self, path: Path | str | None = None, persist: bool = True):
        """``persist=False``: solo en memoria (pruebas, app sin persistencia)."""
        self.path = Path(path) if path else default_path().with_name(FILE_NAME)
        self.persist = persist
        self.teams: dict[int, dict] = {}
        if persist:
            self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for team_id, team in (data.get("teams") or {}).items():
                self.teams[int(team_id)] = {
                    "name": str(team.get("name", "")),
                    "players": [RosterPlayer.from_dict(p) for p in team.get("players", [])],
                }
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.teams = {}  # sin archivo (o dañado): se vuelve a llenar al consultar

    def save(self) -> None:
        if not self.persist:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"teams": {str(tid): {"name": t["name"],
                                     "players": [p.to_dict() for p in t["players"]]}
                          for tid, t in sorted(self.teams.items())}}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def update(self, team_id: int, name: str, players: list[RosterPlayer]) -> None:
        """Reemplaza el roster del equipo (no guarda: llamar ``save``)."""
        self.teams[int(team_id)] = {"name": name, "players": list(players)}

    def players(self, team_id: int | None = None, team_name: str = "") -> list[RosterPlayer]:
        """Roster por id del equipo; si no hay id, por nombre (sin mayúsculas)."""
        if team_id is not None and team_id in self.teams:
            return list(self.teams[team_id]["players"])
        wanted = _key(team_name)
        if wanted:
            for team in self.teams.values():
                if _key(team["name"]) == wanted:
                    return list(team["players"])
        return []
