"""Protect, unlock, redact."""

import io
import math
import re
import secrets

import pikepdf
import pypdfium2
from PIL import ImageDraw

from .common import open_pdf, out_path, save_pdf, shown_size
from . import nepali, ocr
from .errors import ToolError


def protect(ctx, sources, options):
    password = options["password"]
    if len(password) < 4:
        raise ToolError("Choose a password of at least 4 characters.")
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Locking {source.name}")
        with open_pdf(source) as pdf:
            save_pdf(
                pdf,
                out_path(ctx, f"{source.stem} protected", "pdf"),
                encryption=pikepdf.Encryption(
                    user=password,
                    # Whoever opens it with the password must not be able to lift
                    # the restrictions with the same one.
                    owner=secrets.token_urlsafe(24),
                    R=6,
                    allow=pikepdf.Permissions(
                        extract=not options.get("no_copy"),
                        print_highres=not options.get("no_print"),
                        print_lowres=not options.get("no_print"),
                        modify_other=not options.get("no_edit"),
                        modify_annotation=not options.get("no_edit"),
                        modify_assembly=not options.get("no_edit"),
                        modify_form=not options.get("no_edit"),
                        accessibility=True,
                    ),
                ),
            )


def unlock(ctx, sources, options):
    password = options.get("password") or ""
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Unlocking {source.name}")
        try:
            pdf = pikepdf.open(source.path, password=password)
        except pikepdf.PasswordError:
            raise ToolError(
                f"That password does not open {source.name}."
                if password
                else f"{source.name} needs its password to open. Type it, and the copy you get will need none."
            )
        except Exception:
            raise ToolError(f"{source.name} could not be read as a PDF. Try Repair PDF on it.")
        with pdf:
            if not pdf.is_encrypted:
                ctx.note(f"{source.name} had no password.")
            save_pdf(pdf, out_path(ctx, f"{source.stem} unlocked", "pdf"), encryption=False)


# --- redact ------------------------------------------------------------------

PRESETS = {
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    # Nepali mobiles and land lines, and anything written as an international number
    "phone": r"(?<![\w.])(?:\+?977[-\s]?)?(?:9[78]\d[-\s]?\d{3}[-\s]?\d{4}|0\d{1,2}[-\s]?\d{6,7})(?![\w])"
    r"|(?<!\w)\+\d{1,3}(?:[-\s]?\d){7,12}(?!\w)",
    "date": r"(?<!\d)(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})(?!\d)",
    "number": r"(?<!\w)\d[\d-]{5,}\d(?!\w)",
}


def redact(ctx, sources, options):
    """
    Blacked-out areas, gone for good.

    A black box drawn over text leaves the text in the file, where anyone can
    select it. Each page that has something redacted is turned into a picture
    with the area painted over, so what was there is not in the file at all. The
    page's other text is put back as invisible text, so the rest can still be
    searched and copied.
    """
    source = sources[0]
    areas = read_areas(options.get("areas"))
    document = pypdfium2.PdfDocument(str(source.path)) if can_open(source) else None
    try:
        with open_pdf(source) as pdf:
            find_words(ctx, document, pdf, options, areas)
            areas = {i: boxes for i, boxes in areas.items() if i < len(pdf.pages)}
            if not areas:
                raise ToolError("Nothing to redact: draw a box on a page, or enter words the file really has.")
            with pikepdf.new() as out:
                for i in range(len(pdf.pages)):
                    ctx.progress(i, len(pdf.pages), f"Page {i + 1} of {len(pdf.pages)}")
                    if i in areas:
                        add_redacted(ctx, out, document, i, areas[i], shown_size(pdf.pages[i]), options)
                        continue
                    out.pages.append(pdf.pages[i])
                    tidy_kept_page(out.pages[-1])
                for page in out.pages:
                    for key in ("/StructParents", "/PieceInfo", "/Thumb", "/Metadata"):
                        if key in page.obj:
                            del page.obj[key]
                name = out_path(ctx, f"{source.stem} redacted", "pdf")
                save_pdf(out, name)
        count = sum(len(b) for b in areas.values())
        ctx.note(
            f"{count} area{'s' if count != 1 else ''} removed on {len(areas)} page{'s' if len(areas) != 1 else ''}. "
            "The document's properties, bookmarks, attachments and comments were removed as well. "
            "Look through the result before you share it."
        )
    finally:
        if document:
            document.close()


