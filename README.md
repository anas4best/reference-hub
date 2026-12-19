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

Download the package for your platform from the [Releases page](https://github.com/anas4best/reference-hub/releases). Published builds do not require a separate Python installation. If no release is available yet, maintainers can build the packages using the instructions below.

### Windows 10/11 (64-bit)

1. Download `ReferenceHub-Windows-x64.zip`.
2. Extract the entire ZIP to a folder of your choice.
3. Open `ReferenceHub.exe` inside the extracted folder. Keep the other extracted files beside it.

No desktop shortcut is required.

### Ubuntu (amd64)

1. Download `reference-hub-ubuntu-amd64.deb`.
2. Open a terminal in the download folder and run

```bash
sudo apt install ./reference-hub-ubuntu-amd64.deb
```

3. Open **Reference Hub** from Applications, or run `reference-hub`.

The package targets Ubuntu 24.04 and later. A package built on a newer Ubuntu release may require that release or later.

If you previously installed the source-checkout launcher, its per-user entry can take precedence over the packaged launcher. Remove the old `org.referencehub.ReferenceHub.desktop` from your user applications directory only if you no longer need that source launcher.

### Run from source

For development, extract the source ZIP and open its project folder, or clone the repository:

```bash
git clone https://github.com/anas4best/reference-hub.git
cd reference-hub
```

On Ubuntu:

```bash
sudo apt install python3-venv
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

On Windows, install 64-bit Python 3.12 with the Python launcher, then run in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The reader uses PyMuPDF. Poppler is an optional fallback on Ubuntu and can be installed with `sudo apt install poppler-utils`.

The runtime uses Qt Essentials and PyMuPDF 1.x for the reader’s required modules. This avoids installing unused Qt add-ons and document-analysis dependencies.

## Using the application

- Choose **Add reference** to link a local PDF to a subject.
- Open a reference from **My Library** or a subject. Use **Study** for Contents, Bookmarks and Search.
- Use the reader toolbar for zoom and page navigation. Ctrl + mouse wheel also zooms. F11 toggles Full Screen and Esc exits it.
- Open **Notes** in the reader to write beside the PDF, or **Personal Notes** to browse saved notes.
- Open **Reading Analytics** to review tracked activity and configure goals.

## Data storage

The SQLite library is created under `$XDG_DATA_HOME/Reference Hub/` on Linux, or `~/.local/share/Reference Hub/` when that variable is unset. On Windows it is stored under `%LOCALAPPDATA%\Reference Hub\`. Personal notes are UTF-8 `.txt` files in its `Notes/` folder. Existing Markdown note files are copied to text files on startup and retained as recovery copies.

Older Windows installations using the previous Linux-style directory are copied to Local AppData after a validated backup is made. The original directory remains intact. An existing Local AppData library is never overwritten or merged automatically. Database schema and legacy note migrations also create SQLite backups before changing existing metadata. If migration cannot be completed safely, the app leaves the original data in place.

The library stores PDF paths and metadata. Removing a reference leaves the PDF in place. Reading progress and annotations are stored per reference in SQLite. Reader annotations are also saved automatically as editable native PDF annotations in the original file. Existing reader annotations are synchronized when the reference is opened.

Reference Hub validates annotation updates in a temporary file beside the PDF. When PyMuPDF supports incremental saving, it appends the validated update to the original file, preserving its existing bytes, path, file identity, and permanent trailer ID. The revision ID is updated with the new PDF revision. PDFs that cannot be updated incrementally use a validated full-rewrite fallback. Annotations save automatically, including to PDFs with populated digital signatures; these edits may invalidate the signature. Temporary files are removed after saving, and no persistent PDF backup is created. Saving requires write access and free space in the PDF's folder. If a save fails, Reference Hub reports the error and keeps the changes pending for retry.

Okular stores its local reading position using a key that includes the PDF's file size and filename. Embedding an annotation changes the file size, so Okular may use a new position record and reopen at the first page. Reference Hub does not modify Okular's configuration or reading-position files.

If saving fails, use **Annotate → Retry PDF saving** to try again. If both copies changed, use **Annotate → Resolve PDF save conflict** to choose which to keep. Choosing the library version replaces conflicting PDF annotations. Choosing the PDF version backs up the SQLite library first.

Reading analytics starts with recorded activity and does not infer historical sessions from saved page positions.

## Building distributions

Build on the target operating system in a clean virtual environment with Python 3.12. After activating it, run:

```bash
python -m pip install -r requirements-build.txt
python scripts/build_bundle.py
```

The application directory is `dist/ReferenceHub/`. On Windows, ZIP the entire directory contents together. On Ubuntu amd64, build the package with:

```bash
bash packaging/ubuntu/build-deb.sh
```

The package is written to `release/reference-hub-ubuntu-amd64.deb`. The GitHub Actions **Build desktop distributions** workflow also builds and smoke-tests both platforms. Run it manually for downloadable workflow artifacts, or push a `v*` tag to create a draft release with both packages after successful builds. Windows packages should also be checked on Windows 10/11 before publishing.

For a source checkout on Linux, the existing per-user launcher is still available with:

```bash
python scripts/install_linux_desktop.py
```

Run it again if the checkout or environment moves. Inspect an existing launcher before using `--replace`.

An optional source-checkout shortcut on Windows can be created with:

```powershell
.\packaging\windows\install-shortcut.ps1
```

See [Windows testing](docs/windows-testing.md) for the manual verification checklist. Platform icons are in `assets/icons/`.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Contributing

Bug reports, documentation improvements, and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and testing instructions.

## License

Reference Hub's source code is licensed under the [GNU General Public License v3.0](LICENSE) (GPL-3.0-only).

Dependencies retain their own licenses. [PyMuPDF](https://pymupdf.io/licensing) is available under AGPLv3 or a commercial license. When distributing a build that uses the AGPL version, comply with its terms as well. GPLv3 section 13 addresses combinations with AGPLv3 software. [Qt for Python](https://doc.qt.io/qtforpython-6/commercial/index.html) is available under LGPL/GPL or commercial terms.

Before publishing binary releases, review the applicable dependency licenses, notices, and corresponding-source requirements.
