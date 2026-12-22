"""Modelo de datos del box score / scorecard."""
from __future__ import annotations

import os

from dataclasses import dataclass, field

INNINGS = 9        # entradas reglamentarias
MAX_INNINGS = 30   # con extra innings (el máximo que acepta el servidor)
LINEUP_SIZE = 9
POSITIONS = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH"]

# --------------------------------------------------------------- jugadas
HITS = ["1B", "IH", "2B", "3B", "HR"]
ON_BASE = ["BB", "IBB", "HBP", "K+", "ꓘ+"]  # K+ / ꓘ+: ponche y se embasa (WP/PB)
OUTS = ["K", "ꓘ", "GO", "FO", "LO", "DP"]
OTHER = ["FC", "ROE", "SF", "SH"]

# Outs que genera la jugada del bateador. En un DP es solo el del bateador
# ("3U DP" = 1 out); el del corredor lo suma compute_innings cuando se indica
# quién fue (``dp_runner``).
OUTS_BY_RESULT = {"K": 1, "ꓘ": 1, "GO": 1, "FO": 1, "LO": 1, "SF": 1, "SH": 1, "DP": 1}
# Jugadas en las que se indica el corredor puesto out en la misma jugada (``dp_runner``):
# el otro out del doble play y el corredor forzado en una bola ocupada (FC). Ese out
# se cuenta en el turno del bateador: si es el 3ro, el bateador ya terminó su turno
# y la entrada siguiente la abre el que sigue.
RUNNER_OUT_RESULTS = {"DP", "FC"}
# Base a la que llega el bateador por defecto (0 = out, 4 = anotó).
DEFAULT_BASE = {
    "1B": 1, "IH": 1, "2B": 2, "3B": 3, "HR": 4,
    "BB": 1, "IBB": 1, "HBP": 1, "K+": 1, "ꓘ+": 1,
    "FC": 1, "ROE": 1,
}
NOT_AT_BAT = {"BB", "IBB", "HBP", "SF", "SH"}
STRIKEOUTS = {"K", "ꓘ", "K+", "ꓘ+"}
WALKS = {"BB", "IBB"}
BASE_NAMES = {1: "1ra", 2: "2da", 3: "3ra", 4: "Home"}
# Bases robadas: base que se robó -> etiqueta (SB 2 = robo de 2da, SB H = de home)
STEAL_NAMES = {2: "SB 2", 3: "SB 3", 4: "SB H"}
DEFAULT_TEAM_COLORS = {"away": "#3b82f6", "home": "#ef4444"}  # visitante azul, local rojo
CIRCLED = {1: "①", 2: "②", 3: "③"}  # número de out encerrado en círculo


