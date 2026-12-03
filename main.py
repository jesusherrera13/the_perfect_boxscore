import sys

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
    window.open_default_scoreboard()  # marcador OBS "Default", siempre encima
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
