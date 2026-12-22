"""Conversión del scorecard entre The Perfect Boxscore y eljuegoperfecto.com.

En el servidor cada equipo es una lista de renglones (``batting_order`` 1..n,
los cambios cuentan) con ``is_substitute``; en la app, 9 turnos con su titular
y sus sustitutos. El corredor emergente y el otro out del DP se refieren a un
renglón en el servidor y a un turno / sustituto en la app.
"""
from __future__ import annotations

import re

from boxscore.ejp_api import SERVER_RESULTS, GameDetail, GameSide
from boxscore.models import (
    HITS,
    INNINGS,
    MAX_INNINGS,
    ON_BASE,
    OTHER,
    OUTS,
    Batter,
    Pitcher,
    PlateAppearance,
    TeamGame,
)
from boxscore.scorecard import batter_line, compute_innings, last_played_inning, pitching_lines
from boxscore.widgets.uppercase import cap_name

KNOWN_RESULTS = set(HITS) | set(ON_BASE) | set(OUTS) | set(OTHER)
APP_TO_SERVER = {app: server for server, app in SERVER_RESULTS.items()}
PLACEHOLDER_MAX = 40  # game_batting_lines.placeholder
# La web guarda la anotación con la letra de la jugada ("F8", "L5", "E6", "FC6",
# "SF9", "SH1-3"); la app guarda sólo el fildeo ("8") y pone la letra al mostrarla.
NOTATION_PREFIX = {"FO": "F", "LO": "L", "SF": "SF", "FC": "FC", "ROE": "E", "SH": "SH"}
# Nombres provisionales que pone el sistema a un renglón sin jugador: en la app
# el turno queda sin nombre (se ve "Bateador N" en gris).
AUTO_PLACEHOLDER = re.compile(r"(Bateador|Cambio) \d+(-\d+)?")
# Lo mismo para los lanzadores sin jugador (la app muestra "Relevista N (provisional)").
AUTO_PITCHER = re.compile(r"Abridor|Relevista \d+")
# Posiciones que acepta el servidor (BoxscoreController::POSITIONS).
SERVER_POSITIONS = {"P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH", "PH", "PR"}


def notation_to_server(result: str, notation: str) -> str:
    prefix = NOTATION_PREFIX.get(result)
    if notation and prefix and not notation.startswith(prefix):
        return prefix + notation
    return notation


def notation_from_server(result: str, notation: str) -> str:
    prefix = NOTATION_PREFIX.get(result)
    if prefix and notation.startswith(prefix) and notation[len(prefix):][:1].isdigit():
        return notation[len(prefix):]
    return notation


# ------------------------------------------------------- servidor -> app
def game_innings(detail: GameDetail) -> int:
    """Entradas con las que se abre el partido: 9, o más si hay extra innings."""
    played = [p.inning for side in (detail.away, detail.home) for line in side.batting
              for p in line.plays]
    return min(max(INNINGS, detail.info.innings or 0, *played), MAX_INNINGS)