@dataclass
class PlateAppearance:
    """Turno al bat de un bateador en una entrada."""

    result: str = ""        # "1B", "K", "GO", ... ("" = sin capturar)
    notation: str = ""      # anotación de fildeo: "9", "6-3", "78"
    reached: int = 0        # base a la que llegó: 0 out, 1-3 base, 4 anotó
    out_on_base: bool = False  # se embasó pero lo pusieron out después
    picked_off: bool = False   # ese out en base fue por revire (pickoff, PK)
    pickoff_notation: str = ""  # secuencia del revire: "1-3", "2-6", "1-6-4"
    # Out en base en pisa y corre: tiro del jardinero al cuadro ("7-2", "9-3").
    tag_out_notation: str = ""
    # Doble play: en la jugada del bateador, turno (0-8) del corredor que fue el
    # otro out (None = sin indicar: el DP cuenta solo el out del bateador). En
    # la del corredor, ``dp_out`` lo calcula compute_innings (no se guarda): fue
    # out en ese DP; ese out lo suma compute_innings al procesar el DP.
    dp_runner: int | None = None
    dp_out: bool = False
    # Jugada en que fue ese out del corredor ("DP" o "FC"); la calcula compute_innings.
    dp_out_in: str = "DP"
    # Out del corredor en el DP, capturado en su propio turno ("6-4"); la parte
    # del bateador va en su ``notation`` ("4-3"). Cada uno se lleva 1 out.
    dp_notation: str = ""
    rbi: int = 0
    stolen_bases: set[int] = field(default_factory=set)  # bases robadas en el turno (2, 3, 4)
    # Corredor emergente: índice (1, 2...) del sustituto del mismo turno que
    # entró a correr por el bateador, y base en la que entró (1-3). El
    # recorrido sigue en esta jugada: hasta ``pinch_base`` es del bateador
    # (robos incluidos); de ahí en adelante, del corredor (R, SB, PK, LOB).
    pinch_runner: int | None = None
    pinch_base: int = 0

    @property
    def is_set(self) -> bool:
        return bool(self.result)

    @property
    def batter_out(self) -> bool:
        return self.result in OUTS_BY_RESULT

    @property
    def outs(self) -> int:
        return OUTS_BY_RESULT.get(self.result, 0) + (1 if self.out_on_base else 0)

    @property
    def has_pinch_runner(self) -> bool:
        return self.pinch_runner is not None and self.pinch_base > 0

    @property
    def max_pinch_base(self) -> int:
        """Base más adelantada en la que puede entrar un corredor emergente
        (0 = no aplica: el bateador fue out, no se embasó o fue jonrón)."""
        if not self.is_set or self.batter_out or self.result == "HR":
            return 0
        return min(self.reached, 3)

    def set_pinch_runner(self, index: int | None, base: int = 0) -> None:
        """Asigna (o quita, con None) el corredor emergente; la base por omisión
        es la más adelantada a la que llegó el bateador."""
        if index is None or not self.max_pinch_base:
            self.pinch_runner, self.pinch_base = None, 0
            return
        self.pinch_runner = index
        self.pinch_base = min(base or self.max_pinch_base, self.max_pinch_base)

    def fix_pinch_runner(self) -> bool:
        """Ajusta el corredor emergente a la jugada (la base no pasa de donde
        llegó el bateador; sin embasarse no hay corredor). True si cambió."""
        before = (self.pinch_runner, self.pinch_base)
        if self.pinch_runner is not None:
            self.set_pinch_runner(self.pinch_runner, self.pinch_base)
        else:
            self.pinch_base = 0
        return (self.pinch_runner, self.pinch_base) != before

    def runner_steals(self) -> set[int]:
        """Robos del corredor emergente (después de entrar)."""
        if not self.has_pinch_runner:
            return set()
        return {b for b in self.stolen_bases if b > self.pinch_base}

    def batter_steals(self) -> set[int]:
        """Robos del bateador (antes del cambio, si hubo corredor emergente)."""
        return self.stolen_bases - self.runner_steals()

    @property
    def is_hit(self) -> bool:
        return self.result in HITS

    @property
    def scored(self) -> bool:
        return self.reached == 4 and not self.out_on_base and not self.dp_out

    @property
    def on_base(self) -> bool:
        """Sigue en base (1ra-3ra) sin anotar ni ser out."""
        return (1 <= self.reached <= 3 and not self.out_on_base and not self.dp_out
                and not self.batter_out)

    def set_result(self, result: str) -> None:
        """Cambia la jugada y ajusta la base alcanzada por defecto."""
        self.result = result
        self.reached = DEFAULT_BASE.get(result, 0)
        self.out_on_base = False
        self.picked_off = False
        self.pickoff_notation = ""
        self.tag_out_notation = ""
        self.dp_runner = None
        self.fix_pinch_runner()  # out o jonrón: sin corredor; base <= la alcanzada
        if result in OUTS_BY_RESULT:
            self.stolen_bases.clear()  # el bateador fue out: no corrió las bases
        if result == "HR":
            self.rbi = max(self.rbi, 1)

    def pickoff_label(self) -> str:
        """'PK 1-3' (o 'PK' sin secuencia); vacío si no fue out por revire."""
        if not (self.out_on_base and self.picked_off):
            return ""
        return f"PK {self.pickoff_notation}" if self.pickoff_notation else "PK"

    def tag_out_label(self) -> str:
        """'PC 7-2' si fue out en base en pisa y corre; vacío si no."""
        if not (self.out_on_base and self.tag_out_notation and not self.picked_off):
            return ""
        return f"PC {self.tag_out_notation}"

    def dp_label(self, out_number: int | None) -> str:
        """'6-4 DP②' en la casilla del corredor puesto out en un doble play
        ('FC②' si lo forzaron en una bola ocupada)."""
        if not self.dp_out:
            return ""
        dp = self.dp_out_in + (CIRCLED.get(out_number, "") if out_number else "")
        notation = self.dp_notation if self.dp_out_in == "DP" else ""
        return f"{notation} {dp}" if notation else dp

    def label(self) -> str:
        """Texto corto para la casilla: '1B-9', '6-3', 'F8', '4-6-3 DP', 'K'."""
        r, n = self.result, self.notation
        if not r:
            return ""
        if r in ("GO",):
            return n or "GO"
        if r in ("FO", "LO", "SF"):
            prefix = {"FO": "F", "LO": "L", "SF": "SF"}[r]
            if n.startswith(prefix):  # anotación con la letra (como la guarda la web)
                return n
            return f"{prefix}{n}" if n else r
        if r == "DP":
            return f"{n} DP" if n else "DP"
        return f"{r}-{n}" if n else r


