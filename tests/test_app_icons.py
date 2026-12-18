from pathlib import Path
import os
import struct
import sys
from types import SimpleNamespace

from PySide6.QtGui import QIcon, QImageReader
from PySide6.QtWidgets import QApplication

from reference_hub.app_icon import APP_ID, ICON_SIZES, application_icon, assets_directory
from scripts.install_linux_desktop import desktop_argument, install
import scripts.install_linux_desktop as linux_installer


def test_platform_icon_assets_and_qt_icon(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    icons = assets_directory() / "icons"
    for size in ICON_SIZES:
        reader = QImageReader(str(icons / f"{size}x{size}" / "reference-hub.png"))
        assert (reader.size().width(), reader.size().height()) == (size, size)
    icon = application_icon()
    assert not icon.isNull()
    assert not icon.pixmap(32, 32).isNull()
    assert not QIcon(str(icons / "reference-hub.ico")).isNull()
    header = (icons / "reference-hub.icns").read_bytes()[:8]
    assert header[:4] == b"icns"
    assert struct.unpack(">I", header[4:])[0] == (icons / "reference-hub.icns").stat().st_size
    assert app is not None


def test_linux_launcher_install_is_idempotent_and_preserves_existing_files(tmp_path: Path):
    destination = tmp_path / "data with spaces"
    python = str(Path(sys.executable).absolute())
    install(destination, python)
    launcher = destination / "applications" / f"{APP_ID}.desktop"
    content = launcher.read_text()
    assert f"Icon={APP_ID}" in content and "@EXEC@" not in content
    assert desktop_argument(python) in content
    for size in ICON_SIZES:
        assert (destination / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png").is_file()
    install(destination, python)
    launcher.write_text("existing file")
    try:
        install(destination, python)
    except FileExistsError:
        pass
    else:
        raise AssertionError("An existing launcher should be protected")
    assert launcher.read_text() == "existing file"


def test_desktop_exec_argument_escapes_special_characters():
    assert desktop_argument('/a b/$c%') == '"/a b/\\\\$c%%"'


def test_installer_refreshes_stale_existing_icon_cache(tmp_path, monkeypatch):
    install(tmp_path, sys.executable)
    cache = tmp_path / "icons" / "hicolor" / "icon-theme.cache"
    cache.write_bytes(b"old cache")
    os.utime(cache, (1, 1))
    calls = []
    monkeypatch.setattr(linux_installer.shutil, "which", lambda name: "/usr/bin/gtk-update-icon-cache")
    monkeypatch.setattr(linux_installer.subprocess, "run",
                        lambda args, **kwargs: calls.append(args) or SimpleNamespace(returncode=0))
    install(tmp_path, sys.executable)
    assert calls == [["/usr/bin/gtk-update-icon-cache", "--force", "--ignore-theme-index", str(cache.parent)]]
