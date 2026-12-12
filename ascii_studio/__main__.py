import sys

from PySide6.QtWidgets import QApplication

from .window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('ASCII Studio')
    app.setOrganizationName('ascii-studio')
    app.setDesktopFileName('ascii-studio')
    w = MainWindow(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    return app.exec()


sys.exit(main())
