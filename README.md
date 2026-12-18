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

Use a supported 64-bit Python release such as Python 3.12. From the project directory on Ubuntu:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

If PySide6 is installed through Ubuntu’s system packages, create the environment with `python3 -m venv --system-site-packages .venv` instead.

PyMuPDF is used for PDF rendering. The reader can fall back to Poppler for rendering and text extraction. On Ubuntu, install it with `sudo apt install poppler-utils` if needed.

On Windows 10 or 11, run these commands in PowerShell from the project directory after installing Python 3.12 with the Python launcher.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The same `main.py` entry point is used on both systems. PyMuPDF is the recommended Windows PDF backend. Poppler is optional and must be on `PATH` to be detected. The Windows dependency constraint keeps Qt within the versions supporting Windows 10.

## Using the application

- Choose **Add reference** to link a local PDF to a subject.
- Open a reference from **My Library** or a subject. Use **Study** for Contents, Bookmarks and Search.
- Use the reader toolbar for zoom and page navigation. Ctrl + mouse wheel also zooms. F11 toggles Full Screen and Esc exits it.
- Open **Notes** in the reader to write beside the PDF, or **Personal Notes** to browse saved notes.
- Open **Reading Analytics** to review tracked activity and configure goals.

## Data storage

The SQLite library is created under `$XDG_DATA_HOME/Reference Hub/` on Linux, or `~/.local/share/Reference Hub/` when that variable is unset. On Windows it is stored under `%LOCALAPPDATA%\Reference Hub\`. Personal notes are UTF-8 `.txt` files in its `Notes/` folder. Existing Markdown note files are copied to text files on startup and retained as recovery copies.

Older Windows installations using the previous Linux-style directory are copied to Local AppData after a validated backup is made. The original directory remains intact. An existing Local AppData library is never overwritten or merged automatically. Database schema and legacy note migrations also create SQLite backups before changing existing metadata. If migration cannot be completed safely, the app leaves the original data in place.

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

See [Windows testing](docs/windows-testing.md) for the manual verification checklist.

The platform icons are in `assets/icons/`. For a PyInstaller build, include the `assets` directory and select the appropriate `.ico` or `.icns` file. PyInstaller is an optional build dependency.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
