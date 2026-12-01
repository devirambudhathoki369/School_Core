"""PDF to Word, PowerPoint, Excel and Markdown."""

import io
import re
import zipfile

import pypdfium2

from . import layout
from .common import open_pdf, out_path, parse_pages, save_pdf
from .errors import ToolError
from .office import to_older

DEVANAGARI = re.compile(r"[\u0900-\u097f]")


def readable(ctx, source, options, pages=None):
    """Pages of a PDF, its scanned ones read with OCR first when asked to."""
    with open_pdf(source) as pdf:
        chosen = parse_pages(options.get("pages"), len(pdf.pages)) if pages is None else pages
    read = layout.read(ctx, source, chosen)
    if layout.has_text(read):
        return source, read
    if options.get("ocr", "auto") == "off":
        raise ToolError(f"{source.name} holds no text: it is a scan. Turn on “Read scanned pages”.")
    from . import ocr

    ctx.progress(0, 1, "Reading the scanned pages")
    wanted = (options.get("ocr_language") or "eng+nep").split("+")
    have = [l for l in wanted if l in ocr.languages()] or wanted
    made = ocr.searchable(ctx, source, "+".join(have), chosen, force=True)
    read = layout.read(ctx, made, chosen, pictures=False)
    if not layout.has_text(read):
        raise ToolError(f"No text could be found in {source.name}.")
    ctx.note("This was a scan, so its text was read from the picture. Check names and numbers against the original.")
    return made, read


# --- Word --------------------------------------------------------------------


def to_word(ctx, sources, options):
    for source in sources:
        _, pages = readable(ctx, source, options)
        target = out_path(ctx, source.stem, "docx")
        build_word(ctx, pages, options).save(str(target))
        if options.get("format") == "doc":
            to_older(ctx, target, "doc")


