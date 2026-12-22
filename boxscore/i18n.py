"""Idioma de la interfaz: español (por omisión) o inglés.

Los textos se escriben en español en el código y ``tr()`` los traduce al
idioma elegido. Las abreviaturas de jugadas y estadísticas se guardan siempre
con su código en inglés (el de las anotaciones de MLB: ``AB``, ``GO``,
``HBP``…) y ``code()`` da la abreviatura del idioma elegido; los códigos nunca
cambian en el partido guardado ni en lo que se envía a eljuegoperfecto.com.

Los widgets que se crean una vez se registran con ``bind()`` y se actualizan
solos al cambiar de idioma; los que arman su texto al refrescarse se conectan a
``hub.changed``.
"""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QObject, Signal

ES, EN = "es", "en"
LANGUAGES = {ES: "Español", EN: "English"}
DEFAULT_LANGUAGE = ES

# --------------------------------------------------------------- abreviaturas
# Código (inglés, estándar de MLB) -> abreviatura en español, como en los box
# scores de las ligas mexicanas. Lo que no está aquí se escribe igual en los
# dos idiomas (H, BB, K, HR, 1B, 2B, 3B, DP, PK, BK…).
ES_CODES = {
    # Bateo
    "AB": "VB",     # veces al bat
    "R": "C",       # carreras anotadas
    "RBI": "CP",    # carreras producidas
    "SB": "BR",     # bases robadas
    "LOB": "QB",    # quedados en base
    "AVG": "PRO",   # promedio de bateo
    "E": "E",       # errores
    # Pitcheo
    "IP": "EL",     # entradas lanzadas
    "ER": "CL",     # carreras limpias
    "NP": "NL",     # número de lanzamientos
    "HBP": "GP",    # golpeado por lanzamiento
    # Jugadas
    "IH": "HC",     # hit al cuadro
    "IBB": "BBI",   # base por bolas intencional
    "GO": "RO",     # rodado (rola) para out
    "FO": "F",      # elevado (fly) para out
    "LO": "L",      # línea para out
    "FC": "BO",     # bola ocupada (fielder's choice)
    "ROE": "E",     # se embasó por error
    "SF": "FS",     # fly de sacrificio
    "SH": "TS",     # toque de sacrificio
}
# Abreviaturas que en el código están en español -> inglés.
EN_CODES = {
    "CE": "PR",     # corredor emergente -> pinch runner
    "PC": "TU",     # out en pisa y corre -> tag up
}
# Nombre completo de cada estadística y de cada jugada (para los tooltips).
STAT_NAMES = {
    ES: {
        "AB": "Veces al bat", "R": "Carreras anotadas", "H": "Hits",
        "RBI": "Carreras producidas", "BB": "Bases por bolas", "K": "Ponches",
        "SB": "Bases robadas", "PK": "Outs por revire (pickoff)",
        "DP": "Dobles plays en que bateó", "LOB": "Quedados en base",
        "AVG": "Promedio de bateo",
    },
    EN: {
        "AB": "At bats", "R": "Runs", "H": "Hits", "RBI": "Runs batted in",
        "BB": "Bases on balls (walks)", "K": "Strikeouts", "SB": "Stolen bases",
        "PK": "Picked off", "DP": "Grounded into double play", "LOB": "Left on base",
        "AVG": "Batting average",
    },
}
PLAY_NAMES = {
    ES: {
        "1B": "Sencillo", "IH": "Hit al cuadro", "2B": "Doble", "3B": "Triple", "HR": "Jonrón",
        "BB": "Base por bolas", "IBB": "Base por bolas intencional",
        "HBP": "Golpeado por lanzamiento",
        "K+": "Ponche tirándole y se embasa (WP/PB)",
        "ꓘ+": "Ponche cantado y se embasa (WP/PB)",
        "K": "Ponche tirándole", "ꓘ": "Ponche cantado (sin tirarle)",
        "GO": "Rodado (rola) para out", "FO": "Elevado (fly) para out", "LO": "Línea para out",
        "DP": "Doble play", "FC": "Bola ocupada: el bateador se embasa y sacan out a un corredor",
        "ROE": "Se embasó por error", "SF": "Fly de sacrificio", "SH": "Toque de sacrificio",
    },
    EN: {
        "1B": "Single", "IH": "Infield hit", "2B": "Double", "3B": "Triple", "HR": "Home run",
        "BB": "Base on balls", "IBB": "Intentional base on balls", "HBP": "Hit by pitch",
        "K+": "Strikeout swinging, reached base (WP/PB)",
        "ꓘ+": "Strikeout looking, reached base (WP/PB)",
        "K": "Strikeout swinging", "ꓘ": "Strikeout looking",
        "GO": "Ground out", "FO": "Fly out", "LO": "Line out", "DP": "Double play",
        "FC": "Fielder's choice: batter reaches, a runner is out",
        "ROE": "Reached on error", "SF": "Sacrifice fly", "SH": "Sacrifice bunt",
    },
}