def game_team(side: GameSide, errors: int | None = None, innings: int = INNINGS) -> TeamGame:
    """Equipo del partido del servidor con su lineup (titulares por turno al
    bat y sus sustitutos) y las jugadas ya capturadas; los turnos sin dato
    quedan vacíos."""
    team = TeamGame(name=side.team.name, team_id=side.team.id, errors=errors or 0)
    where: dict[int, tuple[int, int]] = {}  # renglón del servidor -> (turno, sustituto)
    placed: list[tuple[Batter, list]] = []
    for line in side.batting:
        order = line.batting_order
        if order is None or not 1 <= order <= len(team.lineup):
            continue
        name = line.name
        if line.player_id is None and AUTO_PLACEHOLDER.fullmatch(name.strip()):
            name = ""
        batter = Batter(name=name, position=line.position, player_id=line.player_id,
                        entered_inning=line.entered_inning if line.sub_order else None)
        slot = team.lineup[order - 1]
        if line.sub_order == 0 and not slot[0].name and slot[0].player_id is None:
            slot[0] = batter
            index = 0
        else:
            slot.append(batter)
            index = len(slot) - 1
        if line.row is not None:
            where[line.row] = (order - 1, index)
        placed.append((batter, line.plays))

    # Vuelta al orden: el que bateó dos veces en la entrada ocupa dos columnas.
    rounds: dict[int, int] = {}
    for _, plays in placed:
        per_inning: dict[int, int] = {}
        for info in plays:
            if info.result in KNOWN_RESULTS and 1 <= info.inning <= innings:
                per_inning[info.inning] = per_inning.get(info.inning, 0) + 1
        for inning, n in per_inning.items():
            rounds[inning] = max(rounds.get(inning, 1), n)
    team.columns = [i for i in range(1, innings + 1) for _ in range(rounds.get(i, 1))]
    for batter, _ in placed:
        if batter.entered_inning is not None:
            batter.entered_inning = team.first_column(batter.entered_inning)

    # Corredores puestos out en el turno de otro bateador: (jugada, turno, entrada, renglón del bateador)
    outs_during: list[tuple[PlateAppearance, int, int, int]] = []
    for batter, plays in placed:
        slot_idx = next(i for i, s in enumerate(team.lineup) if any(b is batter for b in s))
        seen: dict[int, int] = {}  # entrada -> turnos ya puestos
        for info in plays:
            if info.result not in KNOWN_RESULTS or not 1 <= info.inning <= innings:
                continue
            turn = seen.get(info.inning, 0)
            seen[info.inning] = turn + 1
            column = team.first_column(info.inning) + turn
            picked_off = info.out_on_base and info.out_type == "PK"
            play = PlateAppearance(
                result=info.result, notation=notation_from_server(info.result, info.notation),
                rbi=info.rbi,
                reached=4 if info.scored else min(info.bases, 4),
                out_on_base=info.out_on_base, picked_off=picked_off,
                pickoff_notation=info.out_notation if picked_off else "",
                tag_out_notation=(info.out_notation if info.out_on_base and info.out_type == "PC"
                                  else ""),
                stolen_bases=set(info.stolen_bases), dp_notation=info.dp_notation)
            if info.result == "DP" and info.dp_runner_order in where:
                play.dp_runner = where[info.dp_runner_order][0]
            runner = where.get(info.runner_order) if info.runner_order else None
            if runner is not None and runner[0] == slot_idx and runner[1] > 0:
                play.pinch_runner, play.pinch_base = runner[1], info.runner_base
                play.fix_pinch_runner()
            batter.plays[column] = play
            if info.out_on_base and info.out_during_order:
                outs_during.append((play, slot_idx, info.inning, info.out_during_order))

    # Corredor forzado en una bola ocupada: en la web es un out en base "en el turno de"
    # quien bateó el FC; en la app es el corredor indicado en el FC (su out cuenta ahí).
    for play, runner_slot, inning, order in outs_during:
        if order not in where:
            continue
        fc_slot, fc_sub = where[order]
        fc_batter = team.lineup[fc_slot][fc_sub]
        fc = next((p for c, p in sorted(fc_batter.plays.items())
                   if team.inning_of(c) == inning and p.result == "FC" and p.dp_runner is None), None)
        if fc is not None and fc_slot != runner_slot:
            fc.dp_runner = runner_slot
            play.out_on_base = False
            play.picked_off = False
            play.pickoff_notation = play.tag_out_notation = ""

    pitchers = [Pitcher(name="" if p.player_id is None and AUTO_PITCHER.fullmatch(p.name.strip())
                        else p.name,
                        player_id=p.player_id,
                        entered_inning=p.entered_inning if index else None,
                        entered_outs=min(max(p.entered_outs, 0), 2) if index else 0,
                        er=p.er, pitches=p.pitches, balks=p.balks)
                for index, p in enumerate(side.pitching)]
    if pitchers:
        team.pitchers = pitchers
    return team


# ------------------------------------------------------- app -> servidor
def _has_data(batter: Batter) -> bool:
    return bool(batter.name.strip() or batter.player_id is not None
                or any(p.is_set for p in batter.plays.values()))


def team_rows(team: TeamGame) -> list[tuple[int, int, Batter]]:
    """Renglones que se mandan al servidor: (turno, sustituto, bateador).

    Los turnos van hasta el último con datos (un titular vacío antes de ese
    turno va como provisional, para no recorrer el orden); los sustitutos,
    sólo si tienen datos."""
    last = max((i for i, slot in enumerate(team.lineup) if any(_has_data(b) for b in slot)),
               default=-1)
    rows = []
    for slot_idx, slot in enumerate(team.lineup[: last + 1]):
        rows.append((slot_idx, 0, slot[0]))
        rows += [(slot_idx, i, b) for i, b in enumerate(slot[1:], start=1) if _has_data(b)]
    return rows