def build_word(ctx, pages, options):
    """
    A Word file whose pages hold what the PDF's pages hold. Every line is given
    the height it had, and every gap the room it had, so that a page's text takes
    one page: Word's own spacing is looser and would push the end of each page
    onto another.
    """
    from docx import Document
    from docx.enum.section import WD_ORIENT, WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    document = Document()
    body = document.styles["Normal"]
    body.font.name, body.font.size = "Calibri", Pt(11)
    body.paragraph_format.space_after = Pt(0)
    aligned = {
        "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }
    repeated = layout.running_lines(pages)
    if not options.get("drop_running"):
        repeated = running_parts(pages, repeated)
    pages = layout.without_lines(pages, set(repeated))
    for n, page in enumerate(pages):
        ctx.progress(n, len(pages), f"Writing page {n + 1} of {len(pages)}")
        new_size = n == 0 or size_of(page) != size_of(pages[n - 1])
        section = document.sections[-1]
        if new_size:
            if n:
                section = document.add_section(WD_SECTION.NEW_PAGE)
            section.page_width, section.page_height = Pt(page.width), Pt(page.height)
            section.orientation = WD_ORIENT.LANDSCAPE if page.width > page.height else WD_ORIENT.PORTRAIT
            # the pages that will share these margins: none of them may lose room to the cover's
            same = [p for p in pages[n:] if size_of(p) == size_of(page)]
            left, top, right, bottom = margins(same, repeated if isinstance(repeated, dict) else {})
            section.left_margin, section.right_margin = Pt(left), Pt(right)
            section.top_margin, section.bottom_margin = Pt(top), Pt(bottom)
            section.header_distance = section.footer_distance = Pt(0)
            if isinstance(repeated, dict) and n == 0:
                write_running(section, repeated, pages, aligned)
        left, top = section.left_margin.pt, section.top_margin.pt
        room = page.width - left - section.right_margin.pt
        blocks = page.blocks
        breaks = n > 0 and not new_size
        if breaks and (not blocks or not isinstance(blocks[0], layout.Para)):
            tiny(document).paragraph_format.page_break_before = True
            breaks = False
        blocks = [b for b in blocks if not isinstance(b, layout.Picture) or b.data]
        for block, gap in fitted(blocks, top, page.height - top - section.bottom_margin.pt):
            box = layout.box_of(block)
            if isinstance(block, layout.Para):
                paragraph = add_paragraph(document, block, gap, left, aligned, box)
            elif isinstance(block, layout.Table):
                if gap > 2:
                    tiny(document, gap)
                add_table(document, block, room)
                tiny(document)
                continue
            else:
                wide = min(box[2] - box[0], room)
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.space_before = Pt(min(gap, 600))
                paragraph.paragraph_format.line_spacing = 1.0
                paragraph.add_run().add_picture(io.BytesIO(block.data), width=Pt(wide))
                middle = (box[0] + box[2]) / 2
                if abs(middle - page.width / 2) < 0.08 * page.width and wide < 0.8 * room:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                elif box[0] > page.width * 0.55:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            if breaks:
                paragraph.paragraph_format.page_break_before = True
                breaks = False
    return document


def tiny(document, gap=0.0):
    """An empty line one point high: to break a page at, or to keep tables apart."""
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    paragraph = document.add_paragraph()
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    paragraph.paragraph_format.line_spacing = Pt(1)
    paragraph.paragraph_format.space_before = Pt(min(max(0, gap - 1), 600))
    paragraph.add_run().font.size = Pt(1)
    return paragraph


def size_of(page):
    return round(page.width), round(page.height)


def height_of(block):
    """How much of a page a block takes up in Word."""
    box = layout.box_of(block)
    if isinstance(block, layout.Para):
        return pitch_of(block) * len(block.lines)
    # a line holding a picture, and a table's own edges, are a little taller
    return box[3] - box[1] + 3


def fitted(blocks, top, room):
    """
    [(block, the gap above it)], the gaps made smaller where a page would not
    hold it all: two columns read one after the other take more height than they
    did side by side.
    """
    out, reached = [], top
    for block in blocks:
        box = layout.box_of(block)
        out.append([block, min(max(0.0, box[1] - reached), 600)])
        # below a paragraph's last line is the rest of that line's own height
        reached = box[1] + height_of(block)
    tall, gaps = sum(height_of(b) for b, _ in out), sum(g for _, g in out)
    spare = room * 0.97 - tall
    if gaps > spare:
        scale = max(0.0, spare / gaps) if gaps else 0
        for item in out:
            item[1] *= scale
    return out


def running_parts(pages, repeated):
    """
    {key: {"top", "text", "line", "start"}} for the lines that repeat and can be
    Word's own header or footer: the same words on each page, with no number or
    one that goes up by one a page. The rest stay where they are.
    """
    out = {}
    for key in repeated:
        found = [(n, line) for n, page in enumerate(pages) for line in page.lines if layout.key_of(line) == key]
        numbers = [re.findall(r"\d+", line.text) for _, line in found]
        start = None
        if any(numbers):
            if any(len(x) != 1 for x in numbers):
                continue
            starts = {int(x[0]) - n for x, (n, _) in zip(numbers, found)}
            if len(starts) != 1 or min(starts) < 0:
                continue
            start = starts.pop()
        first, line = found[0]
        out[key] = {"top": line.top < 0.5 * pages[first].height, "line": line, "start": start, "first": first, "page": pages[first]}
    if len({v["start"] for v in out.values() if v["start"] is not None}) > 1:
        return {}
    return out


def write_running(section, parts, pages, aligned):
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    # a cover that has none of them keeps none of them
    if parts and all(p["first"] > 0 for p in parts.values()):
        section.different_first_page_header_footer = True
    starts = [p["start"] for p in parts.values() if p["start"] is not None]
    if starts and starts[0] != 1:
        number = OxmlElement("w:pgNumType")
        number.set(qn("w:start"), str(starts[0]))
        section._sectPr.append(number)
    for is_top, place in ((True, section.header), (False, section.footer)):
        mine = sorted((p for p in parts.values() if p["top"] == is_top), key=lambda p: p["line"].top)
        if not mine:
            continue
        page = mine[0]["page"]
        if is_top:
            section.header_distance = Pt(max(0, min(p["line"].top for p in mine)))
        else:
            section.footer_distance = Pt(max(0, page.height - max(p["line"].bottom for p in mine) - 2))
        rows = []
        for part in mine:
            if rows and abs(rows[-1][0]["line"].top - part["line"].top) < 4:
                rows[-1].append(part)
            else:
                rows.append([part])
        for n, row in enumerate(rows):
            paragraph = place.paragraphs[0] if n == 0 else place.add_paragraph()
            paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(0)
            row.sort(key=lambda p: p["line"].x0)
            line = row[0]["line"]
            middle = (line.x0 + line.x1) / 2
            if len(row) > 1:
                # the footer style's own tab stops are for other margins than these
                for part in row[1:]:
                    end = part["line"]
                    paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(end.x1 - section.left_margin.pt), WD_TAB_ALIGNMENT.RIGHT)
            elif abs(middle - page.width / 2) < 0.04 * page.width:
                paragraph.alignment = aligned["center"]
            elif line.x0 > 0.55 * page.width:
                paragraph.alignment = aligned["right"]
            for k, part in enumerate(row):
                if k:
                    paragraph.add_run("\t")
                for run in part["line"].runs:
                    pieces = re.split(r"(\d+)", run.text) if part["start"] is not None else [run.text]
                    for piece in pieces:
                        copy = layout.Run(piece, run.size, run.bold, run.italic, run.color, run.font)
                        if part["start"] is not None and piece.isdigit():
                            add_field(paragraph, copy)
                        else:
                            add_run(paragraph, copy)


