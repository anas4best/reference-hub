<div align="center">
  <img src="assets/branding/reference_hub_banner.png" alt="Reference Hub — Your Engineering Knowledge Workspace" width="100%">
</div>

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
- Open **Study** in the reader for the document’s Contents, Bookmarks and Search tabs. The same button is available in Full Screen.
- Expand the Contents tree and select an entry to jump to its PDF page. PDFs without a built-in outline show an empty-state message.
- In Bookmarks, save the current page, select a bookmark to visit it, or remove the selected bookmark. Bookmarks are independent of automatic reading progress.
- Search the open PDF from the Search tab or with **Ctrl+F**. Select a result or use the previous and next result buttons. Matches are highlighted on the page while search results are available.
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

Bookmarks are stored per reference in the `bookmarks` table. The table is created automatically when an existing library is opened. Search uses the PDF’s extracted text and highlights matching word bounds. Contents requires PyMuPDF. Search can also use the existing Poppler fallback, which may be slower on large PDFs. Image-only pages require OCR before their text can be searched.

Password-protected PDFs prompt for a password when opened. Encrypted documents that cannot be authenticated, missing files, and unreadable PDFs show a clear error in the app.

If installing PyMuPDF is unavailable on your network, install Poppler on Ubuntu with `sudo apt install poppler-utils`; Reference Hub will use it automatically.

## Study workspace

Open **Reading Analytics** in the sidebar to review activity, reference and subject breakdowns, and daily or weekly goals. Select a time range and switch the chart between daily, weekly, and monthly views. Select a reference in the table to mark it completed or return it to reading. Completion is explicit.

Tracking begins when a rendered PDF is interacted with in the foreground. The default inactivity limit is two minutes and can be changed on the analytics page. Checkpoints are saved during reading and interrupted sessions end at their last checkpoint. Historical reading positions do not supply historical activity. Pages read count each page once per session. Reference coverage counts distinct pages across sessions and is separate from the current position and document length. Daily averages include days without activity in the selected range. Weeks begin on Monday.

Open **Personal Notes** to browse notes by subject or reference. In the reader, choose **Notes** to open a resizable side-by-side plain-text editor, including in Full Screen. **New** in the reader associates the note with the current page. Select **Go to PDF page** to navigate explicitly. The divider position is remembered when the panel or reader closes.

Notes are UTF-8 `.txt` files under the application-data directory’s `Notes/` folder, with subject and reference subdirectories. SQLite stores their metadata and stable associations. Existing `.md` notes are copied verbatim to `.txt` on startup and their original files remain as recovery copies. If migration fails, the original mapping is retained and migration is retried on the next start. Existing formatting characters are displayed as ordinary text. Editing is autosaved after a short pause. If a file changes externally, Reference Hub preserves the local draft and offers a copy or reload. Deleting a library reference leaves its personal notes available in the workspace.

## Application icon and launchers

The supplied artwork is preserved in `assets/icons/reference-hub-master.png`. The application uses the generated PNG sizes for Qt and Linux. Windows `.ico` and macOS `.icns` files are also included in `assets/icons/` for distribution.

On Linux, install the per-user application menu launcher and matching hicolor icons from the project directory with the environment activated.

```bash
python scripts/install_linux_desktop.py
```

The launcher points to this checkout and Python environment. Run the command again after moving either one. If an existing Reference Hub launcher differs, inspect it before using `--replace`.

On Windows, create a desktop shortcut after setting up `.venv` with the project dependencies.

```powershell
.\packaging\windows\install-shortcut.ps1
```

Use `-Python` to select another `pythonw.exe`. Use `-Replace` only when replacing an existing Reference Hub shortcut.

For a future PyInstaller distribution, include the `assets` directory and specify the platform icon. Install PyInstaller separately in the build environment. Example Windows and macOS builds follow.

```powershell
python -m PyInstaller --windowed --name ReferenceHub --icon assets/icons/reference-hub.ico --add-data "assets;assets" main.py
```

```bash
python -m PyInstaller --windowed --name ReferenceHub --icon assets/icons/reference-hub.icns --add-data "assets:assets" main.py
```

The generated assets are checked in. To regenerate them from the master, install Pillow in a development environment and run `python scripts/generate_icons.py`.

## Run tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