# --------------------------------------------------------------- textos
# Texto en español (como está en el código) -> inglés.
EN_TEXTS = {
    # Marcador y equipos
    "Visita": "Away",
    "Visitante": "Away",
    "Ent.": "Inn.",
    "Local": "Home",
    "VISITANTE": "AWAY",
    "LOCAL": "HOME",
    "Nombre de la visita": "Away team name",
    "Nombre del local": "Home team name",
    "Idioma": "Language",
    "Idioma de las etiquetas y de la nomenclatura de las estadísticas":
        "Language of the labels and the stats abbreviations",
    "Final": "Final",
    "Pitcher": "Pitcher",
    "En turno": "At bat",
    "En espera": "On deck",
    "En dugout": "In the hole",
    # Terminar y extra innings
    "Terminar": "End game",
    "Reanudar": "Resume",
    "Vuelve a abrir el partido para seguir capturando": "Reopens the game to keep scoring",
    "Da por terminado el partido con las entradas jugadas (pactado a menos entradas, por tiempo…)":
        "Ends the game with the innings played (shorter game, time limit…)",
    "Terminar partido": "End game",
    "El partido quedará como Final con {n} entradas:\n{away} {away_runs} - {home_runs} {home}\n\n"
    "Ya no se podrá capturar en las entradas que faltan. Con «Reanudar» se vuelve a abrir.\n\n¿Terminar?":
        "The game will be Final with {n} innings:\n{away} {away_runs} - {home_runs} {home}\n\n"
        "The remaining innings will be locked. Use “Resume” to reopen it.\n\nEnd the game?",
    "+ Extra": "+ Extra",
    "− Extra": "− Extra",
    "El partido ya tiene el máximo de {n} entradas.": "The game already has the maximum of {n} innings.",
    "Primero captura completas las {n} entradas de los dos equipos.":
        "Complete the {n} innings of both teams first.",
    "Sólo hay extra innings si el marcador está empatado.": "Extra innings require a tied score.",
    "El partido ya terminó: presiona «Reanudar» para agregar o quitar entradas.":
        "The game has ended: press “Resume” to add or remove innings.",
    "Agrega la {inning} entrada a los dos equipos": "Adds the {inning} inning for both teams",
    "Quita la {inning} entrada de los dos equipos": "Removes the {inning} inning from both teams",
    "El partido no tiene extra innings": "The game has no extra innings",
    "Quitar extra inning": "Remove extra inning",
    "Se quitará la {inning} entrada y se borrarán las estadísticas capturadas en ella de los dos "
    "equipos: jugadas, carreras y relevistas que entraron en esa entrada.\n\nNo se puede deshacer. ¿Quitarla?":
        "The {inning} inning will be removed along with the stats captured in it for both teams: "
        "plays, runs and relievers who entered in that inning.\n\nThis cannot be undone. Remove it?",
    "Bateadores": "Batters",
    "Lanzadores": "Pitchers",
    # Roster
    "Roster": "Roster",
    "Nacimiento": "Born",
    "Editar jugador": "Edit player",
    "Nombre": "First name",
    "Apellido paterno": "Last name",
    "Apellido materno": "Second last name",
    "Fecha de nacimiento": "Date of birth",
    "Posición": "Position",
    "(sin posición)": "(no position)",
    "Guardar": "Save",
    "Cancelar": "Cancel",
    "Sí": "Yes",
    "No": "No",
    "Escribe el nombre.": "Enter the first name.",
    "Escribe el apellido paterno.": "Enter the last name.",
    "La CURP debe tener 18 letras y números.": "The CURP must have 18 letters and digits.",
    "Actualizar": "Refresh",
    "Vuelve a consultar el roster en el sitio": "Reloads the roster from the site",
    "Inicia sesión para ver el roster.": "Log in to see the roster.",
    "Inicia sesión (Archivo › Login…) para ver el roster.":
        "Log in (Archivo › Login…) to see the roster.",
    "Elige un partido de eljuegoperfecto.com para ver el roster.":
        "Choose a game from eljuegoperfecto.com to see the roster.",
    "Este equipo no es de un partido de eljuegoperfecto.com: elige el partido arriba para ver su roster.":
        "This team is not from an eljuegoperfecto.com game: choose the game above to see its roster.",
    "Se guardaron los cambios de": "Changes saved for",
    "Dar de baja": "Release player",
    "La temporada ya tiene partidos.": "The season already has games.",
    "{player} será dado de baja del roster de {team}; la baja queda registrada en eljuegoperfecto.com con la fecha y hora.":
        "{player} will be released from the {team} roster; the release is recorded on eljuegoperfecto.com with the date and time.",
    "¿Continuar?": "Continue?",
    "Quitar del roster": "Remove from roster",
    "¿Quitar a {player} del roster de {team}?": "Remove {player} from the {team} roster?",
    "{player} fue dado de baja.": "{player} was released.",
    "{player} salió del roster.": "{player} left the roster.",
    "Jugador eliminado del catálogo": "Player deleted from the catalog",
    "Doble clic para editar": "Double-click to edit",
    "Temporada iniciada: quitar a un jugador es darlo de baja.":
        "Season started: removing a player releases him.",
    "La temporada no ha empezado.": "The season has not started.",
    "Doble clic en un jugador para editarlo.": "Double-click a player to edit.",
    "Dar de baja del roster": "Release from roster",
    # Jugadores, Equipos y Calendario
    "Módulos": "Modules",
    "Jugadores": "Players",
    "Equipos": "Teams",
    "Calendario": "Schedule",
    "Acciones": "Actions",
    "Buscar…": "Search…",
    "Nuevo": "New",
    "Editar": "Edit",
    "Eliminar": "Delete",
    "Cargar": "Import",
    "Descargar plantilla": "Download template",
    "Cargar plantilla": "Import template",
    "Plantilla guardada en {path}": "Template saved to {path}",
    "Carga completada: {created} creados, {updated} actualizados.":
        "Import finished: {created} created, {updated} updated.",
    "Renglones omitidos": "Skipped rows",
    "Permitir jugadores sin CURP ni fecha de nacimiento":
        "Allow players without CURP or date of birth",
    "{create} se crean · {update} se actualizan · {unchanged} sin cambios · {skip} se omiten":
        "{create} to create · {update} to update · {unchanged} unchanged · {skip} skipped",
    "Fila {row}: {errors}": "Row {row}: {errors}",
    "Se cargarán los equipos de {file}. Los que ya existan con el mismo nombre se actualizan.":
        "The teams in {file} will be imported. Existing teams with the same name are updated.",
    "{total} registros": "{total} records",
    "{shown} de {total} registros": "{shown} of {total} records",
    "Estado": "Status",
    "Activo": "Active",
    "Inactivo": "Inactive",
    "Propietario": "Owner",
    "Eliminar registro": "Delete record",
    "¿Seguro que deseas eliminar {name}? Esta acción no se puede deshacer.":
        "Are you sure you want to delete {name}? This cannot be undone.",
    "Se guardó {name}.": "{name} was saved.",
    "Se eliminó {name}.": "{name} was deleted.",
    "Nuevo jugador": "New player",
    "Jugador activo": "Active player",
    "Subir foto…": "Upload photo…",
    "Quitar foto": "Remove photo",
    "Sin foto": "No photo",
    "JPG, PNG o WebP. Se recorta vertical.": "JPG, PNG or WebP. Cropped to portrait.",
    "No se pudo leer la foto.": "The photo could not be read.",
    "Equipo": "Team",
    "Nuevo equipo": "New team",
    "Editar equipo": "Edit team",
    "Equipo activo": "Active team",
    "Nombre del equipo": "Team name",
    "Nombre corto": "Short name",
    "Abreviación": "Abbreviation",
    "Ej.: Atléticos": "E.g. Athletics",
    "Ej.: OAK": "E.g. OAK",
    "Escribe el nombre del equipo.": "Enter the team name.",
    "Escribe el nombre corto.": "Enter the short name.",
    "Escribe la abreviación.": "Enter the abbreviation.",
    "Torneo": "Tournament",
    "Roster de {team}": "{team} roster",
    "Buscar jugador disponible…": "Search available player…",
    "Jugadores disponibles ({n})": "Available players ({n})",
    "Agregar al roster": "Add to roster",
    "Se agregaron {n} al roster.": "{n} added to the roster.",
    "Se muestran los jugadores activos que no están en el roster de ningún equipo de este torneo. "
    "Doble clic para agregar a uno, o selecciona varios.":
        "Active players who are not on any roster of this tournament. Double-click to add one, "
        "or select several.",
    "No hay torneos activos.": "There are no active tournaments.",
    "{team} no está inscrito en este torneo. Los equipos se inscriben en eljuegoperfecto.com.":
        "{team} is not entered in this tournament. Teams are entered on eljuegoperfecto.com.",
    "Todos los equipos": "All teams",
    "Fecha": "Date",
    "Hora": "Time",
    "Resultado": "Score",
    "{n} de {total}": "{n} of {total}",
    "Jornada {matchday} · Vuelta {round}": "Matchday {matchday} · Round {round}",
    "Editar partido": "Edit game",
    "Partido #{number} · Jornada {matchday}": "Game #{number} · Matchday {matchday}",
    "Automático (según el marcador)": "Automatic (from the score)",
    "En juego": "In progress",
    "Pospuesto": "Postponed",
    "Suspendido": "Suspended",
    "Cancelado": "Cancelled",
    "El equipo local debe ser distinto al visitante.": "Home and away must be different teams.",
    "Cambiar equipos": "Change teams",
    "Si un equipo sale del partido, el bateo capturado de ese equipo se borra en eljuegoperfecto.com.":
        "If a team leaves the game, its recorded batting is deleted on eljuegoperfecto.com.",
    "Este partido está abierto en el scorecard: al cerrar el calendario se volverá a cargar desde el sitio.":
        "This game is open in the scorecard: it will be reloaded from the site when you close the schedule.",
    "Se guardó el partido #{number}.": "Game #{number} was saved.",
    # Tabla de bateadores
    "Jugador": "Player",
    "Pos": "Pos",
    "Totales": "Totals",
    "Sustituto": "Substitute",
    "Bateador": "Batter",
    # Lanzadores
    "#": "#",
    "Lanzador": "Pitcher",
    "Abridor": "Starter",
    "Relevista": "Reliever",
    "provisional": "provisional",
    "Agregar relevista": "Add reliever",
    "El relevista lanza desde la entrada y los outs que indiques":
        "The reliever pitches from the inning and outs you choose",
    "Entradas lanzadas (5.1 = 5 entradas y 1 out)": "Innings pitched (5.1 = 5 innings and 1 out)",
    "Hits recibidos": "Hits allowed",
    "Sencillos recibidos": "Singles allowed",
    "Dobles recibidos": "Doubles allowed",
    "Triples recibidos": "Triples allowed",
    "Home runs recibidos": "Home runs allowed",
    "Carreras recibidas": "Runs allowed",
    "Carreras limpias: iguales a R; corrígelas si alguna fue por error":
        "Earned runs: same as R; correct them if any came from an error",
    "Ponches": "Strikeouts",
    "Bases por bolas": "Bases on balls",
    "Bateadores golpeados": "Hit batters",
    "Número de lanzamientos": "Number of pitches",
    "Balks": "Balks",
    "0 outs": "0 outs",
    "1 out": "1 out",
    "2 outs": "2 outs",
    # Cuenta
    "Bolas": "Balls",
    "Strikes": "Strikes",
    "Outs": "Outs",
    "Bolas del turno (4 = base por bolas)": "Balls in the at bat (4 = walk)",
    "Strikes del turno (3 = ponche)": "Strikes in the at bat (3 = strikeout)",
    "Base por bolas": "Walk",
    "Ponche": "Strikeout",
    # Captura de la jugada
    "Jugada": "Play",
    "Hit": "Hit",
    "Embasado": "On base",
    "Out": "Out",
    "Otro": "Other",
    "Anotación": "Scoring",
    "Corrido": "Base running",
    "Llegó a": "Reached",
    "Robó": "Stole",
    "Emergente": "Pinch runner",
    "Corre": "Runs",
    "desde": "from",
    "Pisa y corre": "Tag up",
    "Out en": "Out at",
    "Impulsadas": "Runs batted in",
    "Doble play": "Double play",
    "Bola ocupada": "Fielder's choice",
    "Out del corredor en": "Runner out at",
    "Out en DP": "Out in DP",
    "Out en 1ra": "Out at 1st",
    "Cubriendo 1ra": "Covering 1st",
    "Desatendido (U)": "Unassisted (U)",
    "Fildea": "Fielded by",
    "Tira a": "Throws to",
    "Elige quién fildea": "Pick the fielder",
    "Elige a quién tira": "Pick who gets the throw",
    "Forzado en 2da": "Forced at 2nd",
    "en 3ra": "at 3rd",
    "en home": "at home",
    "Otra...": "Other...",
    "✕  Out en base": "✕  Out on base",
    "Se embasó y después fue out": "Reached base and was put out later",
    "Sin corredores en base": "No runners on base",
    "Agrega un sustituto en este turno": "Add a substitute in this slot",
    "Haz clic en una casilla de entrada para capturar la jugada":
        "Click an inning cell to record the play",
    # Bases
    "1ra": "1st",
    "2da": "2nd",
    "3ra": "3rd",
    "Home": "Home",
    # Game Stats
    "Juego": "Game",
    "Temporada": "Season",
    "TEMPORADA": "SEASON",
    "JUEGOS": "GAMES",
    "HOME RUNS": "HOME RUNS",
    "IMPULSADAS": "RBI",
    "ANOTADAS": "RUNS",
}

