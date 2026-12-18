"""Install a per-user Linux launcher and icon theme entries for this checkout."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
APP_ID = "org.referencehub.ReferenceHub"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def desktop_argument(value: str) -> str:
    # Desktop entries have their own escaping layer before Exec argument parsing.
    escaped = "".join("\\" + char if char in '\\"`$' else char for char in value)
    return '"' + escaped.replace("\\", "\\\\").replace("%", "%%") + '"'


def install(data_home: Path, python: str, replace: bool = False) -> None:
    launcher_dir = data_home / "applications"
    template = (ROOT / "assets" / "launchers" / f"{APP_ID}.desktop.in").read_text()
    command = " ".join(desktop_argument(arg) for arg in (python, str(ROOT / "main.py")))
    launcher = launcher_dir / f"{APP_ID}.desktop"
    content = template.replace("@EXEC@", command).encode()
    files = [(launcher, content)]
    for size in SIZES:
        directory = data_home / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        source = ROOT / "assets" / "icons" / f"{size}x{size}" / "reference-hub.png"
        files.append((directory / f"{APP_ID}.png", source.read_bytes()))
    for destination, content in files:
        if destination.exists() and destination.read_bytes() != content and not replace:
            raise FileExistsError(f"{destination} already exists with different content. Use --replace to replace it.")
    changed = False
    for destination, content in files:
        if destination.exists() and destination.read_bytes() == content:
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        changed = True
    theme = data_home / "icons" / "hicolor"
    cache = theme / "icon-theme.cache"
    icons = [path for path, _ in files[1:]]
    stale = cache.exists() and any(path.stat().st_mtime > cache.stat().st_mtime for path in icons)
    if changed or stale:
        # Desktop shells may keep using an existing cache until it is rebuilt.
        os.utime(theme, None)
        updater = shutil.which("gtk-update-icon-cache")
        if cache.exists() and updater:
            result = subprocess.run([updater, "--force", "--ignore-theme-index", str(theme)],
                                    capture_output=True, text=True, check=False)
            if result.returncode:
                print(f"Could not refresh the icon cache: {result.stderr.strip()}", file=sys.stderr)
        elif cache.exists():
            print("Refresh the hicolor icon cache with gtk-update-icon-cache when available.", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-home", type=Path,
                        default=Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")))
    parser.add_argument("--python", default=sys.executable, help="Python executable used to launch the app")
    parser.add_argument("--replace", action="store_true", help="Replace differing files at the Reference Hub paths")
    args = parser.parse_args()
    install(args.data_home.expanduser().absolute(), str(Path(args.python).expanduser().absolute()), args.replace)
    print(f"Installed Reference Hub launcher in {args.data_home / 'applications'}")


if __name__ == "__main__":
    main()
