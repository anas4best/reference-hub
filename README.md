<div align="center">
  <img src="assets/branding/reference_hub_banner.png" alt="Reference Hub banner" width="100%">
</div>

# Reference Hub

Reference Hub is a desktop application for organizing and reading engineering PDF references.

<div align="center">
  <img src="assets/screenshots/reference_hub_dashboard.png" alt="Reference Hub dashboard showing a sample engineering library" width="100%">
</div>

## Features

- Organize PDF references by subject and search the library by title.
- Read PDFs with page navigation, zoom, Full Screen and saved reading progress.
- Browse document contents, bookmarks and search results in the reader.
- Highlight text, draw with the pen, add annotations and review them per reference.
- Write plain-text notes in a resizable panel beside the PDF.
- Review reading activity, set goals and mark references as completed.

Text selection and PDF search require an extractable text layer. The Contents panel uses the PDF’s built-in outline when available.

## Installation

Python 3.10 or newer is recommended. From the project directory on Ubuntu:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

If PySide6 is installed through Ubuntu’s system packages, create the environment with `python3 -m venv --system-site-packages .venv` instead.

PyMuPDF is used for PDF rendering. The reader can fall back to Poppler for rendering and text extraction. On Ubuntu, install it with `sudo apt install poppler-utils` if needed.

## Using the application

- Choose **Add reference** to link a local PDF to a subject.
- Open a reference from **My Library** or a subject. Use **Study** for Contents, Bookmarks and Search.
- Use the reader toolbar for zoom and page navigation. Ctrl + mouse wheel also zooms. F11 toggles Full Screen and Esc exits it.
- Open **Notes** in the reader to write beside the PDF, or **Personal Notes** to browse saved notes.
- Open **Reading Analytics** to review tracked activity and configure goals.

## Data storage

The SQLite library is created in the user’s application-data directory, normally `~/.local/share/Reference Hub/` on Linux. Personal notes are UTF-8 `.txt` files in its `Notes/` folder. Existing Markdown note files are copied to text files on startup and retained as recovery copies.

The library stores PDF paths and metadata. Removing a reference leaves the original PDF unchanged. Annotations and reading progress are stored per reference in SQLite. Reading analytics starts with recorded activity and does not infer historical sessions from saved page positions.

## Desktop launchers and packaging

With the virtual environment active, install the per-user Linux launcher with:

```bash
python scripts/install_linux_desktop.py
```

Run it again if the checkout or environment moves. Inspect an existing launcher before using `--replace`.

On Windows, create a desktop shortcut with:

```powershell
.\packaging\windows\install-shortcut.ps1
```

The platform icons are in `assets/icons/`. For a PyInstaller build, include the `assets` directory and select the appropriate `.ico` or `.icns` file. PyInstaller is an optional build dependency.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