def _placeholder(batter: Batter, slot: int, sub: int) -> str:
    name = cap_name(batter.name).strip()
    if name:
        return name[:PLACEHOLDER_MAX]
    return f"Bateador {slot + 1}" if sub == 0 else f"Cambio {slot + 1}-{sub}"


def _entered_inning(team: TeamGame, batter: Batter) -> int | None:
    """Entrada del cambio; si no se indicó y ya tiene jugadas, la de la primera
    (el servidor la pide para un sustituto con turnos). En la app se guarda
    por columna; al servidor va la entrada."""
    if batter.entered_inning is not None:
        return team.inning_of(batter.entered_inning)
    columns = [i for i, p in batter.plays.items() if p.is_set]
    return team.inning_of(min(columns)) if columns else None


def _dp_runner_play(team: TeamGame, states: list, runner_slot: int,
                    column: int) -> PlateAppearance | None:
    """Jugada del corredor que fue el otro out del DP de esa columna (en una
    vuelta al orden puede venir de la columna anterior)."""
    inning = team.inning_of(column)
    for st in reversed(states[:column]):
        if st.inning != inning:
            break
        if runner_slot in st.batted:
            return team.active_batter(runner_slot, st.column).plays.get(st.column)
    return None


def team_batting(team: TeamGame, team_id: int) -> list[dict]:
    """Lineup y jugadas de un equipo en el formato del servidor."""
    rows = team_rows(team)
    row_of = {id(b): n for n, (_, _, b) in enumerate(rows, start=1)}
    states = compute_innings(team)
    # Corredores forzados en una bola ocupada: van como out en base en el turno del bateador del FC
    fc_outs: dict[int, int | None] = {}
    for slot_idx, _, batter in rows:
        for column, play in batter.plays.items():
            if play.result == "FC" and play.dp_runner is not None and column <= team.n_columns \
                    and team.active_batter(slot_idx, column) is batter:
                runner_play = _dp_runner_play(team, states, play.dp_runner, column)
                if runner_play is not None and runner_play.dp_out:
                    fc_outs[id(runner_play)] = row_of.get(id(batter))
    lines = []
    for slot_idx, sub_idx, batter in rows:
        appearances = []
        for column, play in sorted(batter.plays.items()):
            inning = team.inning_of(column)  # vuelta al orden: dos columnas, misma entrada
            if not play.is_set or column > team.n_columns:
                continue
            out_type = ("PK" if play.picked_off else "PC" if play.tag_out_notation else None) \
                if play.out_on_base else None
            appearance = {
                "inning": inning,
                "result": APP_TO_SERVER.get(play.result, play.result),
                "notation": notation_to_server(play.result, play.notation) or None,
                "rbi": max(play.rbi, 1) if play.result == "HR" else play.rbi,
                "bases": play.reached,
                "scored": play.reached == 4 and not play.out_on_base,
                "out_on_base": play.out_on_base,
                "out_type": out_type,
                "out_notation": (play.pickoff_notation if play.picked_off
                                 else play.tag_out_notation) or None,
                "stolen_bases": sorted(play.stolen_bases),
                "dp_notation": play.dp_notation or None,
                "dp_runner_order": None,
                "runner_order": None,
                "runner_base": None,
                "out_during_order": None,
            }
            if id(play) in fc_outs:
                appearance.update(out_on_base=True, scored=False, out_type=None, out_notation=None,
                                  out_during_order=fc_outs[id(play)])
            if play.result == "DP" and play.dp_runner is not None \
                    and 0 <= play.dp_runner < len(team.lineup):
                runner_play = _dp_runner_play(team, states, play.dp_runner, column)
                runner = next((b for b in team.lineup[play.dp_runner]
                               if any(p is runner_play for p in b.plays.values())),
                              team.active_batter(play.dp_runner, column))
                pinch = team.pinch_runner_of(play.dp_runner, runner_play) if runner_play else None
                appearance["dp_runner_order"] = row_of.get(id(pinch or runner))
            pinch = team.pinch_runner_of(slot_idx, play)
            if pinch is not None and id(pinch) in row_of:
                appearance["runner_order"] = row_of[id(pinch)]
                appearance["runner_base"] = play.pinch_base
            appearances.append(appearance)
        line = {
            "team_id": team_id,
            "player_id": batter.player_id,
            "placeholder": None if batter.player_id is not None
            else _placeholder(batter, slot_idx, sub_idx),
            "position": batter.position if batter.position in SERVER_POSITIONS else None,
            "is_substitute": sub_idx > 0,
            "entered_inning": _entered_inning(team, batter) if sub_idx > 0 else None,
            "lob": batter_line(batter, states, team).lob,
            "plate_appearances": appearances,
        }
        lines.append(line)
    return lines