def add_field(paragraph, run):
    """The number of the page, as Word keeps it."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    before = len(paragraph.runs)
    add_run(paragraph, run)
    made = paragraph.runs[before]
    made.text = ""
    for kind in ("begin", None, "end"):
        if kind is None:
            code = OxmlElement("w:instrText")
            code.set(qn("xml:space"), "preserve")
            code.text = "PAGE"
        else:
            code = OxmlElement("w:fldChar")
            code.set(qn("w:fldCharType"), kind)
        made._element.append(code)


def margins(pages, repeated):
    """The margins that leave every one of these pages the room it uses, headers and footers apart."""
    boxes = [(layout.box_of(b), p) for p in pages for b in p.blocks]
    if not boxes:
        return 72, 72, 72, 72
    left = min(b[0] for b, _ in boxes)
    right = min(p.width - b[2] for b, p in boxes)
    top = min(b[1] for b, _ in boxes)
    bottom = min(p.height - b[3] for b, p in boxes)
    foot = bottom * 0.5
    # Word's own footer pushes the text up when it reaches into it
    lines = [p["page"].height - p["line"].top for p in repeated.values() if not p["top"]]
    foot = max(foot, min(max(lines, default=0), bottom))
    return max(18, min(left, 108)), max(12, min(top, 108)), max(18, min(right, 108)), max(8, min(foot, 90))


def pitch_of(para):
    """How far each line of a paragraph is below the one before it."""
    steps = [b.top - a.top for a, b in zip(para.lines, para.lines[1:]) if b.top > a.top]
    high = max(l.bottom - l.top for l in para.lines)
    return max(high, sorted(steps)[len(steps) // 2]) if steps else high * 1.18


def add_paragraph(document, para, gap, left, aligned, box):
    from docx.enum.text import WD_LINE_SPACING, WD_TAB_ALIGNMENT
    from docx.shared import Pt

    if para.kind == "heading":
        paragraph = document.add_paragraph(style=f"Heading {para.level}")
        paragraph.paragraph_format.keep_with_next = False
    elif para.kind == "bullet":
        paragraph = document.add_paragraph(style="List Bullet")
    else:
        paragraph = document.add_paragraph()
    form = paragraph.paragraph_format
    pitch = pitch_of(para)
    form.space_before, form.space_after = Pt(min(round(gap, 1), 600)), Pt(0)
    form.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    form.line_spacing = Pt(round(pitch, 2))
    form.widow_control = False
    if para.align in aligned:
        paragraph.alignment = aligned[para.align]
    elif para.kind in ("text", "number") and box[0] - left > 8:
        form.left_indent = Pt(min(box[0] - left, 280))
    if para.kind == "number":
        add_run(paragraph, layout.Run(f"{para.marker}\t", para.size, para.bold))
        form.first_line_indent = Pt(-18)
        form.left_indent = Pt(max(18, box[0] - left + 18))
        form.tab_stops.add_tab_stop(form.left_indent)
    for run in para.runs:
        add_run(paragraph, run)
    tabs = [l for l in para.lines if "\t" in l.text]
    if tabs:
        right = max(l.x1 for l in para.lines) - left
        if sum(l.text.count("\t") for l in tabs) == len(tabs):
            form.tab_stops.add_tab_stop(Pt(max(36, right)), WD_TAB_ALIGNMENT.RIGHT)
    return paragraph


def xml_text(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)


def add_run(paragraph, run):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    text = xml_text(run.text)
    if not text:
        return
    made = paragraph.add_run(text)
    size = max(4, min(round(run.size * 2) / 2, 120))
    made.font.size = Pt(size)
    made.font.bold = run.bold or None
    made.font.italic = run.italic or None
    if run.color != "#000000":
        made.font.color.rgb = RGBColor.from_string(run.color[1:].upper())
    else:
        made.font.color.rgb = RGBColor(0, 0, 0)
    made.font.underline = True if run.link else None
    if run.font:
        made.font.name = run.font
    # Nepali is a "complex script" to Word: it takes its own font and size.
    properties = made._element.get_or_add_rPr()
    if DEVANAGARI.search(text):
        fonts = properties.get_or_add_rFonts()
        fonts.set(qn("w:cs"), run.font or "Noto Sans Devanagari")
        complex_size = OxmlElement("w:szCs")
        complex_size.set(qn("w:val"), str(int(size * 2)))
        properties.append(complex_size)
        if run.bold:
            properties.append(OxmlElement("w:bCs"))


def add_table(document, table, room):
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    columns = max(len(r) for r in table.rows)
    made = document.add_table(rows=0, cols=columns)
    made.style = "Table Grid"
    made.autofit = False
    total = sum(table.widths) or 1
    scale = min(1, room / total) if table.widths else 1
    looks = {(c["row"], c["column"]): c for c in table.cells}
    for r, values in enumerate(table.rows):
        row = made.add_row()
        tall = [c["box"][3] - c["box"][1] for (n, _), c in looks.items() if n == r]
        if tall:
            row.height, row.height_rule = Pt(min(tall)), WD_ROW_HEIGHT_RULE.AT_LEAST
        for i in range(columns):
            cell, look = row.cells[i], looks.get((r, i))
            cell.width = Pt(table.widths[i] * scale if table.widths else room / columns)
            for n, part in enumerate((values[i] if i < len(values) else "").split("\n")):
                paragraph = cell.paragraphs[0] if n == 0 else cell.add_paragraph()
                paragraph.paragraph_format.line_spacing = 1.0
                paragraph.paragraph_format.space_after = Pt(0)
                if look:
                    add_run(paragraph, layout.Run(part, look["size"], look["bold"], False, look["color"]))
                    if look["align"] == "right":
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    elif look["align"] == "center":
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                else:
                    paragraph.add_run(xml_text(part))


# --- PowerPoint --------------------------------------------------------------


def to_powerpoint(ctx, sources, options):
    """
    A slide for each page: the page's drawing as the background, its text in
    boxes that can be edited, and its pictures as pictures.
    """
    from pptx import Presentation
    from pptx.util import Pt

    from .content import strip_text

    for source in sources:
        used, pages = readable(ctx, source, options)
        scanned = used is not source
        bare = ctx.scratch(".pdf")
        with open_pdf(source) as pdf:
            for page in pages:
                try:
                    strip_text(pdf, pdf.pages[page.number])
                except Exception:
                    ctx.note(f"Page {page.number + 1} kept its text in the background as well.")
            save_pdf(pdf, bare)
        show = Presentation()
        show.slide_width, show.slide_height = Pt(pages[0].width), Pt(pages[0].height)
        blank = show.slide_layouts[6]
        document = pypdfium2.PdfDocument(str(bare))
        try:
            for n, page in enumerate(pages):
                ctx.progress(n, len(pages), f"Slide {n + 1} of {len(pages)}")
                slide = show.slides.add_slide(blank)
                scale = min(show.slide_width / Pt(page.width), show.slide_height / Pt(page.height))
                image = document[page.number].render(scale=2, draw_annots=True).to_pil().convert("RGB")
                if image.getextrema() != ((255, 255),) * 3:
                    buffer = io.BytesIO()
                    colours = image.getcolors(4096)
                    if colours:
                        image.save(buffer, "PNG", optimize=True)
                    else:
                        image.save(buffer, "JPEG", quality=88)
                    slide.shapes.add_picture(
                        io.BytesIO(buffer.getvalue()), 0, 0, int(Pt(page.width) * scale), int(Pt(page.height) * scale)
                    )
                if scanned:
                    slide.notes_slide.notes_text_frame.text = xml_text("\n".join(p.text for p in page.paras))
                    continue
                for block in page.blocks:
                    if isinstance(block, layout.Para):
                        add_textbox(slide, block, scale)
                    elif isinstance(block, layout.Table):
                        add_cells(slide, block, scale)
        finally:
            document.close()
        if scanned:
            ctx.note("The pages are scans, so each slide shows the scan and its text is in the notes.")
        show.core_properties.title = source.stem
        target = out_path(ctx, source.stem, "pptx")
        show.save(str(target))
        if options.get("format") == "ppt":
            to_older(ctx, target, "ppt")


def add_textbox(slide, para, scale):
    """A paragraph in a box of its own, its lines broken where the page breaks them."""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt

    x0, top, x1, bottom = para.box
    # a little wider than the text: another computer's copy of the font may be
    more = (x1 - x0) * 0.12 + 8
    left = {"center": x0 - more / 2, "right": x0 - more}.get(para.align, x0)
    shape = slide.shapes.add_textbox(
        int(Pt(left) * scale), int(Pt(top) * scale), int(Pt(x1 - x0 + more) * scale), int(Pt(bottom - top) * scale)
    )
    frame = shape.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = MSO_ANCHOR.TOP
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    paragraph = frame.paragraphs[0]
    paragraph.alignment = {"center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}.get(para.align)
    steps = [b.top - a.top for a, b in zip(para.lines, para.lines[1:]) if b.top > a.top]
    if steps:
        paragraph.line_spacing = Pt(max(4, sum(steps) / len(steps)) * scale)
    for n, line in enumerate(para.lines):
        if n:
            paragraph.add_line_break()
        runs = line.runs
        if n == 0 and para.marker:
            runs = [layout.Run(f"{para.marker} ", para.size, para.bold, color=runs[0].color if runs else "#000000")] + runs
        for run in runs:
            style(paragraph.add_run(), run, scale)


def style(made, run, scale):
    from pptx.dml.color import RGBColor
    from pptx.util import Pt

    made.text = xml_text(run.text)
    made.font.size = Pt(max(1, round(run.size * scale, 1)))
    made.font.bold, made.font.italic = run.bold or None, run.italic or None
    made.font.color.rgb = RGBColor.from_string(run.color[1:].upper())
    if run.font:
        made.font.name = run.font
    if run.link:
        made.hyperlink.address = run.link


def add_cells(slide, table, scale):
    """A table's text in boxes over its drawn lines, which are in the background."""
    from pptx.dml.color import RGBColor
    from pptx.util import Pt

    x0, top, x1, bottom = table.box
    columns = max(len(r) for r in table.rows)
    widths = table.widths or [(x1 - x0) / columns] * columns
    shape = slide.shapes.add_table(
        len(table.rows), columns, int(Pt(x0) * scale), int(Pt(top) * scale), int(Pt(x1 - x0) * scale), int(Pt(bottom - top) * scale)
    ).table
    shape.first_row = shape.horz_banding = False
    for i, width in enumerate(widths[:columns]):
        shape.columns[i].width = int(Pt(width) * scale)
    high = (bottom - top) / len(table.rows)
    looks = {(c["row"], c["column"]): c for c in table.cells}
    for r, values in enumerate(table.rows):
        tall = [c["box"][3] - c["box"][1] for (n, _), c in looks.items() if n == r]
        shape.rows[r].height = int(Pt(min(tall) if tall else high) * scale)
        for c in range(columns):
            cell = shape.cell(r, c)
            cell.fill.background()
            cell.margin_left = cell.margin_right = int(Pt(3) * scale)
            cell.margin_top = cell.margin_bottom = 0
            cell.text = xml_text(values[c] if c < len(values) else "")
            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:
                    look = looks.get((r, c))
                    run.font.size = Pt(max(4, (look["size"] if look else min(12, high * 0.5)) * scale))
                    run.font.bold = (look["bold"] if look else False) or None
                    run.font.color.rgb = RGBColor.from_string((look["color"] if look else "#000000")[1:].upper())


