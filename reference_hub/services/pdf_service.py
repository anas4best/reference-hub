"""Embedded PDF document loading and rendering through PyMuPDF."""

from __future__ import annotations

import re
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QImage

try:
    import pymupdf as fitz  # type: ignore[import-not-found]
except ImportError:  # Shown in-app as an actionable dependency message.
    fitz = None  # type: ignore[assignment]


def _run_poppler(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    # Avoid a console window per page when launched with pythonw on Windows.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    return subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                          timeout=timeout, check=False, creationflags=flags)


class PdfError(Exception):
    """A user-displayable PDF error."""


@dataclass(frozen=True)
class PdfWord:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class PageTextGeometry:
    """Extracted word bounds and page size, all in PDF points (top-left origin)."""

    width: float
    height: float
    words: tuple[PdfWord, ...]


def _pixmap_image(pixmap) -> QImage:
    if pixmap.width <= 0 or pixmap.height <= 0 or pixmap.stride < pixmap.width * 3:
        raise PdfError("The PDF renderer returned invalid page dimensions.")
    samples = pixmap.samples
    if len(samples) < pixmap.stride * pixmap.height:
        raise PdfError("The PDF renderer returned incomplete page image data.")
    image = QImage(samples, pixmap.width, pixmap.height, pixmap.stride,
                   QImage.Format.Format_RGB888).copy().convertToFormat(QImage.Format.Format_RGB32)
    if image.isNull():
        raise PdfError("Qt couldn't prepare the rendered PDF page for display.")
    return image


def _xml10_text(value: str) -> str:
    """Drop PDF text control characters that Poppler can emit into its XML."""
    return "".join(
        character
        for character in value
        if (
            ord(character) in {0x9, 0xA, 0xD}
            or 0x20 <= ord(character) <= 0xD7FF
            or 0xE000 <= ord(character) <= 0xFFFD
            or 0x10000 <= ord(character) <= 0x10FFFF
        )
    )


def engine_available() -> bool:
    return fitz is not None or (shutil.which("pdfinfo") is not None and shutil.which("pdftoppm") is not None)


class PdfDocument:
    def __init__(self, path: Path, password: str | None = None) -> None:
        if not path.is_file():
            raise PdfError("This PDF is unavailable. It may have been moved or deleted.")
        self._path = path
        self._password = password
        self._uses_fitz = fitz is not None
        self._closed = False
        self._managed_ids: frozenset[str] = frozenset()
        self._pdfinfo = shutil.which("pdfinfo")
        self._pdftoppm = shutil.which("pdftoppm")
        self._pdftotext = shutil.which("pdftotext")

        if self._uses_fitz:
            try:
                document = fitz.open(str(path))
            except Exception as error:
                raise PdfError(f"Reference Hub couldn't open this file as a PDF.\n\n{error}") from error
            try:
                if not document.is_pdf:
                    raise PdfError("This file isn't a readable PDF document.")
                if document.needs_pass and (not password or not document.authenticate(password)):
                    raise PdfError("This PDF is password-protected. The password was not accepted.")
                self._page_count = document.page_count
            except PdfError:
                raise
            except Exception as error:
                raise PdfError(f"Reference Hub couldn't inspect this PDF.\n\n{error}") from error
            finally:
                document.close()
        else:
            if not self._pdfinfo or not self._pdftoppm:
                raise PdfError(
                    "The PDF reader needs PyMuPDF or Poppler. Install app dependencies with:\n\n"
                    "python3 -m pip install -r requirements.txt\n\n"
                    "On Ubuntu, Poppler can also be installed with: sudo apt install poppler-utils"
                )
            args = [self._pdfinfo]
            if password:
                args.extend(["-upw", password])
            args.append(str(path))
            try:
                result = _run_poppler(args, 25)
            except (OSError, subprocess.TimeoutExpired) as error:
                raise PdfError(f"Reference Hub couldn't inspect this PDF.\n\n{error}") from error
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                lowered = detail.lower()
                if any(word in lowered for word in ("password", "encrypted", "incorrect password")):
                    raise PdfError("This PDF is password-protected. The password was not accepted.")
                raise PdfError(f"Reference Hub couldn't read this PDF.\n\n{detail or 'Unknown PDF error.'}")
            match = re.search(r"^Pages:\s+(\d+)\s*$", result.stdout, re.MULTILINE)
            if not match:
                raise PdfError("Reference Hub couldn't determine the number of pages in this PDF.")
            self._page_count = int(match.group(1))

        if self._page_count < 1:
            raise PdfError("This PDF doesn't contain any pages.")

    @property
    def page_count(self) -> int:
        return self._page_count

    def study_request(self) -> dict[str, object]:
        """Arguments for a separate study worker, including any in-memory password."""
        if self._closed:
            raise PdfError("This PDF is no longer open. Reopen the reference and try again.")
        return {"path": str(self._path), "password": self._password}

    def set_managed_annotations(self, ids: frozenset[str]) -> None:
        self._managed_ids = ids

    def _hide_managed(self, page) -> None:
        # Remove only the in-memory copies. Some MuPDF versions render hidden
        # annotation appearances in pixmaps, so flags alone are insufficient.
        if not self._managed_ids:
            return
        for annotation in list(page.annots() or ()):
            name = annotation.info.get("id", "")
            if name.startswith("ReferenceHub:") and name[13:] in self._managed_ids:
                page.delete_annot(annotation)

    @staticmethod
    def _geometry_from_fitz_page(page) -> PageTextGeometry:
        rect = page.rect
        words_list = []
        # Preserve text blocks; sorting by position interleaves neighboring columns.
        for word in page.get_text("words", sort=False):
            if len(word) < 5 or not str(word[4]).strip():
                continue
            word_rect = fitz.Rect(word[:4]) * page.rotation_matrix
            words_list.append(PdfWord(str(word[4]), float(word_rect.x0), float(word_rect.y0),
                                      float(word_rect.x1), float(word_rect.y1)))
        return PageTextGeometry(float(rect.width), float(rect.height), tuple(words_list))

    def render(self, page_number: int, zoom_percent: int) -> QImage:
        if self._closed:
            raise PdfError("This PDF is no longer open. Reopen the reference and try again.")
        page_index = max(0, min(self.page_count - 1, page_number - 1))
        zoom = max(1, min(1000, zoom_percent)) / 100
        if not self._uses_fitz:
            maximum_dimension = max(700, int(1180 * zoom))
            with tempfile.TemporaryDirectory(prefix="reference-hub-") as temp_dir:
                prefix = Path(temp_dir) / "page"
                args = [
                    self._pdftoppm,
                    "-f",
                    str(page_index + 1),
                    "-l",
                    str(page_index + 1),
                    "-singlefile",
                    "-png",
                    "-scale-to",
                    str(maximum_dimension),
                ]
                if self._password:
                    args.extend(["-upw", self._password])
                args.extend([str(self._path), str(prefix)])
                try:
                    result = _run_poppler(args, 60)
                except (OSError, subprocess.TimeoutExpired) as error:
                    raise PdfError(f"Reference Hub couldn't render this page.\n\n{error}") from error
                if result.returncode != 0:
                    detail = (result.stderr or result.stdout).strip()
                    raise PdfError(f"Reference Hub couldn't render this page.\n\n{detail}")
                image = QImage(str(prefix.with_suffix(".png")))
                if image.isNull():
                    raise PdfError("Reference Hub couldn't render this page as an image.")
                return image.copy()

        document = None
        try:
            # Each render owns its PyMuPDF document. PyMuPDF documents are not shared
            # between threads; the UI renders pages in a worker so this must stay local.
            document = fitz.open(str(self._path))
            if document.needs_pass and (
                not self._password or not document.authenticate(self._password)
            ):
                raise PdfError("This PDF is password-protected. The password was not accepted.")
            page = document.load_page(page_index)
            self._hide_managed(page)
            if zoom_percent > 200 and page.rect.width * page.rect.height * zoom * zoom > 16_000_000:
                raise PdfError("This page needs tiled rendering at the requested zoom.")
            pixmap = page.get_pixmap(
                matrix=fitz.Matrix(zoom, zoom),
                colorspace=fitz.csRGB,
                alpha=False,
                annots=True,
            )
            return _pixmap_image(pixmap)
        except PdfError:
            raise
        except Exception as error:
            raise PdfError(f"This page couldn't be rendered.\n\n{error}") from error
        finally:
            if document is not None:
                document.close()

    def render_with_geometry(self, page_number: int, zoom_percent: int):
        """Render a page and extract selectable text while the same MuPDF page is loaded."""
        if self._closed:
            raise PdfError("This PDF is no longer open. Reopen the reference and try again.")
        if not self._uses_fitz:
            preview_zoom = 100 if zoom_percent > 200 else zoom_percent
            image = self.render(page_number, preview_zoom)
            try:
                return image, self.text_geometry(page_number), None
            except Exception as error:
                return image, None, str(error)

        page_index = max(0, min(self.page_count - 1, page_number - 1))
        document = None
        try:
            document = fitz.open(str(self._path))
            if document.needs_pass and (
                not self._password or not document.authenticate(self._password)
            ):
                raise PdfError("This PDF is password-protected. The password was not accepted.")
            page = document.load_page(page_index)
            self._hide_managed(page)
            if zoom_percent > 200:
                area = page.rect.width * page.rect.height
                scale = min(1.0, (4_000_000 / max(1, area)) ** 0.5)
            else:
                scale = max(1, min(1000, zoom_percent)) / 100
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB,
                                     alpha=False, annots=True)
            image = _pixmap_image(pixmap)
            try:
                geometry = self._geometry_from_fitz_page(page)
                geometry_error = None
            except Exception as error:
                geometry = None
                geometry_error = str(error)
            return image, geometry, geometry_error
        except PdfError:
            raise
        except Exception as error:
            raise PdfError(f"This page couldn't be rendered.\n\n{error}") from error
        finally:
            if document is not None:
                document.close()

    def render_preview(self, page_number: int) -> QImage:
        """Bound the overview raster used behind high-resolution tiles."""
        if self._closed:
            raise PdfError("This PDF is no longer open. Reopen the reference and try again.")
        if not self._uses_fitz:
            return self.render(page_number, 100)
        with fitz.open(str(self._path)) as document:
            if document.needs_pass and (
                not self._password or not document.authenticate(self._password)
            ):
                raise PdfError("This PDF is password-protected.")
            page = document.load_page(max(0, min(self.page_count - 1, page_number - 1)))
            self._hide_managed(page)
            area = page.rect.width * page.rect.height
            scale = min(1.0, (4_000_000 / max(1, area)) ** 0.5)
            return _pixmap_image(page.get_pixmap(matrix=fitz.Matrix(scale, scale),
                                                 colorspace=fitz.csRGB, alpha=False, annots=True))

    def render_tiles(self, page_number: int, zoom_percent: int, page_size: tuple[float, float],
                     rectangles: list[tuple[int, int, int, int]], cancelled):
        """Yield bounded, full-resolution page tiles in display pixels."""
        if self._closed:
            return
        scale = max(40, min(1000, zoom_percent)) / 100
        if self._uses_fitz:
            with fitz.open(str(self._path)) as document:
                if document.needs_pass and (
                    not self._password or not document.authenticate(self._password)
                ):
                    raise PdfError("This PDF is password-protected.")
                page = document.load_page(max(0, min(self.page_count - 1, page_number - 1)))
                self._hide_managed(page)
                for x, y, width, height in rectangles:
                    if cancelled.is_set():
                        return
                    clip = fitz.Rect(x / scale, y / scale, (x + width) / scale, (y + height) / scale)
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip,
                                             colorspace=fitz.csRGB, alpha=False, annots=True)
                    image = _pixmap_image(pixmap)
                    # MuPDF rounds clip bounds outward in device coordinates.
                    yield (x, y, width, height), image.copy(x - pixmap.x, y - pixmap.y, width, height)
            return
        page_width, page_height = page_size
        scale *= self.display_scale(page_size)
        for x, y, width, height in rectangles:
            if cancelled.is_set():
                return
            with tempfile.TemporaryDirectory(prefix="reference-hub-tile-") as directory:
                prefix = Path(directory) / "tile"
                args = [self._pdftoppm, "-f", str(page_number), "-l", str(page_number),
                        "-singlefile", "-png", "-scale-to-x", str(round(page_width * scale)),
                        "-scale-to-y", str(round(page_height * scale)),
                        "-x", str(x), "-y", str(y), "-W", str(width), "-H", str(height)]
                if self._password:
                    args.extend(["-upw", self._password])
                result = _run_poppler([*args, str(self._path), str(prefix)], 60)
                if result.returncode:
                    raise PdfError((result.stderr or result.stdout).strip() or "Tile rendering failed.")
                image = QImage(str(prefix.with_suffix(".png")))
                if image.isNull():
                    raise PdfError("The PDF renderer returned an empty tile.")
                yield (x, y, width, height), image

    def display_scale(self, page_size: tuple[float, float]) -> float:
        """Match the fallback renderer's 100% page sizing."""
        if self._uses_fitz:
            return 1.0
        return 1180 / max(1.0, *page_size)

    def text_geometry(self, page_number: int) -> PageTextGeometry:
        """Return selectable word boxes in page points without changing the source PDF."""
        if self._closed:
            raise PdfError("This PDF is no longer open. Reopen the reference and try again.")
        page_number = max(1, min(self.page_count, page_number))
        if self._uses_fitz:
            document = None
            try:
                document = fitz.open(str(self._path))
                if document.needs_pass and (
                    not self._password or not document.authenticate(self._password)
                ):
                    raise PdfError("This PDF is password-protected. The password was not accepted.")
                page = document.load_page(page_number - 1)
                return self._geometry_from_fitz_page(page)
            except PdfError:
                raise
            except Exception as error:
                raise PdfError(f"Text selection isn't available on this page.\n\n{error}") from error
            finally:
                if document is not None:
                    document.close()

        if not self._pdftotext:
            raise PdfError(
                "Text selection needs PyMuPDF or Poppler's pdftotext utility. "
                "The page can still be viewed, but text annotations are unavailable."
            )
        args = [self._pdftotext, "-enc", "UTF-8", "-bbox", "-f", str(page_number), "-l", str(page_number)]
        if self._password:
            args.extend(["-upw", self._password])
        args.extend([str(self._path), "-"])
        try:
            result = _run_poppler(args, 25)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PdfError(f"Text selection isn't available on this page.\n\n{error}") from error
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise PdfError(f"Text selection isn't available on this page.\n\n{detail or 'Text extraction failed.'}")
        try:
            # Text embedded in otherwise valid PDFs can contain XML 1.0 control
            # characters. Poppler copies those into <word> text, so filter them
            # before parsing the page boxes.
            root = ET.fromstring(_xml10_text(result.stdout))
            page = next(element for element in root.iter() if element.tag.endswith("page"))
            width = float(page.attrib["width"])
            height = float(page.attrib["height"])
            words = tuple(
                PdfWord(
                    "".join(element.itertext()),
                    float(element.attrib["xMin"]),
                    float(element.attrib["yMin"]),
                    float(element.attrib["xMax"]),
                    float(element.attrib["yMax"]),
                )
                for element in page.iter()
                if element.tag.endswith("word") and "xMin" in element.attrib
            )
        except (ET.ParseError, StopIteration, KeyError, ValueError) as error:
            raise PdfError(f"Text selection isn't available on this page.\n\n{error}") from error
        if width <= 0 or height <= 0:
            raise PdfError("Text selection isn't available because the PDF page has invalid dimensions.")
        return PageTextGeometry(width, height, words)

    def close(self) -> None:
        self._closed = True
