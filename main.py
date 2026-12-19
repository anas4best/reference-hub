"""Launch Reference Hub ."""

from __future__ import annotations

import sys
import sqlite3

from PySide6.QtWidgets import QApplication, QMessageBox

from reference_hub.app_icon import APP_ID, application_icon, set_windows_app_id
from reference_hub.ui.main_window import MainWindow


def main() -> int:
    if "--pdf-sync-worker" in sys.argv:
        from reference_hub.services.native_pdf_worker import main as sync_main

        return sync_main()
    if "--pdf-study-worker" in sys.argv:
        from reference_hub.services.pdf_study_worker import main as worker_main

        return worker_main()
    if "--bundle-smoke-test" in sys.argv:
        from reference_hub.bundle_smoke import run

        return run()
    set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Reference Hub")
    app.setOrganizationName("Reference Hub")
    app.setApplicationDisplayName("Reference Hub")
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(application_icon())
    app.setStyle("Fusion")

    try:
        window = MainWindow()
    except (OSError, sqlite3.Error) as error:
        QMessageBox.critical(None, "Reference Hub couldn't open its data",
                             f"Your data couldn't be opened or safely migrated.\n\n{error}")
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
