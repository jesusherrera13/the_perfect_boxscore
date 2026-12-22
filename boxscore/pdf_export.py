"""Exporta los scorecards del partido a PDF (una página por equipo).

Cada página (carta horizontal) lleva:
- título (visitante vs local) y fecha,
- el marcador por entradas con R/H/E,
- el scorecard del equipo: jugadores, posición, una casilla por entrada con el
  diamante de corrido y la jugada, y las estadísticas (AB ... AVG),
- filas de Totales y LOB.

Dos variantes:
- "PDF Scorecard" (``innings=True``): todo lo anterior.
- "PDF Scoreboard" (``innings=False``): igual, pero la tabla de jugadores no
  lleva las casillas por entrada (solo jugador, posición y estadísticas).

Se dibuja con QPdfWriter (viene con Qt): no requiere dependencias extra.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)

from boxscore import i18n
from boxscore.models import HITS, ON_BASE, OTHER, OUTS, TeamGame, team_totals
from boxscore.scorecard import (
    CELL_INACTIVE,
    CELL_NEXT_INNING,
    CELL_NOT_NEEDED,
    CELL_PINCH_RUN,
    CELL_PLAYED,
    CELL_SKIPPED,
    InningState,
    batter_line,
    cell_state,
    compute_innings,
    last_played_inning,
    mark_finished,
    inning_texts,
    mark_game_over,
    pinch_run_play,
)
from boxscore.widgets.diamond import PRINT_COLORS, DiamondInfo, paint_diamond
from boxscore.widgets.play_editor import FIELDERS
from boxscore.widgets.lineup_table import (
    PINCH_MARK,
    STATS,
    STEAL_SHORT,
    SUB_PREFIX,
    SUPERSCRIPT,
    stat_text,
)

RESOLUTION = 72  # 1 unidad = 1 punto tipográfico
MARGIN_MM = 10

INK = QColor("#1b1f24")
MUTED = QColor("#5f6b78")
GRID = QColor("#b9c0c8")
HEADER_BG = QColor("#e9edf1")
TOTALS_BG = QColor("#f3f5f7")
SKIPPED = QColor("#c9cfd6")
NEXT_INNING = QColor("#a86b00")

# Anchos de columna (pt)
COL_NUM, COL_NAME, COL_POS, COL_INNING = 14, 112, 22, 42
COL_STAT, COL_RATE = 17, 25
ROW_H_SCORECARD = 30.0   # alto máximo de la fila de un jugador (pt)
ROW_H_SCOREBOARD = 16.0
FONT_CELL = 7          # nombres, posición y estadísticas
FONT_PLAY = 6.5        # jugada en la casilla
FONT_PLAY_EXTRA = 5    # segunda línea de la casilla (SB, LOB, PC, DP)
MIN_FONT = 4.5         # tamaño mínimo al encoger un texto que no cabe
FONT_FAMILY = "Segoe UI"
SITE_NAME = "El Juego Perfecto MX"
SITE_URL = "https://www.eljuegoperfecto.com"
APP_NAME = "The Perfect Boxscore"


@dataclass
class _Team:
    key: str
    team: TeamGame
    states: list[InningState]
    label: str  # "Visitante" / "Local"
    last: int   # entradas que se imprimen (las jugadas si se terminó antes)


def export_pdf(path: str | Path, away: TeamGame, home: TeamGame, innings: bool = True,
               finished: bool = False) -> Path:
    """Genera el PDF en ``path`` y regresa la ruta.

    ``innings=False`` (Scoreboard) quita las casillas por entrada de los jugadores.
    ``finished``: partido terminado; solo salen las entradas que se jugaron.
    """
    path = Path(path)
    final = (last_played_inning(away, home) or None) if finished else None
    teams = [
        _Team("away", away, compute_innings(away), i18n.tr("Visitante"), final or away.innings),
        _Team("home", home, compute_innings(home), i18n.tr("Local"), final or home.innings),
    ]
    mark_game_over(teams[0].states, teams[1].states, final)  # "X": el local no bateó la 9ª
    if final is not None:
        for t in teams:
            mark_finished(t.states, final)
    writer = QPdfWriter(str(path))
    writer.setResolution(RESOLUTION)
    kind = "Scorecard" if innings else "Scoreboard"
    writer.setTitle(f"{kind} {_name(teams[0])} vs {_name(teams[1])}")
    writer.setCreator(APP_NAME)
    writer.setPageLayout(QPageLayout(
        QPageSize(QPageSize.PageSizeId.Letter),
        QPageLayout.Orientation.Landscape,
        QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM),
        QPageLayout.Unit.Millimeter,
    ))
    printed_at = datetime.now()  # misma fecha/hora en todas las páginas
    painter = QPainter(writer)
    try:
        for i, team in enumerate(teams):
            if i:
                writer.newPage()
            area = QRectF(writer.pageLayout().paintRectPixels(RESOLUTION))
            area.moveTo(0, 0)
            _draw_page(painter, area, team, teams, printed_at, innings)
    finally:
        painter.end()
    return path


def default_file_name(away: TeamGame, home: TeamGame, innings: bool = True) -> str:
    def clean(text: str) -> str:
        return "".join(ch if ch.isalnum() else "_" for ch in text).strip("_") or "equipo"
    prefix = "scorecard" if innings else "scoreboard"
    return f"{prefix}_{clean(away.name)}_vs_{clean(home.name)}_{date.today():%Y-%m-%d}.pdf"


# ------------------------------------------------------------------ página
def _name(t: _Team) -> str:
    return t.team.name or t.label


def _font(size: float, bold: bool = False) -> QFont:
    font = QFont(FONT_FAMILY)
    font.setPointSizeF(size)
    font.setBold(bold)
    return font


def _text(painter: QPainter, rect: QRectF, text: str, size: float, bold: bool = False,
          color: QColor = INK, align=Qt.AlignmentFlag.AlignCenter, fit: bool = False) -> None:
    """``fit``: encoge la letra (hasta MIN_FONT) si el texto no cabe a lo ancho."""
    font = _font(size, bold)
    if fit:
        while size > MIN_FONT and QFontMetricsF(font).horizontalAdvance(text) > rect.width():
            size = max(MIN_FONT, size - 0.25)
            font = _font(size, bold)
    painter.setFont(font)
    painter.setPen(color)
    painter.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter), text)


def _draw_page(painter: QPainter, area: QRectF, team: _Team, teams: list[_Team],
               printed_at: datetime, innings: bool = True) -> None:
    left = Qt.AlignmentFlag.AlignLeft
    right = Qt.AlignmentFlag.AlignRight
    y = _draw_page_header(painter, QRectF(area.left(), area.top(), area.width(), 16)) + 8
    # Título
    _text(painter, QRectF(area.left(), y, area.width() * 0.7, 22),
          f"{_name(teams[0])}  vs  {_name(teams[1])}", 15, True, align=left)
    _text(painter, QRectF(area.left() + area.width() * 0.7, y, area.width() * 0.3, 22),
          f"{date.today():%d/%m/%Y}", 10, color=MUTED, align=right)
    y += 26
    y = _draw_line_score(painter, QPointF(area.left(), y), teams) + 14

    # Encabezado del scorecard
    _text(painter, QRectF(area.left(), y, area.width(), 18),
          f"{'Scorecard' if innings else 'Scoreboard'} · {_name(team)} ({team.label})", 12, True,
          align=left)
    y += 22
    footer_h = 18
    _draw_scorecard(painter, QRectF(area.left(), y, area.width(), area.bottom() - y - footer_h), team,
                    innings)
    _draw_footer(painter, QRectF(area.left(), area.bottom() - footer_h, area.width(), footer_h),
                 printed_at)


def _draw_page_header(painter: QPainter, rect: QRectF) -> float:
    """Encabezado: sitio a la izquierda, su dirección al centro y la app a la
    derecha, con una línea debajo. Regresa la ``y`` final."""
    _text(painter, rect, SITE_NAME, 8, True, color=MUTED, align=Qt.AlignmentFlag.AlignLeft)
    _text(painter, rect, SITE_URL, 8, color=MUTED, align=Qt.AlignmentFlag.AlignHCenter)
    _text(painter, rect, APP_NAME, 8, True, color=MUTED, align=Qt.AlignmentFlag.AlignRight)
    painter.setPen(QPen(GRID, 0.6))
    painter.drawLine(rect.bottomLeft(), rect.bottomRight())
    return rect.bottom()


def _draw_footer(painter: QPainter, rect: QRectF, printed_at: datetime,
                 spanish: bool = False) -> None:
    """Pie: solo la fecha y hora de impresión (``spanish``: aunque la interfaz
    esté en inglés)."""
    painter.setPen(QPen(GRID, 0.6))
    painter.drawLine(rect.topLeft() + QPointF(0, 3), rect.topRight() + QPointF(0, 3))
    _text(painter, rect.adjusted(0, 4, 0, 0),
          (f"Printed on {printed_at:%m/%d/%Y} at {printed_at:%H:%M}"
           if i18n.language() == i18n.EN and not spanish
           else f"Impreso el {printed_at:%d/%m/%Y} a las {printed_at:%H:%M}"),
          7.5, color=MUTED, align=Qt.AlignmentFlag.AlignLeft)


def _cell_rect(painter: QPainter, rect: QRectF, fill: QColor | None = None) -> None:
    painter.setPen(QPen(GRID, 0.6))
    painter.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
    painter.drawRect(rect)


def _draw_line_score(painter: QPainter, origin: QPointF, teams: list[_Team]) -> float:
    """Marcador: equipo | 1..9 | R H E. Regresa la ``y`` final."""
    name_w, cell_w, row_h = 150, 24, 17
    x0, y = origin.x(), origin.y()
    last = teams[0].last
    headers = [str(i) for i in range(1, last + 1)] + [i18n.code(h) for h in ("R", "H", "E")]
    _cell_rect(painter, QRectF(x0, y, name_w, row_h), HEADER_BG)
    for i, h in enumerate(headers):
        r = QRectF(x0 + name_w + i * cell_w, y, cell_w, row_h)
        _cell_rect(painter, r, HEADER_BG)
        _text(painter, r, h, 8, True, MUTED)
    for t in teams:
        y += row_h
        r = QRectF(x0, y, name_w, row_h)
        _cell_rect(painter, r)
        _text(painter, r.adjusted(5, 0, 0, 0), _name(t), 9, True, align=Qt.AlignmentFlag.AlignLeft)
        # Vuelta al orden: suma sus columnas. "-": entrada sin jugar; "X": el
        # local ganó sin batear la baja de la 9ª.
        values = inning_texts(t.states, "-")[:last] + [
            str(sum(s.runs for s in t.states)), str(sum(s.hits for s in t.states)), str(t.team.errors),
        ]
        for i, v in enumerate(values):
            cell = QRectF(x0 + name_w + i * cell_w, y, cell_w, row_h)
            _cell_rect(painter, cell, TOTALS_BG if i >= last else None)
            _text(painter, cell, v, 9, i >= last)
    return y + row_h


def _draw_scorecard(painter: QPainter, area: QRectF, t: _Team, innings: bool = True) -> None:
    rows = [
        (slot_idx, sub_idx, batter)
        for slot_idx, slot in enumerate(t.team.lineup)
        for sub_idx, batter in enumerate(slot)
    ]
    header_h, summary_h = 18, 16
    # Scorecard: la casilla lleva diamante y jugada (más alta). Scoreboard: solo
    # nombre y estadísticas, filas bajas para compactar el documento.
    max_row_h = ROW_H_SCORECARD if innings else ROW_H_SCOREBOARD
    row_h = min(max_row_h, (area.height() - header_h - 2 * summary_h) / max(len(rows), 1))
    stat_widths = [COL_RATE if attr == "avg" else COL_STAT for _, attr in STATS]
    # Scoreboard: sin casillas por entrada; Scorecard: una por columna ("6 (2)").
    n_innings = sum(c <= t.last for c in t.team.columns) if innings else 0
    cols = [COL_NUM, COL_NAME, COL_POS] + [COL_INNING] * n_innings + stat_widths
    if not innings or sum(cols) > area.width():
        # Scoreboard: sin las entradas la tabla queda angosta y se estira; el
        # Scorecard se angosta si no cabe (nunca se sale de la página).
        scale = area.width() / sum(cols)
        cols = [w * scale for w in cols]
    xs = [area.left()]
    for w in cols:
        xs.append(xs[-1] + w)

    def col_rect(c: int, y: float, h: float, span: int = 1) -> QRectF:
        return QRectF(xs[c], y, xs[c + span] - xs[c], h)

    first_inning, first_stat = 3, 3 + n_innings
    y = area.top()
    headers = (["#", i18n.tr("Jugador"), i18n.tr("Pos")]
               + [t.team.column_label(c) for c in range(1, n_innings + 1)]
               + [i18n.code(h) for h, _ in STATS])
    for c, h in enumerate(headers):
        r = col_rect(c, y, header_h)
        _cell_rect(painter, r, HEADER_BG)
        align = Qt.AlignmentFlag.AlignLeft if c == 1 else Qt.AlignmentFlag.AlignCenter
        _text(painter, r.adjusted(4 if c == 1 else 0, 0, 0, 0), h, FONT_CELL, True, MUTED, align,
              fit=True)
    y += header_h

    lines = []
    for slot_idx, sub_idx, batter in rows:
        is_sub = sub_idx > 0
        _cell_rect(painter, col_rect(0, y, row_h))
        if not is_sub:
            _text(painter, col_rect(0, y, row_h), str(slot_idx + 1), FONT_CELL, True)
        name = batter.name or (f"{i18n.tr('Bateador')} {slot_idx + 1}" if not is_sub
                               else i18n.tr("Sustituto"))
        if is_sub:
            entered = (f" ({i18n.tr('Ent.')} {t.team.column_label(batter.entered_inning)})"
                       if batter.entered_inning else "")
            name = f"{SUB_PREFIX} {name}{entered}"
        r = col_rect(1, y, row_h)
        _cell_rect(painter, r)
        _text(painter, r.adjusted(4, 0, -2, 0), name, FONT_CELL, color=INK if batter.name else MUTED,
              align=Qt.AlignmentFlag.AlignLeft, fit=True)
        _cell_rect(painter, col_rect(2, y, row_h))
        _text(painter, col_rect(2, y, row_h), batter.position, FONT_CELL, fit=True)
        for i in range(n_innings):
            _draw_play_cell(painter, col_rect(first_inning + i, y, row_h), t, batter, slot_idx, i + 1)
        line = batter_line(batter, t.states, t.team)
        lines.append(line)
        for i, (_, attr) in enumerate(STATS):
            r = col_rect(first_stat + i, y, row_h)
            _cell_rect(painter, r)
            _text(painter, r, stat_text(line, attr), FONT_CELL, fit=True)
        y += row_h

    # Totales y LOB
    totals = team_totals(lines)
    for caption in ("Totales", "LOB"):
        r = col_rect(0, y, summary_h, span=3)
        _cell_rect(painter, r, TOTALS_BG)
        _text(painter, r, i18n.tr(caption) if caption == "Totales" else i18n.code(caption),
              FONT_CELL, True)
        for i, state in enumerate(t.states[:n_innings]):
            cell = col_rect(first_inning + i, y, summary_h)
            _cell_rect(painter, cell, TOTALS_BG)
            if caption == "Totales":
                value = "X" if state.not_needed else str(state.runs) if state.started else ""
            else:
                value = str(state.lob) if state.closes else ""
            _text(painter, cell, value, FONT_CELL, True)
        if caption == "Totales":
            for i, (_, attr) in enumerate(STATS):
                cell = col_rect(first_stat + i, y, summary_h)
                _cell_rect(painter, cell, TOTALS_BG)
                _text(painter, cell, stat_text(totals, attr), FONT_CELL, True, fit=True)
        else:
            cell = col_rect(first_stat, y, summary_h, span=len(STATS))
            _cell_rect(painter, cell, TOTALS_BG)
            word = "in the game" if i18n.language() == i18n.EN else "en el juego"
            _text(painter, cell, f"{sum(s.lob for s in t.states)} {word}", FONT_CELL, True)
        y += summary_h


def _draw_play_cell(painter: QPainter, rect: QRectF, t: _Team, batter, slot: int,
                    inning: int) -> None:
    state = cell_state(t.team, t.states, batter, slot, inning)
    _cell_rect(painter, rect)
    if state in (CELL_SKIPPED, CELL_INACTIVE, CELL_NOT_NEEDED):
        painter.fillRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                         QBrush(SKIPPED, Qt.BrushStyle.BDiagPattern))
        return
    if state == CELL_NEXT_INNING:
        _text(painter, rect, f"→ {i18n.inning(t.states[inning - 1].inning + 1)}", FONT_PLAY, True,
              NEXT_INNING)
        return
    if state not in (CELL_PLAYED, CELL_PINCH_RUN):
        return

    is_runner = state == CELL_PINCH_RUN
    play = pinch_run_play(t.team, batter, slot, inning) if is_runner else batter.plays[inning]
    inning_state = t.states[inning - 1]
    main = play.label() + (str(play.rbi).translate(SUPERSCRIPT) if play.rbi else "")
    if not is_runner and t.team.pinch_runner_of(slot, play) is not None:
        # Bateador con corredor emergente: corrido hasta donde entró el corredor.
        steals = play.batter_steals()
        extra = ["SB" + "·".join(STEAL_SHORT[b] for b in sorted(steals))] if steals else []
        extra.append(PINCH_MARK)
        info = DiamondInfo(play.pinch_base, False, False, False, frozenset(steals))
        _draw_cell_content(painter, rect, main, extra, info)
        return
    if is_runner:
        # Corredor emergente: sin turno al bat; su corrido desde la base donde entró.
        main = PINCH_MARK
        steals, start = play.runner_steals(), play.pinch_base
    else:
        steals, start = play.stolen_bases, 0
    stranded = play.on_base and inning_state.complete
    extra = []
    if steals:
        extra.append("SB" + "·".join(STEAL_SHORT[b] for b in sorted(steals)))
    if play.dp_out:
        extra.append(play.dp_label(inning_state.dp_outs.get(slot)))
    if play.pickoff_label():
        extra.append(play.pickoff_label())
    if play.tag_out_label():
        extra.append(play.tag_out_label())
    if stranded:
        extra.append("LOB")
    info = None if play.batter_out else DiamondInfo(  # outs del bateador: sin diamante
        play.reached, play.scored, play.out_on_base or play.dp_out, stranded,
        frozenset(steals), start)
    _draw_cell_content(painter, rect, main, extra, info)


def _draw_cell_content(painter: QPainter, rect: QRectF, main: str, extra: list[str],
                       info: DiamondInfo | None) -> None:
    """Diamante (si hay) a la izquierda; jugada y, debajo, la 2ª línea."""
    text_rect = rect.adjusted(2, 1, -2, -1)
    if info is not None:
        size = min(rect.height() - 8, 14.0)  # diamante más chico: más lugar para el texto
        d = QRectF(rect.left() + 2, rect.center().y() - size / 2, size, size)
        paint_diamond(painter, d, info, PRINT_COLORS)
        text_rect = rect.adjusted(size + 4, 1, -1, -1)
    main, extra = i18n.play_text(main), [i18n.play_text(e) for e in extra]
    if extra:
        half = text_rect.height() / 2
        _text(painter, QRectF(text_rect.left(), text_rect.top(), text_rect.width(), half + 1),
              main, FONT_PLAY, True, fit=True)
        _text(painter, QRectF(text_rect.left(), text_rect.top() + half - 1, text_rect.width(), half),
              " ".join(extra), FONT_PLAY_EXTRA, color=MUTED, fit=True)
    else:
        _text(painter, text_rect, main, FONT_PLAY, True, fit=True)


# ------------------------------------------------------------------ glosario
# Abreviaturas de las jugadas y de lo que se anota en la casilla. La abreviatura
# sale en el idioma elegido (``_glossary_abbr``); la descripción, en español.
def _glossary_sections() -> list[tuple[str, list[tuple[str, str]]]]:
    names = i18n.PLAY_NAMES[i18n.ES]

    def plays(codes):
        return [(c, names[c]) for c in codes]

    return [
        ("Hit", plays(HITS)),
        ("Embasado", plays(ON_BASE)),
        ("Out", plays(OUTS)),
        ("Otro", plays(OTHER)),
        ("En la casilla", [
            ("6-3", "Secuencia de fildeo: quién fildea y a quién tira (shortstop a primera)"),
            ("3U", "Out desatendido: el mismo fildeador hace el out"),
            ("F8", "Elevado o línea (L7): la posición de quien la atrapa va junto a la letra"),
            ("SB", "Base robada (SB2·3 = robó 2da y 3ra; H = home)"),
            ("PK", "Out por revire (pickoff), con la secuencia del tiro (PK\u00a01-3)"),
            ("PC", "Out en pisa y corre, con el tiro del jardinero (PC\u00a07-2)"),
            ("DP①", "Corredor out en el doble play; el círculo es el número de out"),
            ("FC②", "Corredor out en la bola ocupada; el círculo es el número de out"),
            ("CE", "Corredor emergente"),
            ("LOB", "Quedó en base al terminar la entrada"),
            ("RBI", "Carreras producidas por el bateador"),
        ]),
        ("Posiciones", [(p, FIELDERS[p][0].upper() + FIELDERS[p][1:]) for p in FIELDERS]),
    ]


def _glossary_abbr(abbr: str) -> str:
    """Abreviatura en el idioma elegido (RO / GO, BR / SB, CE / PR...)."""
    if abbr in i18n.ES_CODES or abbr in i18n.EN_CODES:
        return i18n.code(abbr)
    return i18n.play_text(abbr)


def glossary_file_name() -> str:
    return f"glosario_jugadas_{i18n.language()}.pdf"


def export_glossary(path: str | Path) -> Path:
    """PDF (carta vertical) con el glosario de las jugadas: abreviatura en el
    idioma elegido y descripción en español."""
    path = Path(path)
    writer = QPdfWriter(str(path))
    writer.setResolution(RESOLUTION)
    writer.setTitle("Glosario de jugadas")
    writer.setCreator(APP_NAME)
    writer.setPageLayout(QPageLayout(
        QPageSize(QPageSize.PageSizeId.Letter),
        QPageLayout.Orientation.Portrait,
        QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM),
        QPageLayout.Unit.Millimeter,
    ))
    painter = QPainter(writer)
    try:
        area = QRectF(writer.pageLayout().paintRectPixels(RESOLUTION))
        area.moveTo(0, 0)
        _draw_glossary(painter, area, datetime.now())
    finally:
        painter.end()
    return path


GLOSSARY_ROW_H = 17.0
GLOSSARY_ABBR_W = 46.0
GLOSSARY_GAP = 18.0  # entre las dos columnas
GLOSSARY_FONT = 8.5     # descripción
GLOSSARY_LANGUAGES = {i18n.ES: "español", i18n.EN: "inglés"}


def _draw_glossary(painter: QPainter, area: QRectF, printed_at: datetime) -> None:
    left = Qt.AlignmentFlag.AlignLeft
    y = _draw_page_header(painter, QRectF(area.left(), area.top(), area.width(), 16)) + 10
    _text(painter, QRectF(area.left(), y, area.width(), 24), "Glosario de jugadas", 16, True,
          align=left)
    y += 26
    _text(painter, QRectF(area.left(), y, area.width(), 14),
          f"Abreviaturas en {GLOSSARY_LANGUAGES[i18n.language()]}", 9, color=MUTED, align=left)
    y += 24
    # Resultados del bateador a la izquierda; anotaciones y posiciones a la derecha.
    sections = _glossary_sections()
    col_w = (area.width() - GLOSSARY_GAP) / 2
    for i, column in enumerate((sections[:4], sections[4:])):
        x = area.left() + i * (col_w + GLOSSARY_GAP)
        cy = y
        for caption, rows in column:
            cy = _draw_glossary_section(painter, QRectF(x, cy, col_w, 0), caption, rows) + 12
    footer_h = 18
    _draw_footer(painter, QRectF(area.left(), area.bottom() - footer_h, area.width(), footer_h),
                 printed_at, spanish=True)


def _draw_glossary_section(painter: QPainter, rect: QRectF, caption: str,
                           rows: list[tuple[str, str]]) -> float:
    """Título de la sección y un renglón por abreviatura. Regresa la ``y`` final."""
    left = Qt.AlignmentFlag.AlignLeft
    y = rect.top()
    band = QRectF(rect.left(), y, rect.width(), GLOSSARY_ROW_H + 1)
    _cell_rect(painter, band, HEADER_BG)
    _text(painter, band.adjusted(6, 0, -6, 0), caption, 10, True, align=left)
    y = band.bottom()
    font = _font(GLOSSARY_FONT)
    wrap = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
               | Qt.TextFlag.TextWordWrap)
    text_w = rect.width() - GLOSSARY_ABBR_W - 6
    for abbr, description in rows:
        text = i18n.play_text(description)  # ejemplos: BR2·3 / SB2·3
        # Las descripciones largas pasan a un 2º renglón (la fila crece).
        painter.setFont(font)  # se mide con el painter: la resolución del PDF
        needed = painter.boundingRect(QRectF(0, 0, text_w, 1000), wrap, text).height()
        row = QRectF(rect.left(), y, rect.width(), max(GLOSSARY_ROW_H, needed + 5))
        _cell_rect(painter, row)
        _text(painter, QRectF(row.left() + 6, y, GLOSSARY_ABBR_W - 6, row.height()),
              _glossary_abbr(abbr), 9, True, align=left)
        painter.setFont(font)
        painter.setPen(INK)
        painter.drawText(QRectF(row.left() + GLOSSARY_ABBR_W, y, text_w, row.height()), wrap, text)
        y = row.bottom()
    return y
