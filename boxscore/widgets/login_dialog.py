"""Modal «Login»: usuario y contraseña de eljuegoperfecto.com."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from boxscore.app_info import SITE_URL
from boxscore.ejp_api import ApiError, EjpClient, Session


class LoginDialog(QDialog):
    """Pide usuario y contraseña y se autentica con ``client``.

    Si el login es correcto, el diálogo se cierra con ``accept()`` y la sesión
    queda en ``self.session`` (y en ``client.session``). ``remember_check`` dice
    si el usuario quiere que la app entre sola la siguiente vez."""

    def __init__(self, client: EjpClient, parent: QWidget | None = None, usuario: str = "",
                 remember: bool = False):
        super().__init__(parent)
        self.setObjectName("loginDialog")
        self.setWindowTitle("Login")
        self.setModal(True)
        self.client = client
        self.session: Session | None = None

        intro = QLabel(f'Inicia sesión con tu cuenta de '
                       f'<a href="{SITE_URL}" style="color:#60a5fa">{SITE_URL}</a>')
        intro.setTextFormat(Qt.TextFormat.RichText)
        intro.setOpenExternalLinks(True)

        self.user_edit = QLineEdit(usuario)
        self.user_edit.setPlaceholderText("Usuario o correo")
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Contraseña")
        form = QFormLayout()
        form.addRow("Usuario", self.user_edit)
        form.addRow("Contraseña", self.password_edit)
        self.remember_check = QCheckBox("Recordar", objectName="rememberCheck")
        self.remember_check.setToolTip("Entrar automáticamente la próxima vez que abras la app")
        self.remember_check.setChecked(remember)
        form.addRow("", self.remember_check)

        self.error_label = QLabel(objectName="loginError")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #f87171;")
        self.error_label.hide()

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Entrar")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        self.buttons.accepted.connect(self.try_login)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)
        self.setMinimumWidth(380)
        (self.password_edit if usuario else self.user_edit).setFocus()

    def show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def try_login(self) -> None:
        usuario = self.user_edit.text().strip()
        password = self.password_edit.text()
        if not usuario or not password:
            self.show_error("Escribe tu usuario y tu contraseña.")
            return
        self.error_label.hide()
        self.buttons.setEnabled(False)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.session = self.client.login(usuario, password)
        except ApiError as exc:
            self.show_error(str(exc))
            self.password_edit.selectAll()
            self.password_edit.setFocus()
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
            self.buttons.setEnabled(True)
        self.password_edit.clear()  # la contraseña no se queda en memoria del widget
        self.accept()
