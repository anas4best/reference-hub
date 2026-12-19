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

                from reference_hub.services.native_pdf_sync import PREFIX, has_pending
                geometry = window.active_document.text_geometry(1)
                if not geometry.words:
                    raise RuntimeError("The packaged sample PDF has no selectable text")
                word = geometry.words[0]
                annotation_id = window.database.add_annotation(
                    reference_id, 1, "highlight", word.text, word.text, "yellow",
                    [(word.x0, word.y0, word.x1, word.y1)],
                )
                window._refresh_current_page_annotations()
                if not window._pdf_sync.flush(reference_id):
                    raise RuntimeError("The packaged app could not save annotations into the original PDF")
                with pymupdf.open(str(pdf)) as document:
                    page = document[0]
                    native = [annotation for annotation in page.annots() or ()
                              if annotation.info.get("id", "").startswith(PREFIX)]
                    if len(native) != 1 or native[0].type[1] != "Highlight":
                        raise RuntimeError("The original PDF does not contain the saved native highlight")
                if has_pending(window.database, reference_id):
                    raise RuntimeError("The packaged app left its highlight pending")

                # Repeated saves must update the original file without accumulating
                # persistent PDF copies next to it.
                for color in ("green", "blue", "yellow"):
                    window.database.update_annotation(reference_id, annotation_id, color=color)
                    window._refresh_current_page_annotations()
                    if not window._pdf_sync.flush(reference_id):
                        raise RuntimeError("The packaged app could not update the native highlight")
                window.database.delete_annotation(reference_id, annotation_id)
                window._refresh_current_page_annotations()
                if not window._pdf_sync.flush(reference_id):
                    raise RuntimeError("The packaged app could not delete the native highlight")
                artifacts = list(root.rglob("*"))
                pdf_files = [path for path in artifacts if path.is_file() and path.suffix.lower() == ".pdf"]
                backup_files = [path for path in artifacts
                                if "backup" in path.name.lower() or ".bak" in path.name.lower()]
                temp_files = [path for path in artifacts if path.name.startswith(".reference-hub-")]
                if pdf_files != [pdf] or backup_files or temp_files:
                    raise RuntimeError("PDF saves created persistent backup or temporary files")
                with pymupdf.open(str(pdf)) as document:
                    if any(annotation.info.get("id", "").startswith(PREFIX)
                           for page in document for annotation in page.annots() or ()):
                        raise RuntimeError("The deleted native highlight remains in the original PDF")
            finally:
                window.close()
                window._render_pool.waitForDone(8000)
            print("Reference Hub bundle smoke test passed.")
            return 0
    except Exception:
        traceback.print_exc()
        return 1