# --- Excel -------------------------------------------------------------------

NUMBER = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?\)?$")


def to_excel(ctx, sources, options):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    for source in sources:
        _, pages = readable(ctx, source, options)
        book = Workbook()
        book.remove(book.active)
        one = book.create_sheet("All pages") if options["sheets"] == "one" else None
        tables_found = 0
        for n, page in enumerate(pages):
            ctx.progress(n, len(pages), f"Page {n + 1} of {len(pages)}")
            groups = page_rows(page, options["take"])
            tables_found += sum(1 for kind, _ in groups if kind == "table")
            if not groups:
                continue
            sheet = one or book.create_sheet(f"Page {page.number + 1}")
            row = sheet.max_row + 2 if one is not None and sheet.max_row > 1 else 1
            for kind, rows in groups:
                for r, values in enumerate(rows):
                    for c, value in enumerate(values):
                        if value == "":
                            continue
                        cell = sheet.cell(row=row, column=c + 1)
                        put(cell, value, options.get("numbers", True))
                        cell.alignment = Alignment(wrap_text="\n" in value, vertical="top")
                        if kind == "table" and r == 0:
                            cell.font = Font(bold=True)
                    row += 1
                row += 1
        if not book.worksheets or all(s.max_row == 1 and s["A1"].value is None for s in book.worksheets):
            raise ToolError(f"No tables were found in {source.name}. Choose “All the text” to take everything.")
        for sheet in book.worksheets:
            for i, column in enumerate(sheet.iter_cols(), 1):
                longest = max((len(line) for cell in column if cell.value is not None for line in str(cell.value).split("\n")), default=8)
                sheet.column_dimensions[get_column_letter(i)].width = max(8, min(longest + 2, 60))
        if not tables_found:
            ctx.note("No ruled tables were found, so columns were worked out from the spacing.")
        book.save(str(out_path(ctx, source.stem, "xlsx")))


