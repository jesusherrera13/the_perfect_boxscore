"""Iconos monocromáticos dibujados con QPainter (escoba, anterior, siguiente).

Se dibujan en vez de usar emoji para que salgan en un solo color (los emoji de
Windows se pintan a color) y combinen con el texto de cada botón.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

SIZE = 64  # se dibuja grande y Qt lo reduce al tamaño del botón

DISABLED_COLOR = "#4a5563"


def _broom(p: QPainter, color: QColor) -> None:
    pen = QPen(color, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(50, 8), QPointF(30, 34))            # palo
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    bristles = QPainterPath()                               # cepillo
    bristles.moveTo(25, 29)
    bristles.lineTo(38, 39)
    bristles.lineTo(30, 58)
    bristles.lineTo(8, 46)
    bristles.closeSubpath()
    p.drawPath(bristles)
    p.setPen(QPen(QColor(0, 0, 0, 0), 0))
    # Rayas del cepillo (huecos transparentes)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    p.setPen(QPen(Qt.GlobalColor.black, 2.5))
    p.drawLine(QPointF(22, 43), QPointF(16, 50))
    p.drawLine(QPointF(28, 46), QPointF(23, 54))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)


def _skip(p: QPainter, color: QColor, forward: bool) -> None:
    """⏭ (forward) o ⏮: dos triángulos y una barra."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    tri = [QPolygonF([QPointF(10, 14), QPointF(30, 32), QPointF(10, 50)]),
           QPolygonF([QPointF(28, 14), QPointF(48, 32), QPointF(28, 50)])]
    bar = QRectF(48, 14, 6, 36)
    if not forward:  # espejo horizontal
        p.translate(SIZE, 0)
        p.scale(-1, 1)
    for t in tri:
        p.drawPolygon(t)
    p.drawRect(bar)


def _undo(p: QPainter, color: QColor) -> None:
    """Flecha curva hacia la izquierda (deshacer)."""
    pen = QPen(color, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    arc = QPainterPath()
    arc.moveTo(18, 24)
    arc.lineTo(36, 24)
    arc.cubicTo(60, 24, 60, 54, 36, 54)
    arc.lineTo(22, 54)
    p.drawPath(arc)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPolygon(QPolygonF([QPointF(6, 24), QPointF(24, 10), QPointF(24, 38)]))


def _triangle(p: QPainter, color: QColor, up: bool) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    pts = [(32, 12), (54, 50), (10, 50)] if up else [(10, 14), (54, 14), (32, 52)]
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _side(p: QPainter, color: QColor, left: bool) -> None:
    """Triángulo hacia la izquierda (◀) o la derecha (▶)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    pts = [(46, 10), (46, 54), (14, 32)] if left else [(18, 10), (18, 54), (50, 32)]
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _swap(p: QPainter, color: QColor) -> None:
    """Sustitución: flecha que entra (→, arriba) y flecha que sale (←, abajo)."""
    pen = QPen(color, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(8, 20), QPointF(44, 20))
    p.drawLine(QPointF(20, 44), QPointF(56, 44))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPolygon(QPolygonF([QPointF(58, 20), QPointF(40, 8), QPointF(40, 32)]))
    p.drawPolygon(QPolygonF([QPointF(6, 44), QPointF(24, 32), QPointF(24, 56)]))


def _cross(p: QPainter, color: QColor) -> None:
    p.setPen(QPen(color, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(14, 14), QPointF(50, 50))
    p.drawLine(QPointF(50, 14), QPointF(14, 50))


def _stats(p: QPainter, color: QColor) -> None:
    """Estadísticas: gráfica de barras sobre una línea base."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for x, top in ((10, 34), (26, 14), (42, 24)):
        p.drawRoundedRect(QRectF(x, top, 12, 50 - top), 2, 2)
    p.drawRect(QRectF(6, 52, 52, 5))


def _columns(p: QPainter, color: QColor, inward: bool) -> None:
    """Vista del scorecard: flechas hacia el centro (→|←, compacta: oculta
    columnas) o hacia fuera (←|→, completa: muestra todas las entradas)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawRect(QRectF(29, 10, 6, 44))  # columna central
    if inward:
        tips = [[(6, 18), (6, 46), (24, 32)], [(58, 18), (58, 46), (40, 32)]]
    else:
        tips = [[(22, 18), (22, 46), (4, 32)], [(42, 18), (42, 46), (60, 32)]]
    for pts in tips:
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _page(p: QPainter, color: QColor) -> None:
    """Hoja con la esquina doblada (contorno)."""
    pen = QPen(color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    page = QPainterPath()
    page.moveTo(14, 6)
    page.lineTo(40, 6)
    page.lineTo(52, 18)
    page.lineTo(52, 58)
    page.lineTo(14, 58)
    page.closeSubpath()
    p.drawPath(page)
    p.drawPolyline(QPolygonF([QPointF(40, 6), QPointF(40, 18), QPointF(52, 18)]))


def _new_game(p: QPainter, color: QColor) -> None:
    """Nuevo juego: hoja en blanco con un +."""
    _page(p, color)
    p.setPen(QPen(color, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(33, 28), QPointF(33, 48))
    p.drawLine(QPointF(23, 38), QPointF(43, 38))


def _pdf_scoreboard(p: QPainter, color: QColor) -> None:
    """PDF Scoreboard: hoja con renglones (jugadores y estadísticas)."""
    _page(p, color)
    p.setPen(QPen(color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y in (28, 37, 46):
        p.drawLine(QPointF(21, y), QPointF(45, y))


def _pdf_scorecard(p: QPainter, color: QColor) -> None:
    """PDF Scorecard: hoja con una cuadrícula (casillas por entrada)."""
    _page(p, color)
    p.setPen(QPen(color, 3))
    for y in (26, 36, 46):
        p.drawLine(QPointF(20, y), QPointF(46, y))
    for x in (28, 37):
        p.drawLine(QPointF(x, 22), QPointF(x, 50))


def _glossary(p: QPainter, color: QColor) -> None:
    """Glosario: hoja con una lista (viñeta y renglón por abreviatura)."""
    _page(p, color)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for y in (28, 37, 46):
        p.drawRect(QRectF(19, y - 3, 6, 6))
    p.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y in (28, 37, 46):
        p.drawLine(QPointF(30, y), QPointF(45, y))


def _board(p: QPainter, color: QColor, rect: QRectF) -> None:
    """Contorno de la ventana del marcador."""
    p.setPen(QPen(color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect, 5, 5)


def _rows(p: QPainter, color: QColor, x0: float, x1: float, ys) -> None:
    p.setPen(QPen(color, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y in ys:
        p.drawLine(QPointF(x0, y), QPointF(x1, y))


def _obs_linescore(p: QPainter, color: QColor) -> None:
    """Marcador Linescore: dos equipos con una casilla por entrada."""
    _board(p, color, QRectF(4, 14, 56, 36))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for y in (22, 36):
        p.drawRoundedRect(QRectF(10, y, 14, 7), 2, 2)  # nombre
        for x in range(28, 56, 7):
            p.drawRect(QRectF(x, y, 4, 7))             # entradas


def _obs_score(p: QPainter, color: QColor) -> None:
    """Marcador Default: dos equipos y la situación en columnas a la derecha."""
    _board(p, color, QRectF(4, 14, 56, 36))
    _rows(p, color, 11, 34, (25, 39))
    p.setPen(QPen(color, 2))
    p.drawLine(QPointF(41, 19), QPointF(41, 45))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPolygon(QPolygonF([QPointF(50, 25), QPointF(55, 32), QPointF(50, 39), QPointF(45, 32)]))


def _obs_slim(p: QPainter, color: QColor) -> None:
    """Marcador Slim: una sola línea."""
    _board(p, color, QRectF(4, 22, 56, 20))
    _rows(p, color, 11, 22, (32,))
    _rows(p, color, 34, 40, (32,))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(QPointF(51, 32), 3.5, 3.5)


def _pencil(p: QPainter, color: QColor) -> None:
    """Editar: lápiz en diagonal (cuerpo, punta y la línea que escribe)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    body = QPolygonF([QPointF(42, 8), QPointF(56, 22), QPointF(24, 54), QPointF(10, 40)])
    p.drawPolygon(body)
    p.drawPolygon(QPolygonF([QPointF(8, 44), QPointF(20, 56), QPointF(4, 60)]))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    p.setPen(QPen(Qt.GlobalColor.black, 3))
    p.drawLine(QPointF(36, 14), QPointF(50, 28))  # separa la goma del cuerpo
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)


