"""Open an .eml file, list its documents and turn each one into text and page images a model can read.

Everything happens in memory. Nothing runs an external program, follows a link or writes an attachment to disk.
A file that cannot be opened becomes a Doc with `error` set; a small inline picture (a logo) is listed in
`Email.skipped`. Nothing disappears without a trace. Parts adapted from the earlier lab's stations/docs.py.
"""
import datetime as dt
import email
import email.policy
import email.utils
import hashlib
import html
import io
import os
import re
import zipfile
from dataclasses import dataclass, field

import fitz  # PyMuPDF
from PIL import Image, ImageOps

from . import einvoice

BODY = "__body__"
MAX_IMAGES = 10          # page images sent for one document
DPI = 130
MAX_SIDE = 1700          # pixels
MAX_TEXT = 60000         # characters sent for one document
MIN_TEXT_LAYER = 40      # fewer printable characters on a page: the page is treated as a picture
LOGO_SIDE = 400          # an inline picture smaller than this on either side is a logo, not a document

fitz.TOOLS.mupdf_display_errors(False)


@dataclass
class Doc:
    name: str                       # attachment name, or __body__
    data: bytes = b""
    mime: str = ""
    ftype: str = "other"
    read_source: str = "other"      # the contract's vocabulary: xml, pdf_text, image, email_body, other
    text: str = ""
    images: list = field(default_factory=list)      # PNG bytes
    einvoice: dict | None = None
    xml: str = ""                  # readable text of the e-invoice data
    error: str | None = None        # why it could not be opened
    notes: list = field(default_factory=list)
    truncated: bool = False


@dataclass
class Email:
    path: str
    email_id: str
    received_at: str | None
    sender: str | None
    subject: str | None
    body: str
    docs: list                      # attachments; __body__ first when the body has any text
    skipped: list = field(default_factory=list)


