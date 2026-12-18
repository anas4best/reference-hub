"""Build a native, self-contained Reference Hub application directory."""

from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def build_command(platform: str = sys.platform) -> list[str]:
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--name", "ReferenceHub",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build" / "pyinstaller"),
        "--specpath", str(ROOT / "build"),
        "--add-data", f"{ROOT / 'assets' / 'icons'}{os.pathsep}assets/icons",
        "--collect-all", "pymupdf",
    ]
    if platform == "win32":
        # The study worker uses standard streams on the same executable.
        # A windowed bootloader would discard them on Windows.
        command.extend([
            "--console", "--hide-console", "hide-early",
            "--icon", str(ROOT / "assets" / "icons" / "reference-hub.ico"),
        ])
    command.append(str(ROOT / "main.py"))
    return command


def main() -> None:
    (ROOT / "build").mkdir(exist_ok=True)
    subprocess.run(build_command(), cwd=ROOT, check=True)
    print(f"Bundle created in {ROOT / 'dist' / 'ReferenceHub'}")


if __name__ == "__main__":
    main()