_lang = DEFAULT_LANGUAGE


class _Hub(QObject):
    changed = Signal(str)  # código del idioma nuevo


hub = _Hub()


def language() -> str:
    return _lang


def set_language(lang: str) -> None:
    """Cambia el idioma y actualiza los widgets registrados."""
    global _lang
    if lang not in LANGUAGES:
        lang = DEFAULT_LANGUAGE
    if lang == _lang:
        return
    _lang = lang
    _refresh_bound()
    hub.changed.emit(lang)


def tr(text: str) -> str:
    """Texto en español -> en el idioma elegido (sin traducción: igual)."""
    if _lang == EN:
        return EN_TEXTS.get(text, text)
    return text


def code(abbr: str) -> str:
    """Código de jugada o estadística (inglés) -> abreviatura del idioma."""
    return (ES_CODES if _lang == ES else EN_CODES).get(abbr, abbr)


def stat_name(abbr: str) -> str:
    """Nombre completo de la estadística ('' si no lo hay)."""
    return STAT_NAMES[_lang].get(abbr, "")


def play_name(abbr: str) -> str:
    """Nombre completo de la jugada ('' si no lo hay)."""
    return PLAY_NAMES[_lang].get(abbr, "")


_TOKENS = {
    ES: re.compile(r"\b(IBB|HBP|ROE|LOB|IH|GO|FO|LO|FC|SF|SH|SB)(?![A-Za-z])"),
    EN: re.compile(r"\b(" + "|".join(EN_CODES) + r")(?![A-Za-z])"),
}


