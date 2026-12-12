import zipfile

from uitlms.reader import Doc, read_doc

A_NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def make_pdf(path, lines, pages=1):
    """A tiny valid PDF with Helvetica text, one copy of `lines` per page."""
    objs = []
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(pages))
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i in range(pages):
        text = "".join(f"BT /F1 12 Tf 50 {750 - 20 * n} Td ({ln}) Tj ET\n" for n, ln in enumerate(lines))
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        objs.append(f"<< /Length {len(text)} >>\nstream\n{text}endstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)
    return path


def make_pptx(path, slides):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        for i, texts in enumerate(slides, 1):
            runs = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in texts)
            z.writestr(f"ppt/slides/slide{i}.xml", f'<p:sld xmlns:p="p" {A_NS}><a:txBody>{runs}</a:txBody></p:sld>')
    return path


def make_docx(path, paras):
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paras)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W_NS}><w:body>{body}</w:body></w:document>")
    return path


def test_read_pdf_title_and_pages(tmp_path):
    d = read_doc(make_pdf(tmp_path / "a.pdf", ["Tutorial 3", "Search algorithms"], pages=3))
    assert d.title.startswith("Tutorial 3")
    assert "Search algorithms" in d.text
    assert d.pages == 3


def test_read_pptx_first_slide_is_title(tmp_path):
    d = read_doc(make_pptx(tmp_path / "s.pptx", [["Lecture 5", "Trees"], ["Binary trees"]]))
    assert d.title == "Lecture 5"
    assert "Binary trees" in d.text and "Trees" in d.text
    assert d.pages == 2


def test_read_pptx_slides_in_number_order(tmp_path):
    d = read_doc(make_pptx(tmp_path / "s.pptx", [[f"S{i}"] for i in range(1, 12)]))
    assert d.title == "S1"
    assert "S10" not in d.text                     # only the first 3 slides are read


def test_read_docx_text(tmp_path):
    d = read_doc(make_docx(tmp_path / "d.docx", ["", "Assignment II", "Due Friday"]))
    assert d.title == "Assignment II"
    assert "Due Friday" in d.text


def test_unreadable_files_give_empty_doc(tmp_path):
    empty = Doc("", "", None)
    (tmp_path / "bad.pptx").write_bytes(b"not a zip")
    (tmp_path / "bad.docx").write_bytes(b"PK\x03\x04broken")
    good = make_pdf(tmp_path / "ok.pdf", ["x"]).read_bytes()
    (tmp_path / "cut.pdf").write_bytes(good[:40])
    (tmp_path / "a.zip").write_bytes(b"PK")
    (tmp_path / "net.pka").write_bytes(b"\x00\x01")
    for name in ("bad.pptx", "bad.docx", "cut.pdf", "a.zip", "net.pka", "missing.pdf"):
        assert read_doc(tmp_path / name) == empty, name


def test_read_pptx_follows_presentation_order(tmp_path):
    p = make_pptx(tmp_path / "s.pptx", [["Old intro"], ["Lecture 7"], ["Body"]])
    with zipfile.ZipFile(p, "a") as z:
        z.writestr("ppt/presentation.xml",
                   '<p:presentation xmlns:p="p" xmlns:r="r"><p:sldIdLst>'
                   '<p:sldId id="256" r:id="rId9"/><p:sldId id="257" r:id="rId8"/><p:sldId id="258" r:id="rId7"/>'
                   "</p:sldIdLst></p:presentation>")
        z.writestr("ppt/_rels/presentation.xml.rels",
                   '<Relationships xmlns="x"><Relationship Id="rId7" Target="slides/slide1.xml"/>'
                   '<Relationship Id="rId8" Target="slides/slide3.xml"/>'
                   '<Relationship Id="rId9" Target="slides/slide2.xml"/></Relationships>')
    d = read_doc(p)
    assert d.title == "Lecture 7"
    assert d.text.splitlines()[:3] == ["Lecture 7", "Body", "Old intro"]
