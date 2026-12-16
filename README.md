# Reference Hub

Reference Hub is a local-first desktop library for engineering PDFs. It keeps your PDFs where they are, organizes links to them by subject, reads them in the app, and remembers the last page you visited.

## Run on Ubuntu

Python 3.10 or newer is recommended. PySide6 and PyMuPDF are the primary runtime dependencies. When PyMuPDF is unavailable, the app can use the system Poppler tools (`pdfinfo`, `pdftoppm`, and `pdftotext`) for embedded reading and text selection.

```bash
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

The system-site option lets the environment use PySide6 installed by Ubuntu. If PySide6 is not installed systemwide, use plain `python3 -m venv .venv` and install both requirements into the environment.

## Data and files

The SQLite library is created automatically in the user's application-data directory (`~/.local/share/Reference Hub/` on Linux). The app stores each PDF's path and metadata; it never copies, moves, or deletes the original PDF. Removing an entry only removes it from the library.

## Included workflows

- Add PDFs from any local folder and assign a subject.
- Create, rename, and remove empty subjects.
- Search titles and browse by subject.
- Read PDFs in the app with page navigation and zoom.
- Toggle Full Screen from the reader toolbar; use the visible exit button or Esc to leave it.
- Save and restore the last page for each reference.
- Drag across selectable PDF text, then use **Annotate** to add yellow, green, or blue highlights, underlines, and text-attached notes.
- Add notes to a page or drag a rectangle to attach a note to a diagram or equation.
- Review, navigate to, edit, recolor, or remove annotations in the reader's Annotations panel.
- Use the fixed reader tool rail for text selection, word-bounded highlighting, area notes, freehand pen, erasing, and pinned notes; it stays visible in Full Screen.
- Undo and redo annotation additions and erasures with the tool rail or Ctrl+Z / Ctrl+Shift+Z.
- Zoom from 60% to 200% with the reader controls or Ctrl+wheel; Reset returns to 100%.
- Navigate with Left/Right Arrow or Page Up/Page Down. Ctrl+Plus, Ctrl+Minus, Ctrl+0, and F11 provide zoom and Full Screen shortcuts; Esc exits Full Screen.
- Edit metadata and remove library entries without touching source files.
- Adding the same resolved PDF path twice is rejected with the existing library title; separate files may share a title.

Annotations and reading progress are saved in SQLite, scoped by the library reference ID. Annotation rectangles use PDF page coordinates, and the original PDF is never modified. Text selection requires extractable PDF text; scanned image-only pages can still receive page or area notes but don't support text highlights without OCR.

Password-protected PDFs prompt for a password when opened. Encrypted documents that cannot be authenticated, missing files, and unreadable PDFs show a clear error in the app.

If installing PyMuPDF is unavailable on your network, install Poppler on Ubuntu with `sudo apt install poppler-utils`; Reference Hub will use it automatically.

## Run tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