def can_open(source):
    with open_pdf(source):
        return True


def tidy_kept_page(page):
    """Comments and fields on a page that is kept can repeat what was redacted elsewhere."""
    kept = [a for a in page.obj.get("/Annots", []) if a.get("/Subtype") == pikepdf.Name.Link and "/Dest" not in a]
    kept = [a for a in kept if (a.get("/A") or {}).get("/S") == pikepdf.Name.URI]
    if kept:
        page.obj.Annots = pikepdf.Array(kept)
    elif "/Annots" in page.obj:
        del page.obj["/Annots"]
    for key in ("/AA", "/B"):
        if key in page.obj:
            del page.obj[key]


def read_areas(raw):
    areas = {}
    if raw is not None and not isinstance(raw, list):
        raise ToolError("The areas could not be read.")
    for item in raw or []:
        try:
            page = int(item["page"])
            x, y, w, h = (float(item[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ToolError("An area could not be read.")
        if not all(math.isfinite(v) for v in (x, y, w, h)):
            raise ToolError("An area could not be read.")
        x, y = max(0.0, x), max(0.0, y)
        w, h = min(w, 1 - x), min(h, 1 - y)
        if page >= 0 and w > 0 and h > 0:
            areas.setdefault(page, []).append((x, y, w, h))
    return areas


def find_words(ctx, document, pdf, options, areas):
    patterns = []
    for word in re.split(r"[\n;]+", options.get("words") or ""):
        if word.strip():
            spaced = r"\s+".join(re.escape(p) for p in word.split())
            patterns.append(spaced)
    patterns += [PRESETS[p] for p in options.get("find") or [] if p in PRESETS]
    if not patterns:
        return
    match_case = options.get("match_case")
    expression = re.compile("|".join(f"(?:{p})" for p in patterns), 0 if match_case else re.I)
    found, unread = 0, []
    have = ocr.languages()
    language = "+".join(l for l in ("eng", "nep") if l in have)
    asks_nepali = bool(nepali.DEVANAGARI.search(options.get("words") or ""))
    for i in range(len(document)):
        ctx.progress(i, len(document), f"Searching page {i + 1} of {len(document)}")
        chars, text = page_chars(document, i)
        pages = [(chars, text)] if text.strip() else []
        if language and (not pages or (asks_nepali and "nep" in have) or any(nepali.is_old_font(f) for f in font_names(pdf, i))):
            from .images import render_page

            pages.append(read_chars(ocr.words(ctx, render_page(document, i, 300), language)))
        if not pages:
            unread.append(str(i + 1))
        for chars, text in pages:
            for match in expression.finditer(text):
                boxes = [chars[n] for n in range(match.start(), match.end()) if chars[n]]
                for line in by_line(boxes):
                    if not any(mostly_inside(line, other) for other in areas.get(i, [])):
                        areas.setdefault(i, []).append(line)
                        found += 1
    if unread:
        ctx.note(
            f"Page{'s' if len(unread) > 1 else ''} {', '.join(unread[:20])} hold no text to search (a scan, perhaps). "
            "Run OCR PDF first, or draw boxes on them."
        )
    ctx.data["found"] = found


def page_chars(document, index):
    """[(x, y, w, h) as fractions of the shown page, or None] and the page's text, matching one to one."""
    page = document[index]
    w, h = page.get_size()
    text_page = page.get_textpage()
    chars, text = [], []
    to_shown = shown_mapper(page)
    for n in range(text_page.count_chars()):
        letter = text_page.get_text_range(n, 1)
        if not letter:
            continue
        letter = letter[0]
        try:
            # the loose box is the whole letter cell, so nothing of it peeks out
            left, bottom, right, top = text_page.get_charbox(n, loose=True)
            x0, y0 = to_shown(left, top)
            x1, y1 = to_shown(right, bottom)
            box = (min(x0, x1) / w, min(y0, y1) / h, abs(x1 - x0) / w, abs(y1 - y0) / h)
            if box[2] <= 0 or box[3] <= 0:
                box = None
        except Exception:
            box = None
        chars.append(box)
        text.append(letter if letter not in "\r\n\x02" else " ")
    text_page.close()
    return chars, "".join(text)


def mostly_inside(a, b):
    wide = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    high = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return wide > 0 and high > 0 and wide * high > 0.98 * a[2] * a[3]


def read_chars(words):
    """Words read by OCR, as `page_chars` gives them: every letter has its word's box."""
    chars, text = [], []
    for word, x, y, w, h in words:
        chars += [(x, y, w, h)] * len(word) + [None]
        text.append(word + " ")
    return chars, "".join(text)


def font_names(pdf, index):
    try:
        fonts = (pdf.pages[index].obj.get("/Resources") or {}).get("/Font") or {}
        return [str(f.get("/BaseFont", "")) for f in fonts.values()]
    except Exception:
        return []


def shown_mapper(page):
    """PDF point -> point on the shown page, top-left origin, in points."""
    left, bottom, right, top = page.get_cropbox(fallback_ok=True)
    media = page.get_mediabox(fallback_ok=True)
    left, bottom = max(left, media[0]), max(bottom, media[1])
    right, top = min(right, media[2]), min(top, media[3])
    turn = page.get_rotation()

    def to(x, y):
        if turn == 90:
            return y - bottom, x - left
        if turn == 180:
            return right - x, y - bottom
        if turn == 270:
            return top - y, right - x
        return x - left, top - y

    return to


def by_line(boxes):
    """Letters' boxes joined into one per line of text, a little wider than the ink."""
    lines = []
    for x, y, w, h in boxes:
        for line in lines:
            if abs((line[1] + line[3]) / 2 - (y + h / 2)) < max(h, line[3] - line[1]) * 0.6:
                line[0], line[1] = min(line[0], x), min(line[1], y)
                line[2], line[3] = max(line[2], x + w), max(line[3], y + h)
                break
        else:
            lines.append([x, y, x + w, y + h])
    return [(a - 0.001, b - 0.001, c - a + 0.002, d - b + 0.002) for a, b, c, d in lines]


def add_redacted(ctx, out, document, index, boxes, size, options):
    from .images import render_page

    image = render_page(document, index, options.get("dpi") or 200)
    draw = ImageDraw.Draw(image)
    fill = {"black": "#000000", "white": "#ffffff", "gray": "#9ca3af"}[options.get("fill") or "black"]
    for x, y, w, h in boxes:
        draw.rectangle(
            (x * image.width - 1, y * image.height - 1, (x + w) * image.width + 1, (y + h) * image.height + 1), fill=fill
        )
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85, optimize=True)
    stream = pikepdf.Stream(out, buffer.getvalue())
    stream.Type, stream.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
    stream.Width, stream.Height, stream.BitsPerComponent = image.width, image.height, 8
    stream.ColorSpace, stream.Filter = pikepdf.Name.DeviceRGB, pikepdf.Name.DCTDecode
    out.add_blank_page(page_size=size)
    page = out.pages[-1]
    name = page.add_resource(out.make_indirect(stream), pikepdf.Name.XObject)
    page.contents_add(f"q {size[0]:.3f} 0 0 {size[1]:.3f} 0 0 cm {name} Do Q".encode())
    chars, text = page_chars(document, index)
    if nepali.DEVANAGARI.search(text):
        # Nepali's letters are not reliably where their shapes are, so a kept
        # word could carry part of a removed one. Read what is left to see.
        have = ocr.languages()
        if "nep" in have and "eng" in have:
            words = [w for w in ocr.words(ctx, image, "nep+eng") if not any(touches(w[1:], b) for b in boxes)]
        else:
            words = kept_words(chars, text, boxes)
    else:
        words = kept_words(chars, text, boxes)
    if words:
        add_hidden_text(out, page, words, size)


def touches(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


PLAIN = re.compile(r"^[\u0020-\u024f\u2010-\u203a\u20a8\u20b9]+$")


def kept_words(chars, text, boxes):
    """
    [(word, x, y, w, h)]: each word none of whose letters is under a redacted
    area. A word with a letter that has no place of its own is left out, and so
    is one in a script whose letters are not where their shapes are.
    """

    def covered(c):
        return any(touches(c, b) for b in boxes)

    words = []
    for match in re.finditer(r"\S+", text):
        cells = chars[match.start():match.end()]
        if not all(cells) or not PLAIN.match(match.group()) or any(covered(c) for c in cells):
            continue
        x0, y0 = min(c[0] for c in cells), min(c[1] for c in cells)
        x1, y1 = max(c[0] + c[2] for c in cells), max(c[1] + c[3] for c in cells)
        words.append((match.group(), x0, y0, x1 - x0, y1 - y0))
    return words


def hidden_font(pdf):
    """A font whose letters have no ink, for text that is there to be found, not seen.

    Built once per document and kept on the document itself, so it goes when
    the document does. (It used to be kept by id(pdf): a document made after
    one was freed can get the same id, and was handed the dead one's font,
    which failed the save.)
    """
    font = getattr(pdf, "_hidden_font", None)
    if font is not None:
        return font
    from fontTools.fontBuilder import FontBuilder
    from fontTools.ttLib.tables._g_l_y_f import Glyph

    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef"])
    builder.setupCharacterMap({})
    builder.setupGlyf({".notdef": Glyph()})
    builder.setupHorizontalMetrics({".notdef": (500, 0)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Hidden", "styleName": "Regular"})
    builder.setupOS2(sTypoAscender=800, sTypoDescender=-200)
    builder.setupPost()
    buffer = io.BytesIO()
    builder.save(buffer)
    program = pikepdf.Stream(pdf, buffer.getvalue())
    program.Length1 = len(buffer.getvalue())
    name = pikepdf.Name("/HiddenText")
    descriptor = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.FontDescriptor, FontName=name, Flags=4, FontBBox=[0, 0, 500, 1000], ItalicAngle=0,
            Ascent=800, Descent=-200, CapHeight=800, StemV=80, FontFile2=program,
        )
    )
    to_unicode = pikepdf.Stream(
        pdf,
        b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /Adobe-Identity-UCS def\n"
        b"/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        b"1 beginbfrange\n<0000> <FFFF> <0000>\nendbfrange\nendcmap\nend\nend\n",
    )
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type0, BaseFont=name, Encoding=pikepdf.Name("/Identity-H"),
            ToUnicode=to_unicode,
            DescendantFonts=[
                pdf.make_indirect(
                    pikepdf.Dictionary(
                        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.CIDFontType2, BaseFont=name, DW=500,
                        FontDescriptor=descriptor, CIDToGIDMap=pikepdf.Stream(pdf, b"\x00" * 131072),
                        CIDSystemInfo=pikepdf.Dictionary(Registry="Adobe", Ordering="Identity", Supplement=0),
                    )
                )
            ],
        )
    )
    pdf._hidden_font = font
    return font


def add_hidden_text(pdf, page, words, size):
    font = page.add_resource(hidden_font(pdf), pikepdf.Name.Font)
    w, h = size
    parts = ["q BT 3 Tr"]
    for word, x, y, ww, wh in words:
        points = max(wh * h, 1) * 0.8
        codes = (word + " ").encode("utf-16-be").hex()
        natural = len(word) * points * 0.5
        stretch = 100 * ww * w / natural if natural else 100
        parts.append(
            f"{font} {points:.2f} Tf {stretch:.2f} Tz 1 0 0 1 {x * w:.2f} {h - (y + wh) * h + points * 0.2:.2f} Tm <{codes}> Tj"
        )
    parts.append("ET Q")
    page.contents_add("\n".join(parts).encode())