@dataclass(eq=False)  # se compara por identidad: dos jugadores vacíos no son "el mismo"
class Batter:
    """Jugador en el lineup (titular o sustituto) con sus jugadas por entrada."""

    name: str = ""
    position: str = ""
    # Entrada en la que entró al juego (solo sustitutos; None = sin capturar)
    entered_inning: int | None = None  # columna del scorecard (ver TeamGame.columns)
    plays: dict[int, PlateAppearance] = field(default_factory=dict)  # columna -> jugada
    photo: str = ""  # ruta de la foto de perfil (Game Stats, vista Juego); "" = sin foto
    player_id: int | None = None  # jugador en eljuegoperfecto.com (None = capturado a mano)
    # Foto que ya está en eljuegoperfecto.com: "jugador|ruta|fecha|tamaño" ("" = nunca se envió).
    photo_sent: str = ""
    card_photo: str = ""  # ruta de la foto de la tarjeta (Game Stats, vista Temporada)
    card_photo_sent: str = ""  # igual que photo_sent, para la foto de la tarjeta

    # Tipo de foto => (atributo de la ruta, atributo de lo enviado)
    PHOTO_ATTRS = {"photo": ("photo", "photo_sent"), "card": ("card_photo", "card_photo_sent")}

    def photo_key_for(self, kind: str = "photo") -> str:
        """Identifica la foto enviada: jugador, archivo y su versión (fecha y
        tamaño), para reenviarla si se reemplaza el archivo con otra imagen."""
        path = getattr(self, self.PHOTO_ATTRS[kind][0])
        if not path:
            return f"{self.player_id}|"
        try:
            stat = os.stat(path)
            version = f"{stat.st_mtime_ns}|{stat.st_size}"
        except OSError:
            version = "?"
        return f"{self.player_id}|{path}|{version}"

    def photo_pending_for(self, kind: str = "photo") -> bool:
        """La foto de ese tipo (o quitarla) falta enviarla al sitio."""
        if self.player_id is None:
            return False
        path_attr, sent_attr = self.PHOTO_ATTRS[kind]
        sent, key = getattr(self, sent_attr), self.photo_key_for(kind)
        if getattr(self, path_attr):
            return sent != key
        # Sin foto: sólo si se había enviado una de este jugador (hay que quitarla)
        return sent.startswith(f"{self.player_id}|") and sent != key

    def mark_photo_sent(self, kind: str, key: str) -> None:
        setattr(self, self.PHOTO_ATTRS[kind][1], key)

    @property
    def photo_key(self) -> str:
        return self.photo_key_for("photo")

    @property
    def photo_pending(self) -> bool:
        return self.photo_pending_for("photo")

    def play(self, inning: int) -> PlateAppearance:
        """Jugada de la entrada (la crea vacía si no existe)."""
        return self.plays.setdefault(inning, PlateAppearance())


@dataclass
class BatterLine:
    """Estadísticas de un bateador (o totales), calculadas del scorecard."""

    name: str = ""
    pa: int = 0
    ab: int = 0
    r: int = 0
    h: int = 0
    rbi: int = 0
    bb: int = 0
    k: int = 0
    lob: int = 0
    doubles: int = 0
    triples: int = 0
    hr: int = 0
    sb: int = 0
    pk: int = 0  # outs por revire (pickoff)
    dp: int = 0  # bateó para doble play (GIDP)

    @property
    def avg(self) -> float:
        return self.h / self.ab if self.ab else 0.0


COUNTING_STATS = ["pa", "ab", "r", "h", "rbi", "bb", "k", "lob", "doubles", "triples", "hr", "sb", "pk", "dp"]


@dataclass
class SeasonLine:
    """Bateo de la temporada de un jugador (torneo en eljuegoperfecto.com)."""

    g: int = 0
    ab: int = 0
    h: int = 0
    hr: int = 0
    rbi: int = 0
    r: int = 0

    @property
    def avg(self) -> float:
        return self.h / self.ab if self.ab else 0.0

    def __add__(self, other: SeasonLine) -> SeasonLine:
        return SeasonLine(*(getattr(self, f) + getattr(other, f)
                            for f in ("g", "ab", "h", "hr", "rbi", "r")))


