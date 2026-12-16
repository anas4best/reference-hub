"""Launch Reference Hub."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from reference_hub.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Reference Hub")
    app.setOrganizationName("Reference Hub")
    app.setApplicationDisplayName("Reference Hub")
    app.setStyle("Fusion")

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