# ---------------------------------------------------------------- the email
def html_to_text(s):
    s = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", "\t", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"[ \r\f\v\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def _part_text(part):
    raw = part.get_payload(decode=True) or b""
    try:
        return raw.decode(part.get_content_charset() or "utf-8")
    except (LookupError, UnicodeDecodeError):
        return raw.decode("cp1252", "replace")


def _utc(value):
    try:
        d = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _received_at(msg):
    """Arrival at the last server (the topmost Received header), else the Date header; always UTC."""
    for h in msg.get_all("Received") or []:
        t = _utc(str(h).rsplit(";", 1)[-1].strip())
        if t:
            return t
    return _utc(str(msg["Date"])) if msg["Date"] else None


def _walk(msg, prefix, plain, rich, files):
    """Sort the leaf parts of a message into body texts and files. An attached email gives its own files."""
    if msg.is_multipart() and msg.get_content_type() != "message/rfc822":
        for part in msg.iter_parts() if hasattr(msg, "iter_parts") else msg.get_payload():
            _walk(part, prefix, plain, rich, files)
        return
    mime = msg.get_content_type()
    name = msg.get_filename()
    if mime == "message/rfc822":
        inner = msg.get_payload(0) if msg.is_multipart() else None
        name = (name or "attached message").replace("/", "_")
        if inner is None:
            files.append((prefix + name, b"", mime, msg))
            return
        p2, r2, f2 = [], [], []
        for part in [inner]:
            _walk(part, prefix + name + "/", p2, r2, f2)
        text = "\n".join(p2) or html_to_text("\n".join(r2))
        head = "From: %s\nDate: %s\nSubject: %s\n\n" % (inner["From"], inner["Date"], inner["Subject"])
        files.append((prefix + name, (head + text).encode("utf-8"), "text/plain", msg))
        files.extend(f2)
        return
    is_file = bool(name) or msg.get_content_disposition() == "attachment"
    if not is_file and mime == "text/plain":
        plain.append(_part_text(msg))
    elif not is_file and mime == "text/html":
        rich.append(_part_text(msg))
    elif not is_file and mime.startswith(("message/", "text/")):
        plain.append(_part_text(msg))       # delivery reports and the like
    else:
        data = msg.get_payload(decode=True) or b""
        ext = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/tiff": ".tif"}.get(mime, "")
        files.append((prefix + (name or "unnamed" + ext), data, mime, msg))


def _is_logo(data, mime, part, html_text):
    if not mime.startswith("image/"):
        return False
    cid = (part.get("Content-ID") or "").strip().strip("<>")
    if part.get_content_disposition() != "inline" and not (cid and cid in html_text):
        return False
    try:
        pix = fitz.Pixmap(data)
        return min(pix.width, pix.height) < LOGO_SIDE
    except Exception:
        return False                # not readable as a picture: keep it, it will be reported


def open_email(path):
    with open(path, "rb") as f:
        raw = f.read()
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    plain, rich, files = [], [], []
    _walk(msg, "", plain, rich, files)
    html_text = "\n".join(rich)
    body = "\n".join(t for t in plain if t.strip()).strip()
    if len(body) < 20 and html_text:
        body = html_to_text(html_text) or body
    mid = str(msg["Message-ID"] or "").strip()
    out = Email(path=str(path), email_id=mid or "sha256:" + hashlib.sha256(raw).hexdigest(),
                received_at=_received_at(msg), sender=str(msg["From"]) if msg["From"] else None,
                subject=str(msg["Subject"]) if msg["Subject"] else None, body=body, docs=[])
    names = {}
    for name, data, mime, part in files:
        if _is_logo(data, mime, part, html_text):
            out.skipped.append((name, "small inline picture (logo)"))
            continue
        names[name] = names.get(name, 0) + 1
        out.docs.append(open_document(name if names[name] == 1 else "%s#%d" % (name, names[name]), data, mime))
    # The body is offered for reading whenever it has text. With attachments beside it, the model says whether it is
    # itself a document or only a cover note. An email with neither text nor attachments still gives one document.
    if body or not out.docs:
        text = body[:MAX_TEXT]
        out.docs.insert(0, Doc(BODY, body.encode("utf-8"), "text/plain", "text", "email_body", text,
                               truncated=len(body) > MAX_TEXT))
    return out


# ---------------------------------------------------------------- one file
def sniff(data, name, mime):
    ext = os.path.splitext(re.sub(r"#\d+$", "", name or ""))[1].lower()
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if ext == ".p7m" or mime in ("application/pkcs7-mime", "application/x-pkcs7-mime"):
        return "p7m"
    if data[:200].lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<?xml") or ext == ".xml" or mime in ("application/xml", "text/xml"):
        return "html" if b"<html" in data[:2000].lower() else "xml"
    if data.startswith(b"PK\x03\x04"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            names = []
        return "docx" if "word/document.xml" in names else "xlsx" if "xl/workbook.xml" in names else "zip"
    for magic, kind in ((b"\xff\xd8", "jpg"), (b"\x89PNG", "png"), (b"II*\x00", "tif"), (b"MM\x00*", "tif"),
                        (b"GIF8", "gif"), (b"BM", "bmp")):
        if data.startswith(magic):
            return "image:" + kind
    if ext in (".htm", ".html") or mime == "text/html":
        return "html"
    if ext in (".txt", ".csv") or mime.startswith("text/"):
        return "text"
    return "other"


def layout_text(page):
    """The page's text with its columns kept apart, so a table row stays one line."""
    rows = []
    for x0, y0, x1, y1, word, *_ in sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        mid = (y0 + y1) / 2
        if rows and abs(mid - rows[-1][0]) <= max(2.0, (y1 - y0) * 0.35):
            rows[-1][1].append((x0, word))
        else:
            rows.append((mid, [(x0, word)]))
    out = []
    for _, words in rows:
        line = ""
        for x0, word in sorted(words):
            line = line.ljust(int(x0 / 4.6)) if len(line) < int(x0 / 4.6) else line + " "
            line += word
        out.append(line)
    return "\n".join(out)


def _png(page):
    zoom = min(DPI / 72.0, MAX_SIDE / max(page.rect.width, page.rect.height, 1))
    return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, colorspace=fitz.csRGB).tobytes("png")


def _open_pdf(d, data):
    pdf = fitz.open(stream=data, filetype="pdf")
    if pdf.needs_pass and not pdf.authenticate(""):
        d.error = "the PDF is password-protected"
        return
    if not pdf.page_count:
        d.error = "the PDF has no pages"
        return
    texts, thin = [], []
    for i, page in enumerate(pdf):
        t = layout_text(page)
        texts.append("--- page %d ---\n%s" % (i + 1, t))
        if len(re.sub(r"\s", "", t)) < MIN_TEXT_LAYER:
            thin.append(i)
    has_text = len(thin) < pdf.page_count
    d.text = "\n".join(texts) if has_text else ""
    d.read_source = "pdf_text" if has_text else "image"
    # Page 1 is always shown (logo, stamps, layout); so is every page without a text layer.
    wanted = sorted({0, *thin})
    if len(wanted) > MAX_IMAGES:
        d.truncated = True
        d.notes.append("%d pages need to be seen as pictures; only the first %d were read" % (len(wanted), MAX_IMAGES))
    d.images = [_png(pdf[i]) for i in wanted[:MAX_IMAGES]]
    for name in pdf.embfile_names():
        if name.lower().endswith(".xml"):
            embedded = pdf.embfile_get(name)
            d.einvoice = einvoice.read_einvoice(embedded)
            if d.einvoice:
                d.read_source, d.xml = "xml", einvoice.xml_text(embedded)
                break
            d.notes.append("the embedded file %s is not e-invoice data this reader knows; the page was read" % name)


def _open_image(d, data):
    """Every page at the picture's own resolution (a TIF scan can hold several), turned the way the camera held it."""
    d.read_source = "image"
    with Image.open(io.BytesIO(data)) as pic:
        pages = getattr(pic, "n_frames", 1)
        if pages > MAX_IMAGES:
            d.truncated = True
            d.notes.append("%d pages; only the first %d were read" % (pages, MAX_IMAGES))
        for i in range(min(pages, MAX_IMAGES)):
            pic.seek(i)
            page = ImageOps.exif_transpose(pic).convert("RGB")
            page.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            page.save(out, "PNG")
            d.images.append(out.getvalue())


def _open_xml(d, data):
    d.read_source = "xml"
    d.einvoice = einvoice.read_einvoice(data)
    d.text = d.xml = einvoice.xml_text(data)
    if not d.einvoice:
        d.notes.append("XML of a kind this reader has no parser for; read by the model")


def _docx_text(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    parts = sorted(n for n in z.namelist() if re.fullmatch(r"word/(header\d*|document|footer\d*)\.xml", n))
    parts.sort(key=lambda n: ("header" not in n, "footer" in n))
    out = []
    for n in parts:
        x = z.read(n).decode("utf-8", "replace")
        x = re.sub(r"</w:tr>", "\n", re.sub(r"</w:p>(?=\s*</w:tc>)", "\t", x))
        x = re.sub(r"</w:p>|<w:br/>", "\n", re.sub(r"<w:tab/>", "\t", x))
        out.append(html.unescape(re.sub(r"<[^>]+>", "", x)))
    return "\n".join(out)


def _xlsx_text(data):
    import openpyxl
    out = []
    for ws in openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets:
        out.append("[sheet %s]" % ws.title)
        for row in ws.iter_rows(values_only=True):
            if any(v is not None for v in row):
                out.append("\t".join("" if v is None else str(v) for v in row))
    return "\n".join(out)


def _signed_content(data):
    """Take the PDF or XML out of a .p7m envelope. The signature is not checked."""
    i, j = data.find(b"%PDF-"), data.rfind(b"%%EOF")
    if 0 <= i < j:
        return "pdf", data[i:j + 5]
    i = data.find(b"<?xml")
    m = re.search(rb"<([A-Za-z_][\w.:-]*)", data[i + 5:]) if i >= 0 else None
    if m:
        end = b"</" + m.group(1) + b">"
        j = data.rfind(end)
        if j > i:
            return "xml", data[i:j + len(end)]
    return None, None


def open_document(name, data, mime=""):
    d = Doc(name, data, mime)
    d.ftype = sniff(data, name, mime)
    try:
        if not data:
            d.error = "the file is empty"
        elif d.ftype == "pdf":
            _open_pdf(d, data)
        elif d.ftype == "xml":
            _open_xml(d, data)
        elif d.ftype.startswith("image:"):
            _open_image(d, data)
        elif d.ftype == "docx":
            d.text = _docx_text(data)
        elif d.ftype == "xlsx":
            d.text = _xlsx_text(data)
        elif d.ftype == "html":
            d.text = html_to_text(data.decode("utf-8", "replace"))
        elif d.ftype == "text":
            d.text = data.decode("utf-8", "replace")
        elif d.ftype == "p7m":
            kind, inner = _signed_content(data)
            d.notes.append("signed envelope (.p7m): content read, signature not checked")
            if kind == "pdf":
                _open_pdf(d, inner)
            elif kind == "xml":
                _open_xml(d, inner)
            else:
                d.error = "no content could be taken out of the signed envelope"
        else:
            d.error = "this reader does not open files of this type (%s)" % (
                "archive" if d.ftype == "zip" else os.path.splitext(name)[1] or mime or "unknown")
        if not d.error and not d.text.strip() and not d.images:
            d.error = "the file opens but holds no text and no picture"
    except Exception as e:
        d.error = "the file will not open (%s: %s)" % (type(e).__name__, str(e)[:120])
    if d.error:
        d.text, d.images, d.einvoice, d.read_source = "", [], None, "other"
    if len(d.text) > MAX_TEXT:
        d.text, d.truncated = d.text[:MAX_TEXT], True
        d.notes.append("the document is very long; only the first %d characters were read" % MAX_TEXT)
    return d
