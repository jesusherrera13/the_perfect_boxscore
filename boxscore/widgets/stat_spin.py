"""Campo numérico compacto para capturar estadísticas."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QSpinBox, QWidget


class StatSpinBox(QSpinBox):
    """Campo numérico (0-99) con flechitas para subir/bajar con el mouse.

    - Flechitas del campo, flechas ↑/↓ del teclado o rueda del mouse: +1 / -1.
    - La rueda solo cambia el valor si el campo tiene el foco (clic primero);
      así, al desplazar la tabla con la rueda no se alteran valores por error.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setRange(0, 99)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()  # deja que la tabla haga scroll
