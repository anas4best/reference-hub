"""Locate application icons in source checkouts and bundled distributions."""

import sys
from pathlib import Path

from PySide6.QtGui import QIcon

APP_ID = "org.referencehub.ReferenceHub"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def assets_directory() -> Path:
    bundle = getattr(sys, "_MEIPASS", None)
    root = Path(bundle) if bundle else Path(__file__).resolve().parents[1]
    return root / "assets"


def application_icon() -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addFile(str(assets_directory() / "icons" / f"{size}x{size}" / "reference-hub.png"))
    return icon


def set_windows_app_id() -> None:
    """Give Windows a stable taskbar identity when running from Python."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
