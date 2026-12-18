"""Read a single PDF in a separate process for outline and text search requests."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from reference_hub.services.pdf_service import PdfDocument, PdfWord, fitz


def send(message: dict) -> None:
    print(json.dumps(message, ensure_ascii=True), flush=True)


def page_matches(words: list[PdfWord] | tuple[PdfWord, ...], query: str, page: int) -> list[dict]:
    """Find case-folded text and map each match back to PDF word bounds."""
    if not query.strip():
        return []
    parts = []
    word_at = []
    for index, word in enumerate(words):
        if parts:
            parts.append(" ")
            word_at.append(None)
        parts.append(word.text)
        word_at.extend([index] * len(word.text))
    text = "".join(parts)
    folded_parts = []
    original_at = []
    for index, char in enumerate(text):
        folded = char.casefold()
        folded_parts.append(folded)
        original_at.extend([index] * len(folded))
    folded_text = "".join(folded_parts)
    needle = " ".join(query.split()).casefold()
    matches = []
    start = 0
    while needle:
        found = folded_text.find(needle, start)
        if found < 0:
            break
        left = original_at[found]
        right = original_at[found + len(needle) - 1] + 1
        indices = list(dict.fromkeys(i for i in word_at[left:right] if i is not None))
        if indices:
            positions = [(words[i].x0, words[i].y0, words[i].x1, words[i].y1) for i in indices]
            matches.append({"page": page, "before": ("…" if left > 45 else "") + text[max(0, left - 45):left],
                            "match": text[left:right], "after": text[right:right + 55] + ("…" if right + 55 < len(text) else ""),
                            "positions": positions})
        start = found + len(needle)
    return matches


def run_request(request: dict) -> None:
    path = Path(request["path"])
    password = request.get("password")
    operation = request.get("operation")
    if fitz is None:
        if operation == "outline":
            raise RuntimeError("The document outline requires PyMuPDF.")
        document = PdfDocument(path, password)
        try:
            for page in range(1, document.page_count + 1):
                matches = page_matches(document.text_geometry(page).words, request["query"], page)
                if matches:
                    send({"type": "matches", "items": matches})
                if page % 20 == 0:
                    send({"type": "progress", "page": page, "total": document.page_count})
        finally:
            document.close()
        return
    with fitz.open(str(path)) as document:
        if document.needs_pass and (not password or not document.authenticate(password)):
            raise RuntimeError("The PDF password was not accepted.")
        if operation == "outline":
            send({"type": "outline", "items": document.get_toc(simple=True)})
            return
        for index in range(document.page_count):
            page = document.load_page(index)
            words = []
            for word in page.get_text("words", sort=False):
                if len(word) < 5 or not str(word[4]).strip():
                    continue
                rect = fitz.Rect(word[:4]) * page.rotation_matrix
                words.append(PdfWord(str(word[4]), rect.x0, rect.y0, rect.x1, rect.y1))
            matches = page_matches(words, request["query"], index + 1)
            if matches:
                send({"type": "matches", "items": matches})
            if (index + 1) % 20 == 0:
                send({"type": "progress", "page": index + 1, "total": document.page_count})


def main() -> int:
    try:
        request = json.loads(sys.stdin.readline())
        run_request(request)
        send({"type": "done"})
        return 0
    except Exception as error:
        send({"type": "error", "message": str(error)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
