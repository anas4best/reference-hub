"""Regenerate platform icons from the supplied master image. Requires Pillow."""

from pathlib import Path

from PIL import Image

ICONS = Path(__file__).resolve().parents[1] / "assets" / "icons"
LINUX_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
WINDOWS_SIZES = (16, 24, 32, 48, 64, 128, 256)


def main() -> None:
    with Image.open(ICONS / "reference-hub-master.png") as source:
        master = source.convert("RGBA")
    if master.width != master.height or master.width < 1024:
        raise ValueError("The master icon must be square and at least 1024 pixels wide.")
    for size in LINUX_SIZES:
        folder = ICONS / f"{size}x{size}"
        folder.mkdir(parents=True, exist_ok=True)
        master.resize((size, size), Image.Resampling.LANCZOS).save(folder / "reference-hub.png")
    master.save(ICONS / "reference-hub.ico", sizes=[(size, size) for size in WINDOWS_SIZES])
    master.resize((1024, 1024), Image.Resampling.LANCZOS).save(ICONS / "reference-hub.icns")


if __name__ == "__main__":
    main()