def put(cell, value, numbers):
    """A value as text, or as a number when that loses nothing."""
    text = value.strip()
    plain = text.replace(",", "").strip("()")
    if numbers and NUMBER.match(text) and not (plain.lstrip("-").startswith("0") and len(plain.lstrip("-")) > 1 and "." not in plain):
        digits = plain.lstrip("-").replace(".", "")
        # phone numbers, receipt numbers and the like are names, not amounts
        if len(digits) <= 9 or "." in plain or "," in text:
            number = float(plain) if "." in plain else int(plain)
            cell.value = -number if text.startswith("(") and text.endswith(")") else number
            if "," in text:
                cell.number_format = "#,##0.00" if "." in text else "#,##0"
            elif "." in plain:
                cell.number_format = "0." + "0" * len(plain.split(".")[1])
            return
    cell.value = xml_text(value)
    cell.data_type = "s"  # never a formula, whatever it starts with


def page_rows(page, take):
    out = []
    loose = []
    for block in page.blocks:
        if isinstance(block, layout.Table):
            if loose:
                out.append(("text", grid(loose)))
                loose = []
            out.append(("table", block.rows))
        elif isinstance(block, layout.Para):
            loose += block.lines
    if loose:
        out.append(("text", grid(loose)))
    if take == "tables":
        tables = [g for g in out if g[0] == "table"]
        if tables:
            return tables
        return [g for g in out if max((len(r) for r in g[1]), default=0) >= 3]
    return out