def _more(p: QPainter, color: QColor) -> None:
    """Menú del renglón: tres puntos en vertical (⋮)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for y in (14, 32, 50):
        p.drawEllipse(QPointF(32, y), 5.5, 5.5)


def _plus(p: QPainter, color: QColor) -> None:
    p.setPen(QPen(color, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(32, 12), QPointF(32, 52))
    p.drawLine(QPointF(12, 32), QPointF(52, 32))


def _players(p: QPainter, color: QColor) -> None:
    """Roster: dos jugadores (cabeza y hombros)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for x, y, scale in ((45, 20, 0.8), (24, 22, 1.0)):
        body = QPainterPath()
        body.addEllipse(QPointF(x, y), 10 * scale, 10 * scale)
        body.addRoundedRect(QRectF(x - 18 * scale, y + 14 * scale, 36 * scale, 20 * scale), 9, 9)
        p.drawPath(body)


_DRAW = {
    "more": _more,
    "plus": _plus,
    "players": _players,
    "stats": _stats,
    "new_game": _new_game,
    "pdf_scoreboard": _pdf_scoreboard,
    "pdf_scorecard": _pdf_scorecard,
    "glossary": _glossary,
    "obs_score": _obs_score,
    "obs_linescore": _obs_linescore,
    "obs_slim": _obs_slim,
    "compact": lambda p, c: _columns(p, c, inward=True),
    "expand": lambda p, c: _columns(p, c, inward=False),
    "up": lambda p, c: _triangle(p, c, up=True),
    "down": lambda p, c: _triangle(p, c, up=False),
    "swap": _swap,
    "left": lambda p, c: _side(p, c, left=True),
    "right": lambda p, c: _side(p, c, left=False),
    "remove": _cross,
    "edit": _pencil,
    "undo": _undo,
    "redo": lambda p, c: (p.translate(SIZE, 0), p.scale(-1, 1), _undo(p, c)),
    "clear": _broom,
    "prev": lambda p, c: _skip(p, c, forward=False),
    "next": lambda p, c: _skip(p, c, forward=True),
}


def _pixmap(kind: str, color: str) -> QPixmap:
    pix = QPixmap(SIZE, SIZE)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _DRAW[kind](p, QColor(color))
    p.end()
    return pix


def make_icon(kind: str, color: str) -> QIcon:
    """Icono ``kind`` ("clear", "undo", "redo", "prev", "next", "up", "down", "swap", "remove", "edit", "left", "right", "stats", "compact", "expand", "more", "plus", "players") en ``color``; gris al deshabilitarse."""
    icon = QIcon()
    icon.addPixmap(_pixmap(kind, color), QIcon.Mode.Normal)
    icon.addPixmap(_pixmap(kind, DISABLED_COLOR), QIcon.Mode.Disabled)
    return icon