def team_totals(lines: list[BatterLine]) -> BatterLine:
    total = BatterLine(name="Totales")
    for stat in COUNTING_STATS:
        setattr(total, stat, sum(getattr(b, stat) for b in lines))
    return total


def format_rate(value: float) -> str:
    """Formato beisbolero: .288, 1.036."""
    text = f"{value:.3f}"
    return text[1:] if text.startswith("0") else text


@dataclass(eq=False)  # por identidad, como Batter
class Pitcher:
    """Lanzador del equipo: el abridor (el primero) o un relevista.

    Lo que recibió (H, R, K, BB, outs...) no se guarda: sale de los turnos del
    equipo contrario en el scorecard (``scorecard.pitching_lines``). Solo se
    capturan ER (None = igual a R), lanzamientos y balks."""

    name: str = ""
    player_id: int | None = None  # jugador en eljuegoperfecto.com (None = a mano)
    # Relevistas: entrada (no columna) y outs que había cuando entró a lanzar.
    entered_inning: int | None = None
    entered_outs: int = 0
    er: int | None = None  # carreras limpias (None = las mismas que R)
    pitches: int = 0       # NP: número de lanzamientos
    balks: int = 0         # BK


@dataclass
class PitcherLine:
    """Lo que recibió un lanzador (o los totales), calculado del scorecard."""

    outs: int = 0
    h: int = 0
    singles: int = 0
    doubles: int = 0
    triples: int = 0
    hr: int = 0
    r: int = 0
    k: int = 0
    bb: int = 0
    hbp: int = 0

    @property
    def ip(self) -> str:
        return innings_pitched(self.outs)


PITCHER_COUNTING = ["outs", "h", "singles", "doubles", "triples", "hr", "r", "k", "bb", "hbp"]


def innings_pitched(outs: int) -> str:
    """Entradas lanzadas: 16 outs = '5.1' (5 entradas y 1 out)."""
    whole, rest = divmod(outs, 3)
    return f"{whole}.{rest}" if rest else str(whole)