def grid(lines):
    """Lines with gaps in them -> rows of cells, the gaps lined up into columns."""
    lines = sorted(lines, key=lambda l: (l.top, l.x0))
    rows = []
    for line in lines:
        if rows and abs(rows[-1][0].top - line.top) < 0.5 * line.size:
            rows[-1].append(line)
        else:
            rows.append([line])
    pieces = []
    for row in rows:
        cells = []
        for line in sorted(row, key=lambda l: l.x0):
            parts = line.text.split("\t")
            step = (line.x1 - line.x0) / max(1, len(parts))
            for i, part in enumerate(parts):
                cells.append((line.x0 + i * step, part.strip()))
        pieces.append(cells)
    starts = sorted(x for cells in pieces for x, _ in cells)
    columns = []
    for x in starts:
        if not columns or x - columns[-1] > 14:
            columns.append(x)
    if len(columns) > 60:
        columns = columns[:60]
    out = []
    for cells in pieces:
        values = [""] * len(columns)
        for x, text in cells:
            i = max((n for n, c in enumerate(columns) if c <= x + 14), default=0)
            values[i] = f"{values[i]} {text}".strip() if values[i] else text
        out.append(values)
    wide = max((i + 1 for values in out for i, v in enumerate(values) if v), default=1)
    return [values[:wide] for values in out]


