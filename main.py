import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from boxscore.main_window import MainWindow
from boxscore.storage import GameStorage
from boxscore.style import load_fonts, load_stylesheet


def main() -> int:
    app = QApplication(sys.argv)
    load_fonts()  # antes de crear widgets: la ꓘ en Linux (ver style.load_fonts)
    app.setStyle("Fusion")
    app.setStyleSheet(load_stylesheet())
    window = MainWindow(GameStorage())
    window.show()

    def start() -> None:
        # Primero el login: el marcador va siempre encima y lo podría tapar.
        window.start_session()
        window.open_default_scoreboard()  # marcador OBS "Default"

    QTimer.singleShot(0, start)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
