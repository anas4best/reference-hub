from pathlib import Path

from scripts.build_bundle import ROOT, build_command


def test_native_bundle_includes_icons_and_pdf_backend() -> None:
    command = build_command("linux")
    assert command[-1] == str(ROOT / "main.py")
    assert "--onedir" in command
    assert command[command.index("--collect-all") + 1] == "pymupdf"
    assert command[command.index("--add-data") + 1].endswith("assets/icons")
    assert (ROOT / "assets" / "icons" / "reference-hub.ico").is_file()


def test_windows_bundle_keeps_worker_standard_streams() -> None:
    windows = build_command("win32")
    linux = build_command("linux")
    assert "--console" in windows
    assert windows[windows.index("--hide-console") + 1] == "hide-early"
    assert Path(windows[windows.index("--icon") + 1]).is_file()
    assert "--hide-console" not in linux
    assert "--icon" not in linux