# --- Markdown ----------------------------------------------------------------


def to_markdown(ctx, sources, options):
    for source in sources:
        _, pages = readable(ctx, source, options)
        text, pictures = markdown(pages, with_pictures=options.get("pictures"), drop=options.get("drop_running", True))
        if pictures:
            with zipfile.ZipFile(out_path(ctx, f"{source.stem} markdown", "zip"), "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(f"{source.stem}.md", text)
                for name, data in pictures:
                    bundle.writestr(f"pictures/{name}", data)
        else:
            out_path(ctx, source.stem, "md").write_text(text, encoding="utf-8")


def markdown(pages, with_pictures=False, drop=True):
    pages = layout.without_lines(pages, layout.running_lines(pages)) if drop else pages
    parts, pictures = [], []
    for page in pages:
        for block in page.blocks:
            if isinstance(block, layout.Para):
                line = inline(block)
                if not line.strip():
                    continue
                if block.kind == "heading":
                    parts.append("#" * max(1, block.level) + " " + re.sub(r"\*+", "", line).strip())
                elif block.kind == "bullet":
                    parts.append(f"- {line.strip()}")
                elif block.kind == "number":
                    marker = block.marker.strip("()").rstrip(".)")
                    parts.append(f"{marker}. {line.strip()}" if marker.isdigit() else f"{block.marker} {line.strip()}")
                else:
                    parts.append(line.strip())
            elif isinstance(block, layout.Table):
                parts.append(md_table(block))
            elif with_pictures and block.data:
                name = f"page-{page.number + 1}-{len(pictures) + 1}.{block.ext}"
                pictures.append((name, block.data))
                parts.append(f"![](pictures/{name})")
    text = ""
    for i, part in enumerate(parts):
        tight = i and is_item(part) and is_item(part) == is_item(parts[i - 1])
        text += ("\n" if tight else "\n\n" if i else "") + part
    return text.strip() + "\n", pictures


def is_item(part):
    return "bullet" if part.startswith("- ") else "number" if re.match(r"\d{1,3}\. ", part) else ""


def inline(para):
    out = ""
    for run in para.runs:
        text = re.sub(r"([\\`*_\[\]<>|])", r"\\\1", run.text.replace("\t", "  "))
        core = text.strip()
        if not core:
            out += text
            continue
        lead, tail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()):]
        if run.link:
            core = f"[{core}]({run.link.replace(')', '%29').replace(' ', '%20')})"
        if run.bold and para.kind != "heading":
            core = f"**{core}**"
        if run.italic:
            core = f"*{core}*"
        out += lead + core + tail
    return re.sub(r"\*\*(\s*)\*\*", r"\1", out)


def md_table(table):
    columns = max(len(r) for r in table.rows)

    def row(values):
        cells = [(values[i] if i < len(values) else "").replace("|", "\\|").replace("\n", "<br>") for i in range(columns)]
        return "| " + " | ".join(cells) + " |"

    return "\n".join([row(table.rows[0]), "|" + " --- |" * columns] + [row(r) for r in table.rows[1:]])