@dataclass
class TeamGame:
    name: str
    errors: int = 0
    color: str = ""  # color del equipo en el marcador OBS ("" = el de omisión)
    team_id: int | None = None  # equipo en eljuegoperfecto.com (para su roster)
    # Orden al bat: cada turno es [titular, sustituto1, sustituto2, ...]
    lineup: list[list[Batter]] = field(
        default_factory=lambda: [[Batter()] for _ in range(LINEUP_SIZE)]
    )
    # Columnas del scorecard: entrada de cada una (índice 0 = columna 1). Las
    # jugadas (``Batter.plays``) y la entrada del cambio (``entered_inning``)
    # se guardan por columna. Sin vuelta al orden, columna = entrada; si en una
    # entrada batean los 9 sin 3 outs, la entrada sigue en otra columna (la
    # "6 (2)"), con la misma entrada.
    columns: list[int] = field(default_factory=lambda: list(range(1, INNINGS + 1)))
    # Lanzadores del equipo (le lanzan al contrario): el abridor y sus relevistas.
    pitchers: list[Pitcher] = field(default_factory=lambda: [Pitcher()])

    def batters(self) -> list[Batter]:
        """Todos los bateadores (titulares y sustitutos) en orden."""
        return [b for slot in self.lineup for b in slot]

    # ------------------------------------------------------------- columnas
    @property
    def n_columns(self) -> int:
        return len(self.columns)

    @property
    def innings(self) -> int:
        """Entradas del partido: 9, o más si hay extra innings."""
        return self.columns[-1]

    def add_inning(self) -> None:
        """Agrega un extra inning al final."""
        self.columns.append(self.innings + 1)

    def remove_extra_inning(self) -> None:
        """Quita el último extra inning con todo lo capturado en él: las jugadas,
        la entrada de los sustitutos que entraron ahí y los relevistas que
        entraron a lanzar en esa entrada."""
        last = self.innings
        if last <= INNINGS:
            return
        first = self.first_column(last)
        for b in self.batters():
            b.plays = {c: p for c, p in b.plays.items() if c < first}
            if b.entered_inning is not None and b.entered_inning >= first:
                b.entered_inning = None
        self.pitchers[1:] = [p for p in self.pitchers[1:] if (p.entered_inning or 1) < last]
        del self.columns[first - 1:]

    def inning_of(self, column: int) -> int:
        """Entrada a la que pertenece la columna (fuera de rango: la misma)."""
        if 1 <= column <= len(self.columns):
            return self.columns[column - 1]
        return column

    def first_column(self, inning: int) -> int:
        """Primera columna de la entrada (fuera de rango: la misma)."""
        if inning in self.columns:
            return self.columns.index(inning) + 1
        return inning

    def column_round(self, column: int) -> int:
        """Vuelta al orden de la columna dentro de su entrada (1 = la primera)."""
        inning = self.inning_of(column)
        return sum(1 for c in self.columns[: column - 1] if c == inning) + 1

    def column_label(self, column: int) -> str:
        """Encabezado de la columna: '6', o '6 (2)' si la entrada continúa."""
        inning, turn = self.inning_of(column), self.column_round(column)
        return str(inning) if turn == 1 else f"{inning} ({turn})"

    def is_continuation(self, column: int) -> bool:
        return self.column_round(column) > 1

    def _shift_columns(self, start: int, delta: int) -> None:
        """Recorre ``delta`` las jugadas y entradas de cambio desde la columna
        ``start`` (inclusive)."""
        for b in self.batters():
            b.plays = {(c + delta if c >= start else c): p for c, p in b.plays.items()}
            if b.entered_inning is not None and b.entered_inning >= start:
                b.entered_inning += delta

    def insert_column(self, after: int) -> int:
        """Agrega una columna de la misma entrada después de ``after`` (la
        entrada continúa: el orden dio la vuelta). Devuelve la columna nueva."""
        self._shift_columns(after + 1, +1)
        self.columns.insert(after, self.columns[after - 1])
        return after + 1

    def remove_column(self, column: int) -> None:
        """Quita una columna de continuación (sus jugadas se descartan)."""
        if not self.is_continuation(column):
            return
        for b in self.batters():
            b.plays.pop(column, None)
        del self.columns[column - 1]
        self._shift_columns(column + 1, -1)

    def active_batter(self, slot: int, inning: int) -> Batter:
        """Quién ocupa el turno en esa entrada: el último sustituto que ya entró.

        Un corredor emergente entra en la entrada del cambio, pero esa entrada
        el turno sigue siendo del bateador por el que corrió (es quien tiene la
        jugada); batea desde la siguiente vez que le toque al turno."""
        active = self.lineup[slot][0]
        for index, sub in enumerate(self.lineup[slot][1:], start=1):
            if sub.entered_inning is None or sub.entered_inning > inning:
                continue
            if sub.entered_inning == inning:
                play = active.plays.get(inning)
                if (play is not None and play.is_set and play.has_pinch_runner
                        and play.pinch_runner == index):
                    continue
            active = sub
        return active

    def pinch_runner_of(self, slot: int, play: PlateAppearance) -> Batter | None:
        """Corredor emergente de la jugada (None si no hay o ya no existe)."""
        if not play.has_pinch_runner:
            return None
        subs = self.lineup[slot]
        owner = next((i for i, b in enumerate(subs)
                      if any(p is play for p in b.plays.values())), None)
        # El corredor es un sustituto posterior al bateador (no él mismo ni uno anterior).
        if owner is None or not owner < play.pinch_runner < len(subs):
            return None
        return subs[play.pinch_runner]

    def pinch_run_plays(self, batter: Batter) -> list[tuple[int, int, PlateAppearance]]:
        """Jugadas en las que ``batter`` entró como corredor emergente:
        (turno, entrada, jugada del bateador por el que corrió)."""
        found = []
        for slot_idx, slot in enumerate(self.lineup):
            for index, b in enumerate(slot):
                if b is not batter:
                    continue
                for other in slot[:index]:
                    for inning, play in sorted(other.plays.items()):
                        if play.is_set and play.has_pinch_runner and play.pinch_runner == index:
                            found.append((slot_idx, inning, play))
        return found

    def runner_name(self, slot: int, inning: int) -> str:
        """Quién está en base por el turno en esa entrada (el corredor
        emergente, si lo hubo)."""
        batter = self.active_batter(slot, inning)
        play = batter.plays.get(inning)
        runner = self.pinch_runner_of(slot, play) if play is not None else None
        who = runner or batter
        return who.name or f"Bateador {slot + 1}"

    def reindex_pinch_runners(self, slot: int, mapping: dict[int, int | None]) -> None:
        """Tras mover o quitar sustitutos del turno: índice viejo -> nuevo
        (None = ya no está) en las jugadas que los tienen de corredor emergente."""
        for b in self.lineup[slot]:
            for play in b.plays.values():
                if play.pinch_runner in mapping:
                    new = mapping[play.pinch_runner]
                    if new is None:
                        play.set_pinch_runner(None)
                    else:
                        play.pinch_runner = new
