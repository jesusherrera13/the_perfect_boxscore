"""Ventana "Game Stats": foto del jugador a la izquierda y, a la derecha, sus
estadísticas del partido (AB, R, H … AVG).

Sigue al bateador del turno activo del equipo y se actualiza sola con cada
jugada. La foto se elige con "Cambiar foto" y se guarda con el partido.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from boxscore.models import Batter, BatterLine

PHOTO_SIZE = (180, 220)  # ancho, alto (px)
IMAGE_FILTER = "Imágenes (*.png *.jpg *.jpeg *.bmp *.webp *.gif)"


class PlayerStatsWindow(QWidget):
    """Foto + tabla de estadísticas del partido de un jugador."""

    def __init__(
        self,
        stats: list[tuple[str, str]],
        stat_text: Callable[[BatterLine, str], str],
        parent: QWidget | None = None,
    ):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("playerStatsWindow")
        self.setWindowTitle("Game Stats · The Perfect Boxscore")
        self.stats, self.stat_text = stats, stat_text
        self.batter: Batter | None = None
        self.on_photo_changed: Callable[[], None] | None = None  # guardar el partido

        # --- Izquierda: foto ---------------------------------------------------
        self.photo = QLabel(objectName="playerPhoto", alignment=Qt.AlignmentFlag.AlignCenter)
        self.photo.setFixedSize(*PHOTO_SIZE)
        self.photo_button = QPushButton("Cambiar foto", objectName="lineupAction")
        self.photo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.photo_button.clicked.connect(self._pick_photo)
        self.remove_photo_button = QPushButton("Quitar foto", objectName="lineupAction")
        self.remove_photo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.remove_photo_button.clicked.connect(lambda: self.set_photo(""))
        photo_buttons = QHBoxLayout()
        photo_buttons.setSpacing(6)
        photo_buttons.addWidget(self.photo_button)
        photo_buttons.addWidget(self.remove_photo_button)
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(self.photo)
        left.addLayout(photo_buttons)
        left.addStretch(1)

        # --- Derecha: nombre y tabla ------------------------------------------
        self.name_label = QLabel(objectName="playerName")
        self.info_label = QLabel(objectName="playerInfo")
        self.table = QTableWidget(1, len(stats), objectName="playerStats")
        self.table.setHorizontalHeaderLabels([h for h, _ in stats])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setDefaultSectionSize(52)
        self.table.verticalHeader().setDefaultSectionSize(40)
        for col in range(len(stats)):
            item = QTableWidgetItem()
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(0, col, item)
        self.table.setFixedSize(
            header.length() + 2 * self.table.frameWidth(),
            header.sizeHint().height() + 40 + 2 * self.table.frameWidth(),
        )
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addStretch(1)
        right.addWidget(self.name_label)
        right.addWidget(self.info_label)
        right.addSpacing(10)
        right.addWidget(self.table)
        right.addStretch(1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(20)
        layout.addLayout(left)
        layout.addLayout(right)
        self.set_player(None)

    # ------------------------------------------------------------------ API
    def set_player(
        self, batter: Batter | None, line: BatterLine | None = None, info: str = ""
    ) -> None:
        """Muestra al jugador (None = sin turno activo)."""
        self.batter = batter
        self.name_label.setText(batter.name or "Sin nombre" if batter else "Sin turno activo")
        self.info_label.setText(info)
        for col, (_, attr) in enumerate(self.stats):
            self.table.item(0, col).setText(self.stat_text(line, attr) if line else "")
        self.photo_button.setEnabled(batter is not None)
        self.remove_photo_button.setEnabled(bool(batter and batter.photo))
        self._show_photo()

    def set_photo(self, path: str) -> None:
        if self.batter is None:
            return
        self.batter.photo = path
        self.remove_photo_button.setEnabled(bool(path))
        self._show_photo()
        if self.on_photo_changed:
            self.on_photo_changed()

    # -------------------------------------------------------------- privados
    def _pick_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Foto del jugador", "", IMAGE_FILTER)
        if path:
            self.set_photo(path)

    def _show_photo(self) -> None:
        pixmap = QPixmap(self.batter.photo) if self.batter and self.batter.photo else QPixmap()
        if pixmap.isNull():
            self.photo.setPixmap(QPixmap())
            self.photo.setText("Sin foto" if self.batter else "")
            return
        # Llena el recuadro (recorta lo que sobra), como una foto de perfil.
        w, h = PHOTO_SIZE
        scaled = pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                               Qt.TransformationMode.SmoothTransformation)
        x, y = (scaled.width() - w) // 2, (scaled.height() - h) // 2
        self.photo.setText("")
        self.photo.setPixmap(scaled.copy(x, y, w, h))
