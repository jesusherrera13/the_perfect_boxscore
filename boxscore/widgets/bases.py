"""Mini diamante con las bases ocupadas (marcador OBS y datos del partido)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

BASE_ON = QColor("#f5c46b")
BASE_OFF = QColor("#4a5563")


class BasesWidget(QWidget):
    """Mini diamante con las bases ocupadas rellenas."""

    SIZE = 34

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.bases: frozenset[int] = frozenset()
        self.setFixedSize(self.sizeHint())

    def sizeHint(self) -> QSize:
        return QSize(self.SIZE + 6, self.SIZE)

    def set_bases(self, bases: frozenset[int]) -> None:
        self.bases = bases
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = 7.0  # medio lado (en diagonal) de cada base
        centers = {
            1: QPointF(w / 2 + 11, h / 2 + 4),
            2: QPointF(w / 2, h / 2 - 7),
            3: QPointF(w / 2 - 11, h / 2 + 4),
        }
        for base, c in centers.items():
            occupied = base in self.bases
            poly = QPolygonF([c + QPointF(0, -r), c + QPointF(r, 0), c + QPointF(0, r), c + QPointF(-r, 0)])
            painter.setPen(QPen(BASE_ON if occupied else BASE_OFF, 1.6))
            painter.setBrush(BASE_ON if occupied else Qt.BrushStyle.NoBrush)
            painter.drawPolygon(poly)