def play_text(text: str) -> str:
    """Anotación de una casilla ('GO', 'SF9', 'ROE-6', 'SB2·3', 'FC②', 'PC 7-2'…)
    con las abreviaturas del idioma. Las secuencias de fildeo y F8 / L7 (fly y
    línea, iguales en los dos idiomas) no cambian."""
    if not text:
        return text
    return _TOKENS[_lang].sub(lambda m: code(m.group(1)), text)


def inning(n: int) -> str:
    """'6ª' / '6th'."""
    if _lang == EN:
        suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix}"
    return f"{n}ª"


# --------------------------------------------------------------- widgets
_bound: list[tuple[object, Callable[[], str], str]] = []


def bind(obj, text: str | Callable[[], str], setter: str = "setText", *, kind: str = "text"):
    """Pone el texto en ``obj`` (con ``setter``) y lo vuelve a poner al cambiar
    de idioma. ``kind``: "text" = texto en español (``tr``), "code" = código
    (``code``). ``text`` también puede ser una función que arma el texto."""
    if callable(text):
        make = text
    elif kind == "code":
        make = lambda: code(text)  # noqa: E731
    else:
        make = lambda: tr(text)  # noqa: E731
    getattr(obj, setter)(make())
    _bound.append((obj, make, setter))
    return obj


def _refresh_bound() -> None:
    from shiboken6 import isValid

    alive = []
    for obj, make, setter in _bound:
        if not isValid(obj):
            continue
        try:
            getattr(obj, setter)(make())
        except RuntimeError:  # el objeto de Qt ya se borró
            continue
        alive.append((obj, make, setter))
    _bound[:] = alive
