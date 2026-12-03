"""Dibujo del diamante de bases dentro de las casillas del scorecard."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QStyledItemDelegate, QStyleOptionViewItem

# Rol del item donde va el DiamondInfo de la casilla.
DIAMOND_ROLE = Qt.ItemDataRole.UserRole + 1
# Rol que marca la casilla del turno actual (se dibuja con borde).
CURRENT_ROLE = Qt.ItemDataRole.UserRole + 2
CURRENT_BORDER = QColor("#4f8cff")

@dataclass(frozen=True)
class DiamondColors:
    outline: QColor
    path: QColor
    scored: QColor
    scored_fill: QColor
    out: QColor
    stranded: QColor
    stolen: QColor      # tramo ganado con base robada


# Pantalla (tema oscuro)
SCREEN_COLORS = DiamondColors(
    outline=QColor("#3d4855"), path=QColor("#8fc1ff"), scored=QColor("#7ee2a8"),
    scored_fill=QColor(46, 139, 87, 150), out=QColor("#ff8a80"),
    stranded=QColor("#f5b041"), stolen=QColor("#c39bff"),
)
# Impresión / PDF (fondo blanco)
PRINT_COLORS = DiamondColors(
    outline=QColor("#8a939e"), path=QColor("#1f5fbf"), scored=QColor("#1e7d46"),
    scored_fill=QColor(46, 139, 87, 70), out=QColor("#c62828"),
    stranded=QColor("#d98200"), stolen=QColor("#7b3fb8"),
)

DIAMOND_SIZE = 22  # px (alto y ancho del rombo; referencia de los grosores)
SCREEN_DIAMOND_SIZE = 16  # px en las casillas del scorecard en pantalla
PLAY_FONT_SCALE = 1.15    # jugada (1ª línea) respecto a la letra de la tabla
EXTRA_FONT_SCALE = 0.85   # 2ª línea (robos, LOB, PC)


@dataclass(frozen=True)
class DiamondInfo:
    reached: int          # 0 = out en el plato, 1-3 base, 4 = anotó
    scored: bool
    out_on_base: bool
    stranded: bool        # quedó en base al cerrarse la entrada (LOB)
    stolen: frozenset[int] = frozenset()  # bases robadas (2, 3, 4)
    # Base desde la que se dibuja el recorrido (corredor emergente: donde entró).
    start: int = 0


def diamond_points(rect: QRectF) -> list[QPointF]:
    """Home, 1ra, 2da, 3ra (en ese orden)."""
    cx, cy, r = rect.center().x(), rect.center().y(), rect.width() / 2
    return [QPointF(cx, cy + r), QPointF(cx + r, cy), QPointF(cx, cy - r), QPointF(cx - r, cy)]


def paint_diamond(painter: QPainter, rect: QRectF, info: DiamondInfo,
                  colors: DiamondColors = SCREEN_COLORS) -> None:
    c = colors
    k = rect.width() / DIAMOND_SIZE  # grosores proporcionales al tamaño
    points = diamond_points(rect)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    if info.scored:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c.scored_fill)
        painter.drawPolygon(QPolygonF(points))

    # Contorno
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(c.outline, 1.2 * k))
    painter.drawPolygon(QPolygonF(points))

    # Recorrido: home→1ra→2da→3ra→home hasta la base alcanzada
    reached = min(info.reached, 4)
    if reached:
        color = c.scored if info.scored else c.path
        for i in range(min(info.start, reached), reached):
            # El tramo hacia la base i+1 se pinta distinto si esa base fue robada.
            seg = c.stolen if (i + 1) in info.stolen else color
            painter.setPen(QPen(seg, 2.6 * k, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(points[i], points[(i + 1) % 4])

    # Corredor emergente: aro en la base donde entró (si avanzó desde ahí).
    if 1 <= info.start < reached:
        painter.setPen(QPen(c.scored if info.scored else c.path, 1.4 * k))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(points[info.start], 3.0 * k, 3.0 * k)

    # Marca en la base final
    if 1 <= reached <= 3:
        base = points[reached]
        if info.out_on_base:
            _draw_x(painter, base, c.out, k)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(c.stranded if info.stranded else c.path))
            painter.drawEllipse(base, 3.2 * k, 3.2 * k)
    elif reached == 4 and info.out_on_base:
        _draw_x(painter, points[0], c.out, k)
    painter.restore()


def _draw_x(painter: QPainter, center: QPointF, color: QColor, k: float = 1.0) -> None:
    size = 3.5 * k
    painter.setPen(QPen(color, 2.2 * k, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(center + QPointF(-size, -size), center + QPointF(size, size))
    painter.drawLine(center + QPointF(-size, size), center + QPointF(size, -size))


class DiamondDelegate(QStyledItemDelegate):
    """Casilla de entrada: diamante a la izquierda y texto de la jugada a la derecha."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        self._paint_content(painter, option, index)
        if index.data(CURRENT_ROLE):
            painter.save()
            painter.setPen(QPen(CURRENT_BORDER, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(option.rect).adjusted(1, 1, -1, -1))
            painter.restore()

    def _paint_content(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        info = index.data(DIAMOND_ROLE)
        if info is None:
            # Jugadas sin diamante (K, 6-3): misma letra que la 1ª línea con
            # diamante. Totales/LOB traen su propia letra (FontRole) y no cambian.
            opt = QStyleOptionViewItem(option)
            font = QFont(option.font)  # opt.font devuelve una copia en PySide
            font.setPointSizeF(option.font.pointSizeF() * PLAY_FONT_SCALE)
            opt.font = font
            super().paint(painter, opt, index)
            return

        rect = QRectF(option.rect)
        background = index.data(Qt.ItemDataRole.BackgroundRole)
        if background is not None:
            painter.fillRect(rect, background)

        pad = 5
        size = min(SCREEN_DIAMOND_SIZE, rect.height() - 2 * pad)
        diamond_rect = QRectF(rect.left() + pad, rect.center().y() - size / 2, size, size)
        paint_diamond(painter, diamond_rect, info)

        text_rect = rect.adjusted(pad + size + 3, 1, -2, -1)
        foreground = index.data(Qt.ItemDataRole.ForegroundRole)
        painter.save()
        painter.setPen(foreground.color() if foreground is not None else QColor("#e6e8eb"))
        # 1ª línea: la jugada; 2ª (robos, LOB) en letra más chica para que la
        # casilla quepa en una fila compacta.
        main, _, extra = (index.data(Qt.ItemDataRole.DisplayRole) or "").partition("\n")
        main_font = QFont(option.font)
        main_font.setPointSizeF(option.font.pointSizeF() * PLAY_FONT_SCALE)
        extra_font = QFont(option.font)
        extra_font.setPointSizeF(option.font.pointSizeF() * EXTRA_FONT_SCALE)
        center = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap
        width = int(text_rect.width())
        main_h = QFontMetrics(main_font).boundingRect(0, 0, width, 1000, center, main).height()
        extra_h = (
            QFontMetrics(extra_font).boundingRect(0, 0, width, 1000, center, extra).height()
            if extra else 0
        )
        top = text_rect.top() + max(0.0, (text_rect.height() - main_h - extra_h) / 2)
        painter.setFont(main_font)
        painter.drawText(QRectF(text_rect.left(), top, width, main_h), center, main)
        if extra:
            painter.setFont(extra_font)
            painter.drawText(QRectF(text_rect.left(), top + main_h, width, extra_h), center, extra)
        painter.restore()
