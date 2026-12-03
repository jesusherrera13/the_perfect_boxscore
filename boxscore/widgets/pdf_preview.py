"""Ventana de vista previa del PDF (Scoreboard / Scorecard).

El PDF se genera en un archivo temporal y se muestra tal cual quedará; con
"Guardar PDF..." se copia ese mismo archivo a donde elija el usuario.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class PdfPreviewWindow(QDialog):
    def __init__(self, pdf_path: Path, title: str, on_save: Callable[[], None],
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"{title} · Vista previa")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.pdf_path = pdf_path

        # Se carga desde memoria: el archivo no queda bloqueado (Windows) y se
        # puede reescribir o borrar con la ventana abierta.
        self._buffer = QBuffer(self)
        self._buffer.setData(QByteArray(pdf_path.read_bytes()))
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.document = QPdfDocument(self)
        self.document.load(self._buffer)
        self.view = QPdfView(self)
        self.view.setDocument(self.document)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)

        self.caption = caption = QLabel(f"<b>{title}</b> · {self.document.pageCount()} páginas")
        self.fit_button = QPushButton("Página completa", checkable=True)
        self.fit_button.setToolTip("Alternar entre ajustar al ancho y ver la página completa")
        self.fit_button.toggled.connect(self._toggle_fit)
        self.save_button = QPushButton("Guardar PDF...", objectName="primaryButton")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(on_save)
        close_button = QPushButton("Cerrar")
        close_button.clicked.connect(self.close)

        bar = QHBoxLayout()
        bar.addWidget(caption)
        bar.addStretch(1)
        bar.addWidget(self.fit_button)
        bar.addWidget(self.save_button)
        bar.addWidget(close_button)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.view, 1)
        self.resize(1100, 850)

    def mark_saved(self, path: str) -> None:
        """Avisa en la ventana dónde quedó guardado."""
        self.caption.setText(f"{self.caption.text()} · Guardado en {path}")

    def _toggle_fit(self, whole_page: bool) -> None:
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView if whole_page
                              else QPdfView.ZoomMode.FitToWidth)