def _blank_pitcher(p: Pitcher) -> bool:
    return (not p.name.strip() and p.player_id is None and p.er is None
            and not p.pitches and not p.balks)


def team_pitching(team: TeamGame, opponent: TeamGame, team_id: int) -> list[dict]:
    """Lanzadores del equipo en el formato del servidor (abridor primero). Lo
    que recibieron sale de los turnos de ``opponent``; sin nada capturado, []."""
    if all(_blank_pitcher(p) for p in team.pitchers):
        return []
    lines = pitching_lines(team.pitchers, opponent)
    rows = []
    for index, (pitcher, line) in enumerate(zip(team.pitchers, lines)):
        name = cap_name(pitcher.name).strip()
        rows.append({
            "team_id": team_id,
            "player_id": pitcher.player_id,
            "placeholder": None if pitcher.player_id is not None
            else (name or ("Abridor" if index == 0 else f"Relevista {index}"))[:PLACEHOLDER_MAX],
            "entered_inning": (pitcher.entered_inning or 1) if index else None,
            "entered_outs": pitcher.entered_outs if index else None,
            "outs": line.outs, "h": line.h, "singles": line.singles, "doubles": line.doubles,
            "triples": line.triples, "hr": line.hr, "r": line.r, "so": line.k,
            "bb": line.bb, "hbp": line.hbp,
            "er": pitcher.er,
            "pitches": pitcher.pitches,
            "balks": pitcher.balks,
        })
    return rows


def lineup_problems(*teams: TeamGame) -> list[str]:
    """Lo que el servidor rechazaría del lineup: el mismo jugador del roster en
    dos renglones del equipo (todo el envío se rechaza)."""
    problems = []
    for team in teams:
        seen: dict[int, list[int]] = {}
        names: dict[int, str] = {}
        for slot_idx, _sub, batter in team_rows(team):
            if batter.player_id is not None:
                seen.setdefault(batter.player_id, []).append(slot_idx + 1)
                names.setdefault(batter.player_id, cap_name(batter.name).strip() or "Un jugador")
        for player_id, slots in seen.items():
            if len(slots) > 1:
                turns = " y ".join(str(s) for s in slots)
                problems.append(f"{names[player_id]} está {len(slots)} veces en el lineup de "
                                f"{team.name} (turnos {turns}).")
        pitchers: dict[int, int] = {}
        for p in team.pitchers:
            if p.player_id is not None:
                pitchers[p.player_id] = pitchers.get(p.player_id, 0) + 1
                if pitchers[p.player_id] == 2:
                    who = cap_name(p.name).strip() or "Un lanzador"
                    problems.append(f"{who} está más de una vez entre los lanzadores de {team.name}.")
    return problems


def scorecard_payload(away: TeamGame, home: TeamGame, finished: bool | None = None) -> dict:
    """Cuerpo de ``PUT /api/boxscore/games/{id}``.

    El servidor recalcula R, H y la línea por entrada a partir de las jugadas
    (como en la captura Scorecard de la web); los totales van porque los pide
    su validación. ``finished`` (botón Terminar): True = Final con las entradas
    jugadas; False = se reanudó; None = no se manda (el sitio decide el estado)."""
    if away.team_id is None or home.team_id is None:
        raise ValueError("El partido no está ligado a eljuegoperfecto.com")
    played = last_played_inning(away, home) if finished else 0
    payload: dict = {"innings": played or away.innings}
    if finished is not None:
        payload["finished"] = finished
    for key, team in (("away", away), ("home", home)):
        states = compute_innings(team)
        payload[f"{key}_score"] = sum(st.runs for st in states)
        payload[f"{key}_hits"] = sum(st.hits for st in states)
        payload[f"{key}_errors"] = team.errors
        payload[f"{key}_lob"] = sum(st.lob for st in states)
    payload["batting"] = team_batting(away, away.team_id) + team_batting(home, home.team_id)
    # Lanzadores: el servidor reemplaza los de los dos equipos cuando llega la
    # llave; sin nada capturado no se manda (se conservan los del sitio).
    pitching = team_pitching(away, home, away.team_id) + team_pitching(home, away, home.team_id)
    if pitching:
        payload["pitching"] = pitching
    return payload
