"""Contador de la cuenta (bolas / strikes): círculos como los de los outs; se
marca haciendo clic en los círculos."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from boxscore import i18n

EMPTY_COLOR = QColor("#7d8794")
DISABLED_COLOR = QColor("#4a5563")
DIAMETER, GAP = 16, 5  # px; outs y marcador
COUNT_DIAMETER = 12    # px; bolas y strikes del panel de captura (más compactos)


class Circles(QWidget):
    """Fila de círculos dibujados: los primeros ``value`` van rellenos de color.

    Con ``clickable``, al presionar el círculo N la cuenta queda en N; si ya era
    el último encendido, se apaga (queda en N-1) para poder corregir.
    """

    clicked = Signal(int)  # valor nuevo

    def __init__(self, maximum: int, color: str, clickable: bool = False,
                 parent: QWidget | None = None, diameter: int = DIAMETER):
        super().__init__(parent)
        self.setObjectName("countCircles")
        self.diameter = diameter
        self.maximum = maximum
        self.color = QColor(color)
        self.value = 0
        self.clickable = clickable
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.sizeHint())

    def circle_at(self, x: float) -> int | None:
        """Índice (0..max-1) del círculo en la coordenada x, o None."""
        i = int((x - 1) // (self.diameter + GAP))
        return i if 0 <= i < self.maximum else None

    def circle_center(self, i: int) -> QPointF:
        r = self.diameter / 2
        return QPointF(1 + r + i * (self.diameter + GAP), self.height() / 2)

    def mousePressEvent(self, event) -> None:
        if not (self.clickable and self.isEnabled()
                and event.button() == Qt.MouseButton.LeftButton):
            return super().mousePressEvent(event)
        i = self.circle_at(event.position().x())
        if i is not None:
            self.clicked.emit(i if i + 1 == self.value else i + 1)

    def sizeHint(self) -> QSize:
        d = self.diameter
        return QSize(self.maximum * d + (self.maximum - 1) * GAP + 2, d + 4)

    def filled(self) -> int:
        return self.value

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        r = self.diameter / 2
        for i in range(self.maximum):
            on = i < self.value
            color = (self.color if on else EMPTY_COLOR) if enabled else DISABLED_COLOR
            painter.setPen(QPen(color, 1.8 if self.diameter >= 16 else 1.4))
            painter.setBrush(color if on else Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self.circle_center(i), r - 1, r - 1)


class CountControl(QWidget):
    """``Bolas  ●●○○``: clic en el círculo N deja la cuenta en N (en el último
    encendido, lo apaga)."""

    valueChanged = Signal(int)

    def __init__(self, caption: str, maximum: int, color: str, tip: str = "",
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("countControl")
        i18n.bind(self, tip, "setToolTip")
        self._value = 0
        self._maximum = maximum

        self.caption = i18n.bind(QLabel(objectName="countCaption"), caption)
        self.circles = Circles(maximum, color, clickable=True, diameter=COUNT_DIAMETER)
        self.circles.clicked.connect(self.setValue)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.caption)
        layout.addSpacing(2)
        layout.addWidget(self.circles)
        self._refresh()

    # ------------------------------------------------------------------ API
    def value(self) -> int:
        return self._value

    def maximum(self) -> int:
        return self._maximum

    def setValue(self, value: int) -> None:
        value = max(0, min(self._maximum, value))
        if value == self._value:
            return
        self._value = value
        self._refresh()
        self.valueChanged.emit(value)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.EnabledChange:
            self._refresh()

    # -------------------------------------------------------------- privados
    def _refresh(self) -> None:
        self.circles.value = self._value
        self.circles.update()


OUT_COLOR = "#ff8a80"


class OutsDisplay(QWidget):
    """``Outs  ●○○``: outs que había al llegar el bateador (solo lectura)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("countControl")
        self.caption = i18n.bind(QLabel(objectName="playOuts"), "Outs")
        self.circles = Circles(3, OUT_COLOR, diameter=COUNT_DIAMETER)  # como bolas / strikes
        self._has_outs = True
        self._hidden = False  # ocultos a la fuerza (vista compacta de la principal)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.caption)
        layout.addWidget(self.circles)

    def value(self) -> int:
        return self.circles.value

    def set_outs(self, outs: int | None) -> None:
        """None = sin casilla activa: no se muestran."""
        self._has_outs = outs is not None
        self.setVisible(self._has_outs and not self._hidden)
        self.circles.value = max(0, min(3, outs or 0))
        self.circles.update()

    def set_hidden(self, hidden: bool) -> None:
        """Oculta los outs aunque haya casilla activa (vista compacta: se ven
        debajo del diamante del recuadro de datos)."""
        self._hidden = hidden
        self.setVisible(self._has_outs and not hidden)
