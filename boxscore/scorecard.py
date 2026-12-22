"""Lógica del scorecard: orden al bat por entrada, outs, cierre de entrada y estadísticas.

Reglas:
- La entrada 1 la abre el turno 1. Cada entrada siguiente la abre el turno que
  sigue al bateador que hizo el 3er out.
- Dentro de la entrada se batea en orden; al llegar a 3 outs la entrada se
  cierra: las casillas de los turnos que no batearon se deshabilitan y la del
  siguiente bateador se marca con "→ Nª" (abre la entrada siguiente).
- Outs: los de la jugada del bateador (1; en un DP, +1 si se indica el corredor
  que fue el otro out; en una bola ocupada, +1 por el corredor forzado que se
  indique) + 1 por cada "out en base".
- LOB: corredores que siguen en base al cerrarse la entrada.
- Corredor emergente: la jugada del bateador guarda quién corrió por él y en
  qué base entró. El bateador conserva PA/AB/H/RBI y los robos hasta esa base;
  el corredor se lleva lo que pasó después (R, SB, PK, LOB) sin turno al bat.
  La carrera de la entrada es la misma (una sola jugada).
- Lanzadores: lo que recibió cada uno sale de los turnos del equipo contrario.
  El turno es del lanzador que estaba en la loma cuando llegó el bateador
  (entrada y outs de entonces): el abridor o el último relevista que ya había
  entrado. La carrera es del que permitió que el corredor se embasara.
- Vuelta al orden: si en una entrada batean los 9 sin llegar a 3 outs, la
  entrada sigue en otra columna (``TeamGame.columns``) con el mismo turno que la
  abrió; outs y corredores en base pasan de una columna a la otra. Por eso las
  casillas, ``InningState`` y las funciones de abajo van por columna (el
  parámetro ``inning`` es la columna); ``InningState.inning`` es la entrada.
- Extra innings: con las 9 entradas cerradas y empate se agregan de una en una
  (``TeamGame.add_inning``), en los dos equipos a la vez.
- Partido terminado antes (botón Terminar): vale hasta la última entrada con
  jugadas; las que faltan se bloquean (``mark_finished``).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from boxscore.models import (
    LINEUP_SIZE,
    MAX_INNINGS,
    NOT_AT_BAT,
    STRIKEOUTS,
    WALKS,
    Batter,
    BatterLine,
    PITCHER_COUNTING,
    RUNNER_OUT_RESULTS,
    PlateAppearance,
    Pitcher,
    PitcherLine,
    TeamGame,
)


@dataclass
class InningState:
    inning: int                      # entrada (en una vuelta al orden, dos columnas la comparten)
    leadoff: int | None              # turno que abre la entrada (None = aún no se sabe)
    batted: list[int] = field(default_factory=list)  # turnos que batearon, en orden
    outs: int = 0
    complete: bool = False           # ya hubo 3 outs
    third_out_slot: int | None = None
    next_to_bat: int | None = None   # siguiente turno pendiente de capturar
    runs: int = 0
    hits: int = 0
    lob: int = 0
    started: bool = False            # hay al menos una jugada capturada
    # Corredores puestos out en un doble play: turno -> número de out (1-3).
    dp_outs: dict[int, int] = field(default_factory=dict)
    column: int = 0                  # columna del scorecard (0 = la misma que la entrada)
    # El juego terminó sin esta media entrada: baja de la 9ª cuando el local ya
    # va ganando al cerrar el visitante la alta (la marca ``mark_game_over``).
    not_needed: bool = False
    # Partido terminado con el botón Terminar (la marca ``mark_finished``).
    game_over: bool = False
    unplayed: bool = False           # entrada que ya no se jugó

    def __post_init__(self) -> None:
        if not self.column:
            self.column = self.inning

    @property
    def blocked(self) -> bool:
        """No se juega: ya no se puede capturar en ella."""
        return self.not_needed or self.unplayed

    @property
    def full(self) -> bool:
        """Batearon los 9 en la columna sin el 3er out: la entrada sigue en la
        columna siguiente (vuelta al orden)."""
        return (self.leadoff is not None and len(self.batted) == LINEUP_SIZE
                and self.third_out_slot is None)

    @property
    def closes(self) -> bool:
        """En esta columna se hizo el 3er out de la entrada."""
        return self.third_out_slot is not None

    @property
    def next_leadoff(self) -> int | None:
        if self.third_out_slot is None:
            return None
        return (self.third_out_slot + 1) % LINEUP_SIZE

    def outs_before(self, slot: int) -> int:
        """Outs que había cuando llegó al bat ese turno."""
        return self._outs_before.get(slot, self.outs)

    _outs_before: dict[int, int] = field(default_factory=dict, repr=False)


def _slot_play(team: TeamGame, slot: int, inning: int) -> PlateAppearance | None:
    play = team.active_batter(slot, inning).plays.get(inning)
    return play if play is not None and play.is_set else None


def _inning_states(states: list[InningState], column: int) -> list[InningState]:
    """Columnas anteriores a ``column`` de la misma entrada (vuelta al orden)."""
    inning = states[column - 1].inning
    return [st for st in states[: column - 1] if st.inning == inning]


def inning_sequence(team: TeamGame, states: list[InningState], slot: int,
                    column: int) -> list[tuple[int, int, PlateAppearance]]:
    """Jugadas de la entrada antes de que le tocara batear a ``slot`` en esa
    columna, en orden: (columna, turno, jugada). Incluye las de las columnas
    anteriores de la misma entrada (vuelta al orden)."""
    seq = []
    for st in _inning_states(states, column):
        seq += [(st.column, s, _slot_play(team, s, st.column)) for s in st.batted]
    leadoff = states[column - 1].leadoff
    if leadoff is not None:
        for k in range(LINEUP_SIZE):
            s = (leadoff + k) % LINEUP_SIZE
            if s == slot:
                break
            seq.append((column, s, _slot_play(team, s, column)))
    return [(c, s, p) for c, s, p in seq if p is not None]


def compute_innings(team: TeamGame) -> list[InningState]:
    """Estado de cada columna del scorecard (índice 0 = columna 1). Sin vuelta
    al orden hay una columna por entrada."""
    states: list[InningState] = []
    leadoff: int | None = 0
    for column in range(1, team.n_columns + 1):
        inning = team.inning_of(column)
        prev = states[-1] if states else None
        earlier = [st for st in states if st.inning == inning]
        if earlier:
            # La entrada sigue: la abre otra vez el mismo turno, con los mismos outs.
            state = InningState(inning=inning, leadoff=prev.leadoff if prev.full else None,
                                column=column, outs=prev.outs)
        else:
            state = InningState(inning=inning, leadoff=leadoff, column=column)
        plays = [
            b.plays[column] for b in team.batters()
            if column in b.plays and b.plays[column].is_set
        ]
        state.started = bool(plays)
        for p in plays:
            p.dp_out = False  # se vuelve a marcar abajo, siguiendo el orden al bat
            p.dp_out_in = "DP"

        if state.leadoff is not None:
            for k in range(LINEUP_SIZE):
                slot = (state.leadoff + k) % LINEUP_SIZE
                state._outs_before[slot] = state.outs
                play = _slot_play(team, slot, column)
                if play is None:
                    state.next_to_bat = slot
                    break
                if play.result in RUNNER_OUT_RESULTS and play.dp_runner is not None:
                    # El corredor: su última jugada de la entrada antes de este turno.
                    owner = next((st for st in [state, *reversed(earlier)]
                                  if play.dp_runner in st.batted), None)
                    runner = (_slot_play(team, play.dp_runner, owner.column)
                              if owner is not None else None)
                    if runner is not None and runner.on_base:
                        runner.dp_out = True
                        runner.dp_out_in = play.result
                        state.outs += 1  # el out del corredor (antes que el del bateador)
                        owner.dp_outs[play.dp_runner] = min(state.outs, 3)
                state.batted.append(slot)
                state.outs += play.outs
                if state.outs >= 3:
                    state.outs = 3
                    state.complete = True
                    state.third_out_slot = slot
                    break
            if state.complete:
                for st in earlier:
                    st.complete = True  # la entrada cerró en esta columna
                state.lob = sum(
                    p.on_base for st in [*earlier, state] for s in st.batted
                    if (p := _slot_play(team, s, st.column)) is not None
                )
        state.runs = sum(p.scored for p in plays)
        state.hits = sum(p.is_hit for p in plays)
        states.append(state)
        leadoff = state.next_leadoff
    return states


def _last_inning(states: list[InningState]) -> int:
    """Última entrada del scorecard (9, o más con extra innings)."""
    return states[-1].inning


def runs_by_inning(states: list[InningState]) -> list[int | None]:
    """Carreras por entrada (suma sus columnas); None = la entrada no empezó."""
    runs: list[int | None] = [None] * _last_inning(states)
    for st in states:
        if st.started:
            runs[st.inning - 1] = (runs[st.inning - 1] or 0) + st.runs
    return runs


def home_wins_without_batting(away_states: list[InningState],
                              home_states: list[InningState],
                              final: int | None = None) -> bool:
    """El visitante ya cerró la alta de la última entrada, el local va ganando
    con sus carreras de las anteriores y aún no captura nada en la baja: el
    juego terminó y el local no necesita batear. ``final``: última entrada
    jugada de un partido terminado antes (None = las del scorecard)."""
    last = final or _last_inning(home_states)
    if not all(st.complete for st in away_states if st.inning <= last):
        return False
    if any(st.started for st in home_states if st.inning == last):
        return False
    away = sum(st.runs for st in away_states)
    home = sum(st.runs for st in home_states if st.inning < last)
    return home > away


def mark_game_over(away_states: list[InningState], home_states: list[InningState],
                   final: int | None = None) -> bool:
    """Marca la baja de la última entrada como no necesaria (``not_needed``) si
    el local ganó sin batearla. Regresa True si la marcó."""
    skip = home_wins_without_batting(away_states, home_states, final)
    last = final or _last_inning(home_states)
    for st in home_states:
        st.not_needed = skip and st.inning == last
    return skip


def last_played_inning(*teams: TeamGame) -> int:
    """Última entrada con jugadas de cualquiera de los equipos (0 = ninguna)."""
    return max((team.inning_of(c) for team in teams for b in team.batters()
                for c, p in b.plays.items() if p.is_set and c <= team.n_columns), default=0)


def mark_finished(states: list[InningState], final: int) -> None:
    """Partido terminado con ``final`` entradas jugadas: ya no hay turno
    pendiente y lo que no se jugó se bloquea."""
    for st in states:
        st.game_over = True
        st.unplayed = not st.not_needed and (
            st.inning > final or (st.inning == final and not st.started))


def extra_inning_problem(away_states: list[InningState],
                         home_states: list[InningState]) -> tuple[str, int]:
    """Por qué no se puede agregar un extra inning: ("" = sí se puede,
    entradas del partido). Tienen que estar cerradas todas las entradas de los
    dos equipos y el marcador empatado."""
    last = _last_inning(away_states)
    if last >= MAX_INNINGS:
        return "El partido ya tiene el máximo de {n} entradas.", last
    if not all(st.complete for st in [*away_states, *home_states]):
        return "Primero captura completas las {n} entradas de los dos equipos.", last
    if sum(st.runs for st in away_states) != sum(st.runs for st in home_states):
        return "Sólo hay extra innings si el marcador está empatado.", last
    return "", last


def inning_texts(states: list[InningState], blank: str = "") -> list[str]:
    """Texto de cada entrada en el marcador: carreras, ``blank`` si no
    empezó o "X" si el local ganó sin batear la baja de la 9ª."""
    texts = [blank if r is None else str(r) for r in runs_by_inning(states)]
    for st in states:
        if st.not_needed:
            texts[st.inning - 1] = "X"
    return texts


def missing_continuation(states: list[InningState]) -> int | None:
    """Columna en la que batearon los 9 sin 3 outs y que no tiene después
    otra columna de la misma entrada (hay que agregarla)."""
    for i, st in enumerate(states):
        if st.full and not st.complete and (
                i + 1 == len(states) or states[i + 1].inning != st.inning):
            return st.column
    return None


def unused_continuations(team: TeamGame, states: list[InningState]) -> list[int]:
    """Columnas de continuación sin jugadas que ya no hacen falta (la columna
    anterior no se llenó), de la última a la primera."""
    unused = []
    for st in states:
        if not team.is_continuation(st.column) or st.started:
            continue
        if not states[st.column - 2].full or states[st.column - 2].complete:
            unused.append(st.column)
    return sorted(unused, reverse=True)


# ------------------------------------------------------------------ casillas
CELL_EMPTY = "empty"          # se puede capturar
CELL_PLAYED = "played"        # tiene jugada
CELL_INACTIVE = "inactive"    # el jugador no estaba en el juego esa entrada
CELL_SKIPPED = "skipped"      # la entrada se cerró antes de su turno
CELL_NEXT_INNING = "next"     # se cerró la entrada: él abre la siguiente (→ Nª)
CELL_PINCH_RUN = "pinch_run"  # entró de corredor emergente (sin turno al bat)
CELL_NOT_NEEDED = "not_needed"  # el local ganó sin batear la baja de la 9ª


def pinch_run_play(team: TeamGame, batter: Batter, slot: int,
                   inning: int) -> PlateAppearance | None:
    """Jugada del bateador por el que ``batter`` corrió de emergente en esa entrada."""
    play = team.active_batter(slot, inning).plays.get(inning)
    if play is not None and play.is_set and team.pinch_runner_of(slot, play) is batter:
        return play
    return None


def cell_state(team: TeamGame, states: list[InningState], batter: Batter, slot: int,
               inning: int) -> str:
    if team.active_batter(slot, inning) is not batter:
        if pinch_run_play(team, batter, slot, inning) is not None:
            return CELL_PINCH_RUN
        return CELL_INACTIVE
    play = batter.plays.get(inning)
    if play is not None and play.is_set:
        return CELL_PLAYED
    state = states[inning - 1]
    if state.blocked:
        return CELL_NOT_NEEDED
    if state.complete and slot not in state.batted:
        following = states[inning] if inning < len(states) else None
        if slot == state.next_leadoff and state.inning < _last_inning(states) \
                and not (following is not None and following.blocked):
            return CELL_NEXT_INNING
        return CELL_SKIPPED
    return CELL_EMPTY


# --------------------------------------------------------------- navegación
def _next_inning_column(states: list[InningState], column: int) -> int | None:
    """Primera columna de la entrada siguiente."""
    inning = states[column - 1].inning
    return next((st.column for st in states[column:] if st.inning != inning), None)


def next_cell(states: list[InningState], slot: int, inning: int) -> tuple[int, int] | None:
    """Casilla del siguiente bateador (botón Siguiente). ``inning`` es la columna."""
    state = states[inning - 1]
    if state.full and slot == state.batted[-1]:
        # Vuelta al orden: sigue el que abrió la entrada, en la columna siguiente.
        if inning < len(states) and states[inning].inning == state.inning \
                and states[inning].leadoff is not None:
            return states[inning].leadoff, inning + 1
        return None
    if state.complete and (slot == state.third_out_slot or slot not in state.batted):
        column = _next_inning_column(states, inning)
        if column is not None and states[column - 1].blocked:
            return None  # el juego terminó: esa entrada no se juega
        if column is not None and state.next_leadoff is not None:
            return state.next_leadoff, column
        return None
    return (slot + 1) % LINEUP_SIZE, inning


def pending_cell(states: list[InningState]) -> tuple[int, int] | None:
    """(turno, columna) del siguiente bateador por capturar, donde va el juego.

    None si el juego terminó (9 entradas cerradas) o no se puede determinar.
    """
    for state in states:
        if state.complete or state.full:  # full: sigue en la columna siguiente
            continue
        if state.blocked or state.game_over:  # el juego ya terminó
            return None
        if state.leadoff is None or state.next_to_bat is None:
            return None
        return state.next_to_bat, state.column
    return None


def previous_cell(states: list[InningState], slot: int, inning: int) -> tuple[int, int] | None:
    """Casilla del bateador anterior (botón Anterior). ``inning`` es la columna."""
    state = states[inning - 1]
    if slot == state.leadoff:
        if inning > 1:
            prev = states[inning - 2]
            if prev.inning == state.inning:  # vuelta al orden: el último de la columna anterior
                return (prev.batted[-1], inning - 1) if prev.batted else None
            if prev.third_out_slot is not None:
                return prev.third_out_slot, inning - 1
        return None
    return (slot - 1) % LINEUP_SIZE, inning


# --------------------------------------------------------- situación de juego
@dataclass
class Situation:
    """Dónde va el juego: quién batea, entrada, outs y bases ocupadas."""

    batting: str             # "away" (alta) o "home" (baja)
    inning: int
    outs: int
    bases: frozenset[int]    # bases ocupadas (1, 2, 3)


def _open_state(states: list[InningState]) -> InningState | None:
    """Columna en juego: la primera de una entrada sin cerrar (si ya batearon
    los 9, la de la vuelta al orden). None si ya cerró todas."""
    for i, state in enumerate(states):
        if state.complete:
            continue
        if state.blocked or state.game_over:  # juego terminado
            return None
        if state.full and i + 1 < len(states) and states[i + 1].inning == state.inning:
            continue
        return state
    return None


def _open_inning(states: list[InningState]) -> int:
    """Primera entrada sin cerrar (la última + 1 si ya las cerró todas)."""
    state = _open_state(states)
    return state.inning if state is not None else _last_inning(states) + 1


def batting_turn(away_states: list[InningState],
                 home_states: list[InningState]) -> tuple[str, int] | None:
    """(equipo, entrada) de la media entrada en juego; None = juego terminado.

    Batea el visitante (alta) mientras no haya cerrado más entradas que el
    local; si no, batea el local (baja).
    """
    a, h = _open_inning(away_states), _open_inning(home_states)
    if a <= h and a <= _last_inning(away_states):
        return "away", a
    if h <= _last_inning(home_states):
        return "home", h
    return None


def game_situation(away: TeamGame, away_states: list[InningState],
                   home: TeamGame, home_states: list[InningState]) -> Situation | None:
    """Situación actual del juego (None = terminó: las 9 entradas cerradas).

    Batea el visitante (alta) mientras no haya cerrado más entradas que el
    local; si no, batea el local (baja).
    """
    turn = batting_turn(away_states, home_states)
    if turn is None:
        return None
    key, inning = turn
    team, states = (away, away_states) if key == "away" else (home, home_states)
    state = _open_state(states)
    bases: frozenset[int] = frozenset()
    if state.next_to_bat is not None:
        bases = frozenset(runners_on_base(team, states, state.next_to_bat, state.column))
    return Situation(key, inning, state.outs, bases)


@dataclass
class Matchup:
    """Quién lanza y los tres que siguen al bat."""

    pitcher: Pitcher | None
    batters: list[tuple[int, Batter]]  # (turno, bateador): en turno, en espera y en dugout


def current_matchup(away: TeamGame, away_states: list[InningState],
                    home: TeamGame, home_states: list[InningState]) -> Matchup | None:
    """Lanzador en la loma y próximos tres bateadores (None = el juego terminó
    o no se sabe a quién le toca)."""
    sit = game_situation(away, away_states, home, home_states)
    if sit is None:
        return None
    team, states, rival = ((away, away_states, home) if sit.batting == "away"
                           else (home, home_states, away))
    state = _open_state(states)
    if state.next_to_bat is None:
        return None
    batters = []
    for k in range(3):
        slot = (state.next_to_bat + k) % LINEUP_SIZE
        batter = team.active_batter(slot, state.column)
        play = _slot_play(team, slot, state.column)
        if play is not None:  # ya bateó en la entrada: si le corrieron, sigue el emergente
            batter = team.pinch_runner_of(slot, play) or batter
        batters.append((slot, batter))
    return Matchup(pitcher_at(rival.pitchers, sit.inning, sit.outs), batters)


# ------------------------------------------------------------ base por bolas
def runners_on_base(team: TeamGame, states: list[InningState], slot: int,
                    inning: int) -> dict[int, PlateAppearance]:
    """Corredores en base (base -> jugada) cuando le toca batear a ``slot``
    (con los que siguen en base de la columna anterior en una vuelta al orden)."""
    runners: dict[int, PlateAppearance] = {}
    for _, _, play in inning_sequence(team, states, slot, inning):
        if play.on_base:
            runners[play.reached] = play
    return runners


def dp_candidates(team: TeamGame, states: list[InningState], slot: int,
                  inning: int) -> dict[int, int]:
    """Corredores que pudieron ser el otro out del doble play (o el forzado en
    la bola ocupada) de ``slot``: turno -> base en que estaba (los que seguían
    en base al llegar al bat)."""
    own = _slot_play(team, slot, inning)
    mine = own.dp_runner if own is not None and own.result in RUNNER_OUT_RESULTS else None
    found: dict[int, int] = {}
    for _, s, play in inning_sequence(team, states, slot, inning):
        # Si este mismo DP ya lo marcó out, sigue siendo candidato.
        if play.on_base or (s == mine and play.dp_out):
            found[s] = play.reached
        else:
            found.pop(s, None)  # su turno anterior (vuelta al orden) ya no cuenta
    return found


def fc_out_already_marked(team: TeamGame, states: list[InningState], slot: int,
                          inning: int) -> bool:
    """El out de la bola ocupada de ``slot`` ya está en el turno del corredor: se
    marcó "Out en base" (sin revire ni pisa y corre, que son otra jugada) y no es
    el de otra bola ocupada anterior."""
    marked = False
    for _, _, play in inning_sequence(team, states, slot, inning):
        if play.result == "FC" and play.dp_runner is None:
            marked = False  # ese out fue el de esta otra bola ocupada
        if play.out_on_base and not play.picked_off and not play.tag_out_notation:
            marked = True
    return marked


def last_played_cell(states: list[InningState]) -> tuple[int, int] | None:
    """(turno, entrada) de la última jugada capturada en el orden del juego."""
    for state in reversed(states):
        if state.batted:
            return state.batted[-1], state.column
    return None


def dp_batter_for(team: TeamGame, states: list[InningState], runner_slot: int,
                  inning: int) -> tuple[int, int] | None:
    """(turno, columna) del bateador que bateó el DP en el que ``runner_slot``
    pudo ser el otro out (el primero de la entrada que no tenga ya a otro
    corredor; en una vuelta al orden, también en la columna siguiente)."""
    state = states[inning - 1]
    if state.leadoff is None or runner_slot not in state.batted:
        return None
    after = [(inning, s) for s in state.batted[state.batted.index(runner_slot) + 1:]]
    for st in states[inning:]:
        if st.inning != state.inning:
            break
        after += [(st.column, s) for s in st.batted]
    for column, s in after:
        if s == runner_slot:
            break  # volvió a batear: ya no era corredor
        play = _slot_play(team, s, column)
        if (play is not None and play.result == "DP"
                and play.dp_runner in (None, runner_slot)
                and runner_slot in dp_candidates(team, states, s, column)):
            return s, column
    return None


def apply_walk(team: TeamGame, states: list[InningState], slot: int, inning: int) -> None:
    """Base por bolas al bateador del turno: llega a 1ra y avanzan los corredores
    forzados (1ra→2da; si también hay en 2da, 2da→3ra; con casa llena, el de
    3ra anota y el bateador se lleva 1 RBI)."""
    runners = runners_on_base(team, states, slot, inning)
    play = team.active_batter(slot, inning).play(inning)
    play.set_result("BB")
    forced = []
    for base in (1, 2, 3):
        if base not in runners:
            break
        forced.append(base)
    for base in reversed(forced):  # se mueve primero el corredor más adelantado
        runners[base].reached = base + 1
    if 3 in forced:
        play.rbi = max(play.rbi, 1)


# ------------------------------------------------------------- estadísticas
def batter_line(batter: Batter, states: list[InningState],
                team: TeamGame | None = None) -> BatterLine:
    """Estadísticas del jugador. Con ``team`` se reparte el corrido con el
    corredor emergente (sin ``team``, todo es del bateador)."""
    line = BatterLine(name=batter.name)
    slot = None
    if team is not None:
        slot = next((i for i, s in enumerate(team.lineup) if any(b is batter for b in s)), None)
    for inning, play in batter.plays.items():
        if not play.is_set:
            continue
        runner = team.pinch_runner_of(slot, play) if slot is not None else None
        if runner is not None:
            # Corrió un emergente: el bateador solo conserva su turno, sus
            # impulsadas y los robos de antes del cambio.
            line.pa += 1
            line.ab += play.result not in NOT_AT_BAT
            line.h += play.is_hit
            line.rbi += play.rbi
            line.bb += play.result in WALKS
            line.k += play.result in STRIKEOUTS
            line.doubles += play.result == "2B"
            line.triples += play.result == "3B"
            line.sb += len(play.batter_steals())
            continue
        line.pa += 1
        line.ab += play.result not in NOT_AT_BAT
        line.h += play.is_hit
        line.r += play.scored
        line.rbi += play.rbi
        line.bb += play.result in WALKS
        line.k += play.result in STRIKEOUTS
        line.doubles += play.result == "2B"
        line.triples += play.result == "3B"
        line.hr += play.result == "HR"
        line.sb += len(play.stolen_bases)
        line.pk += bool(play.pickoff_label())
        line.dp += play.result == "DP"
        if play.on_base and states[inning - 1].complete:
            line.lob += 1
    if team is not None:
        # Entró de corredor emergente: sin PA/AB; lo que pasó desde su base.
        for runner_slot, inning, play in team.pinch_run_plays(batter):
            if team.pinch_runner_of(runner_slot, play) is not batter:
                continue
            line.r += play.scored
            line.sb += len(play.runner_steals())
            line.pk += bool(play.pickoff_label())
            if play.on_base and states[inning - 1].complete:
                line.lob += 1
    return line


def is_stranded(play: PlateAppearance, state: InningState) -> bool:
    return play.on_base and state.complete


# --------------------------------------------------------------- lanzadores
PITCHER_HITS = {"1B": "singles", "IH": "singles", "2B": "doubles", "3B": "triples", "HR": "hr"}


def pitcher_at(pitchers: list[Pitcher], inning: int, outs: int) -> Pitcher | None:
    """Quién lanzaba con esos outs en la entrada: el último relevista que ya
    había entrado (entrada y outs) o el abridor. Con los mismos outs, el
    relevista toma desde el primer bateador con esos outs."""
    if not pitchers:
        return None
    current = pitchers[0]
    for p in pitchers[1:]:
        if p.entered_inning is None:
            continue
        if p.entered_inning * 3 + p.entered_outs <= inning * 3 + outs:
            current = p
    return current


def pitching_lines(pitchers: list[Pitcher], batting: TeamGame,
                   states: list[InningState] | None = None) -> list[PitcherLine]:
    """Lo que recibió cada lanzador (en el orden de ``pitchers``), de los
    turnos de ``batting`` (el equipo contrario) en el scorecard. IN sale de
    los outs de cada turno (con el del corredor en un doble play)."""
    if states is None:
        states = compute_innings(batting)
    lines = [PitcherLine() for _ in pitchers]
    index = {id(p): i for i, p in enumerate(pitchers)}
    for st in states:
        if st.leadoff is None:
            continue
        for i, slot in enumerate(st.batted):
            play = _slot_play(batting, slot, st.column)
            if play is None:
                continue
            before = st.outs_before(slot)
            after = st.outs_before(st.batted[i + 1]) if i + 1 < len(st.batted) else st.outs
            pitcher = pitcher_at(pitchers, st.inning, before)
            if pitcher is None:
                continue
            line = lines[index[id(pitcher)]]
            hit = PITCHER_HITS.get(play.result)
            if hit:
                line.h += 1
                setattr(line, hit, getattr(line, hit) + 1)
            line.k += play.result in STRIKEOUTS
            line.bb += play.result in WALKS
            line.hbp += play.result == "HBP"
            line.r += play.scored
            line.outs += max(after - before, 0)
    return lines


def pitcher_er(pitcher: Pitcher, line: PitcherLine) -> int:
    """Carreras limpias: las capturadas o, si no se corrigieron, las de R."""
    return line.r if pitcher.er is None else pitcher.er


def pitching_totals(pitchers: list[Pitcher], lines: list[PitcherLine]) -> tuple[PitcherLine, dict[str, int]]:
    """Totales: lo calculado y lo capturado (er, pitches, balks)."""
    total = PitcherLine()
    for stat in PITCHER_COUNTING:
        setattr(total, stat, sum(getattr(line, stat) for line in lines))
    typed = {
        "er": sum(pitcher_er(p, line) for p, line in zip(pitchers, lines)),
        "pitches": sum(p.pitches for p in pitchers),
        "balks": sum(p.balks for p in pitchers),
    }
    return total, typed
