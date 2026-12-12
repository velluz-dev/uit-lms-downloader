"""Read the first pages of PDF, PowerPoint and Word files, to tell what a file is.

Only the start of a file is read (title page, first slides), so this stays quick.
Anything that can't be read gives an empty Doc; it never raises.
"""

import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree

PDF_PAGES = 2
SLIDES = 3


@dataclass(frozen=True)
class Doc:
    title: str              # first non-empty line
    text: str               # first pages' text
    pages: Optional[int]    # page / slide count when known


EMPTY = Doc("", "", None)


def _finish(lines, pages, max_chars) -> Doc:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in lines]
    lines = [ln for ln in lines if ln]
    if not lines:
        return Doc("", "", pages) if pages else EMPTY
    return Doc(lines[0][:120], "\n".join(lines)[:max_chars], pages)


def _pdf(path: Path, max_chars: int) -> Doc:
    logging.getLogger("pypdf").setLevel(logging.ERROR)   # malformed PDFs are common
    from pypdf import PdfReader
    r = PdfReader(str(path), strict=False)
    if r.is_encrypted:
        try:
            r.decrypt("")
        except Exception:
            return EMPTY
    lines = []
    for page in r.pages[:PDF_PAGES]:
        lines += (page.extract_text() or "").splitlines()
    return _finish(lines, len(r.pages), max_chars)


def _xml_texts(data: bytes, tag: str, para: str) -> list:
    root = ElementTree.fromstring(data)
    out = []
    for p in root.iter():
        if p.tag.endswith("}" + para):
            out.append("".join(t.text or "" for t in p.iter() if t.tag.endswith("}" + tag)))
    return out


def _slide_order(z, names: list) -> list:
    """Slides in the order presentation.xml lists them (a reordered deck's file numbers
    don't match what is shown); file-number order if that can't be read."""
    try:
        pres = ElementTree.fromstring(z.read("ppt/presentation.xml"))
        rels = ElementTree.fromstring(z.read("ppt/_rels/presentation.xml.rels"))
    except (KeyError, ElementTree.ParseError):
        return names
    target = {}
    for r in rels.iter():
        t = r.get("Target") or ""
        if r.get("Id") and t:
            target[r.get("Id")] = t.lstrip("/") if t.startswith("/") else "ppt/" + t
    ids = [next((v for k, v in e.attrib.items() if k.endswith("}id")), None)
           for e in pres.iter() if e.tag.endswith("sldId")]
    have = set(names)
    ordered = [target[i] for i in ids if i in target and target[i] in have]
    return ordered + [n for n in names if n not in ordered] if ordered else names


def _pptx(path: Path, max_chars: int) -> Doc:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
        names = _slide_order(z, names)
        lines = []
        for n in names[:SLIDES]:
            lines += _xml_texts(z.read(n), "t", "p")
    return _finish(lines, len(names), max_chars)


def _docx(path: Path, max_chars: int) -> Doc:
    with zipfile.ZipFile(path) as z:
        lines = _xml_texts(z.read("word/document.xml"), "t", "p")
    return _finish(lines, None, max_chars)


READERS = {".pdf": _pdf, ".pptx": _pptx, ".docx": _docx}


def read_doc(path: Path, max_chars: int = 4000, suffix: str = "") -> Doc:
    """Title and first-pages text of a PDF/PPTX/DOCX. `suffix` overrides the file's own
    (for a download that's still in a temporary file)."""
    fn = READERS.get((suffix or Path(path).suffix).lower())
    if fn is None:
        return EMPTY
    try:
        return fn(Path(path), max_chars)
    except Exception:
        return EMPTY
