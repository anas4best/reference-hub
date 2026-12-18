"""Install a per-user Linux launcher and icon theme entries for this checkout."""

import argparse
import os
from pathlib import Path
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
    for destination, content in files:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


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
