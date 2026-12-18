"""Launch Reference Hub."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from reference_hub.app_icon import APP_ID, application_icon, set_windows_app_id
from reference_hub.ui.main_window import MainWindow


def main() -> int:
    if "--pdf-study-worker" in sys.argv:
        from reference_hub.services.pdf_study_worker import main as worker_main

        return worker_main()
    set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Reference Hub")
    app.setOrganizationName("Reference Hub")
    app.setApplicationDisplayName("Reference Hub")
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(application_icon())
    app.setStyle("Fusion")

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
