# Windows 10/11 verification

Windows execution has not yet been verified on a Windows machine. Run this checklist on each supported Windows version using a 64-bit Python 3.12 installation.

## Automated tests

From PowerShell in the project directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Poppler-specific tests are skipped if the optional tools are unavailable. The main PDF backend uses PyMuPDF.

## Isolated desktop session

Use a separate test data directory to avoid changing your normal library. These commands also prevent migration of a legacy library during the test session.

```powershell
$qa = Join-Path $env:TEMP ("ReferenceHub-QA-" + [guid]::NewGuid())
Write-Output "Test data: $qa"
$oldLocal = $env:LOCALAPPDATA
$oldXdg = $env:XDG_DATA_HOME
try {
    $env:LOCALAPPDATA = $qa
    $env:XDG_DATA_HOME = Join-Path $qa "legacy"
    .\.venv\Scripts\python.exe main.py
} finally {
    $env:LOCALAPPDATA = $oldLocal
    $env:XDG_DATA_HOME = $oldXdg
}
```

The test data is left in the displayed `$qa` directory for inspection. Test with copies of PDFs in folders containing spaces and Unicode characters.

1. Add two PDFs, rename and change their subjects, then reopen the library. Check search and remove one reference without deleting its source.
2. Open a multi-page PDF. Check rendering, page navigation, saved progress after restart, zoom buttons, reset, Ctrl+wheel, Full Screen and keyboard shortcuts.
3. On supported hardware, check pinch zoom and two-finger scrolling separately from a mouse wheel. Confirm highlights and pen strokes stay aligned after zooming.
4. Add a bookmark, search the document, inspect its outline, and reopen the reference. Verify bookmarks and annotations persist.
5. Create a plain-text note beside the PDF. Edit, rename, reopen and delete a test note. Check autosave and page association.
6. Review reading analytics and goals after interacting with the reader. Check that the library, notes and activity persist after restarting with the same test directory.
7. Inspect the window and taskbar icon and check the desktop shortcut if installed. Test a missing or password-protected PDF.
8. For a legacy-data migration test, use a copy of a legacy library and its `Notes` directory. Confirm a backup is created and the original remains intact. Do not use production data for this test.
