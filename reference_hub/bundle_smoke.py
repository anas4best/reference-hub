"""Exercise a native distribution with isolated temporary application data."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback


def run() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="reference-hub-smoke-") as directory:
            root = Path(directory)
            # Set these before opening the library, including the legacy Windows path.
            os.environ["XDG_DATA_HOME"] = str(root / "xdg")
            os.environ["LOCALAPPDATA"] = str(root / "local")

            import pymupdf
            from PySide6.QtWidgets import QApplication
            from reference_hub.app_icon import application_icon
            from reference_hub.ui.main_window import MainWindow

            pdf = root / "Study sample.pdf"
            with pymupdf.open() as document:
                page = document.new_page()
                page.insert_text((50, 80), "Control systems study")
                document.set_toc([[1, "Control systems", 1]])
                document.save(str(pdf))

            app = QApplication.instance() or QApplication([sys.argv[0]])
            assert not application_icon().isNull(), "Bundled application icon is missing"
            window = MainWindow()
            window.show()
            try:
                reference_id = window.database.add_reference(
                    "Smoke test", pdf, window.database.categories()[0]["id"]
                )
                window._open_reference(reference_id)
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    app.processEvents()
                    label = window._reader_image
                    if (not window._render_job_active and label and label.has_page_geometry
                            and label.pixmap() and not label.pixmap().isNull()):
                        break
                    time.sleep(0.01)
                else:
                    raise RuntimeError("The bundled reader did not render the sample PDF")

                executable = ([sys.executable] if getattr(sys, "frozen", False) else
                              [sys.executable, str(Path(__file__).resolve().parents[1] / "main.py")])
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                for operation in ("outline", "search"):
                    request = {"operation": operation, "path": str(pdf), "query": "control"}
                    result = subprocess.run(
                        [*executable, "--pdf-study-worker"], input=json.dumps(request) + "\n",
                        capture_output=True, text=True, timeout=60, creationflags=flags,
                    )
                    if result.returncode:
                        raise RuntimeError(f"Study worker failed: {result.stderr or result.stdout}")
                    messages = [json.loads(line) for line in result.stdout.splitlines()]
                    expected = "outline" if operation == "outline" else "matches"
                    if not any(message.get("type") == expected for message in messages):
                        raise RuntimeError(f"Study worker returned no {expected}: {messages}")
            finally:
                window.close()
                window._render_pool.waitForDone(8000)
            print("Reference Hub bundle smoke test passed.")
            return 0
    except Exception:
        traceback.print_exc()
        return 1
