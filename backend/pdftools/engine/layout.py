"""
Reading a page the way a person does: paragraphs, headings, lists, tables and
pictures in reading order, with the size, weight and colour of the text.

Word, Markdown, Excel, PowerPoint, summaries and translation all read this, so
a fix to how a page is understood reaches all of them.
"""

import re
from collections import Counter
from dataclasses import dataclass, field, replace

import pdfplumber
import pypdfium2

from . import nepali
from .errors import ToolError

BULLET = re.compile(r"^\s*([•●◦▪‣■□○·\-–—*])\s+(?=\S)")
NUMBERED = re.compile(r"^\s*((?:\(?(?:\d{1,3}|[a-zA-Z]|[ivxlc]{1,5}|[०-९]{1,3}|[क-ह])[.)])\s+)(?=\S)")


@dataclass
class Run:
    text: str
    size: float = 11
    bold: bool = False
    italic: bool = False
    color: str = "#000000"
    font: str = ""
    link: str = ""

    @property
    def style(self):
        return (round(self.size, 1), self.bold, self.italic, self.color, self.font, self.link)


@dataclass
class Line:
    runs: list
    x0: float
    x1: float
    top: float
    bottom: float
    fonts: tuple = ()
    zone: str = ""  # "top" or "foot" of the page, or neither
    kept: tuple = ()  # its runs as first read: reading a list item takes its marker off

    @property
    def text(self):
        return "".join(r.text for r in self.runs)

    @property
    def size(self):
        return max((r.size for r in self.runs), default=11)


@dataclass
class Para:
    lines: list
    kind: str = "text"  # text, heading, bullet, number
    level: int = 0
    marker: str = ""
    align: str = "left"

    @property
    def box(self):
        return (
            min(l.x0 for l in self.lines),
            min(l.top for l in self.lines),
            max(l.x1 for l in self.lines),
            max(l.bottom for l in self.lines),
        )

    @property
    def size(self):
        sizes = Counter()
        for line in self.lines:
            for run in line.runs:
                sizes[round(run.size, 1)] += len(run.text.strip())
        return sizes.most_common(1)[0][0] if sizes else 11

    @property
    def bold(self):
        runs = [r for l in self.lines for r in l.runs if r.text.strip()]
        return bool(runs) and all(r.bold for r in runs)

    @property
    def runs(self):
        """The paragraph's runs, its lines joined and a word cut by a hyphen put back."""
        out = []
        for n, line in enumerate(self.lines):
            for run in line.runs:
                if out and out[-1].style == run.style:
                    out[-1].text += run.text
                else:
                    out.append(Run(run.text, run.size, run.bold, run.italic, run.color, run.font, run.link))
            if n < len(self.lines) - 1 and out:
                tail = out[-1].text.rstrip()
                after = self.lines[n + 1].text.lstrip()
                if re.search(r"[a-z]-$", tail) and re.match(r"[a-z]", after):
                    out[-1].text = tail[:-1]
                else:
                    out[-1].text = tail + " "
        return out

    @property
    def text(self):
        return "".join(r.text for r in self.runs).strip()


@dataclass
class Table:
    rows: list
    box: tuple
    widths: list = field(default_factory=list)
    # [{"box", "text", "size", "bold", "color"}], the cells that have text
    cells: list = field(default_factory=list)


@dataclass
class Picture:
    box: tuple
    data: bytes = b""
    ext: str = "png"


@dataclass
class Page:
    number: int
    width: float
    height: float
    blocks: list
    lines: list
    words: int

    @property
    def paras(self):
        return [b for b in self.blocks if isinstance(b, Para)]


def read(ctx, source, pages=None, pictures=True, max_pages=300):
    """[Page] for a PDF already known to open without a password."""
    out = []
    try:
        document = pdfplumber.open(str(source.path))
    except Exception:
        raise ToolError(f"{source.name} could not be read. Try Repair PDF on it.")
    renderer = pypdfium2.PdfDocument(str(source.path)) if pictures else None
    try:
        total = len(document.pages)
        chosen = [i for i in (pages if pages is not None else range(total)) if 0 <= i < total]
        if len(chosen) > max_pages:
            raise ToolError(f"This tool takes at most {max_pages} pages at a time. Choose some of the pages.")
        for n, i in enumerate(chosen):
            ctx.progress(n, len(chosen), f"Reading page {n + 1} of {len(chosen)}")
            page = document.pages[i]
            try:
                out.append(read_page(ctx, source.path, page, i, renderer))
            except ToolError:
                raise
            except Exception:
                ctx.note(f"Page {i + 1} could not be read and was left out.")
                out.append(Page(i, float(page.width), float(page.height), [], [], 0))
            page.close()
    finally:
        document.close()
        if renderer:
            renderer.close()
    mark_headings(out)
    return out


def has_text(pages):
    return any(p.words for p in pages)


def read_page(ctx, path, page, index, renderer=None):
    width, height = float(page.width), float(page.height)
    tables = find_tables(page)
    boxes = [t.box for t in tables]
    chars = [c for c in page.chars if c.get("upright", True) and c["text"] and not inside_any(c, boxes)]
    chars = [c for c in chars if -2 <= c["x0"] <= width + 2 and -2 <= c["top"] <= height + 2]
    # some programs draw a letter twice, a hair apart, to make it bold
    chars = dedupe(chars)
    for n, c in enumerate(chars):
        c["_n"] = n
    lines = make_lines(chars, links_of(page))
    for line in lines:
        line.zone = "top" if line.top < 0.09 * height else "foot" if line.bottom > 0.91 * height else ""
    fix_nepali(ctx, path, page, index, renderer, lines, tables)
    for line in lines:
        line.kept = tuple(replace(r) for r in line.runs)
    blocks = list(tables)
    if renderer is not None:
        blocks += find_pictures(page, index, renderer, width, height)
    ordered = order(lines, blocks, width, height)
    words = len(page.chars)
    return Page(index, width, height, ordered, lines, words)


def fix_nepali(ctx, path, page, index, renderer, lines, tables):
    cells = [cell for table in tables for cell in table.cells]
    places = [((l.x0, l.top, l.x1, l.bottom), l.text, l.fonts) for l in lines]
    places += [(c["box"], c["text"], c["fonts"]) for c in cells]
    if not any(nepali.concerns(text, fonts) for _, text, fonts in places):
        return
    texts = nepali.Reader(ctx, path, page, index, renderer).fix(places)
    for line, text in zip(lines, texts):
        if text != line.text:
            first = max((r for r in line.runs), key=lambda r: len(r.text))
            font = "" if nepali.is_old_font(first.font) or nepali.is_old_font("".join(line.fonts)) else first.font
            line.runs = [Run(text.replace("\n", " "), first.size, first.bold, first.italic, first.color, font, first.link)]
    for cell, text in zip(cells, texts[len(lines):]):
        if text != cell["text"]:
            cell["text"] = text
            cell["table"].rows[cell["row"]][cell["column"]] = text


def inside_any(char, boxes):
    x, y = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
    return any(b[0] - 1 <= x <= b[2] + 1 and b[1] - 1 <= y <= b[3] + 1 for b in boxes)


def dedupe(chars):
    seen, out = {}, []
    for c in chars:
        key = (c["text"], round(c["x0"]), round(c["top"]))
        near = [seen.get((key[0], key[1] + dx, key[2] + dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
        twin = next((s for s in near if s is not None and abs(s["x0"] - c["x0"]) < 0.8 and abs(s["top"] - c["top"]) < 0.8), None)
        if twin is not None and c["text"].strip():
            twin["_bold"] = True
            continue
        seen[key] = c
        out.append(c)
    return out


# --- lines -------------------------------------------------------------------


def hex_color(value):
    try:
        if value is None:
            return "#000000"
        if isinstance(value, (int, float)):
            value = (value,)
        v = [max(0.0, min(1.0, float(x))) for x in value]
        if len(v) == 1:
            v = v * 3
        elif len(v) == 4:
            c, m, y, k = v
            v = [(1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)]
        if len(v) != 3:
            return "#000000"
        return "#" + "".join(f"{round(x * 255):02x}" for x in v)
    except Exception:
        return "#000000"


def font_style(name):
    plain = (name or "").split("+")[-1]
    low = plain.lower()
    bold = any(k in low for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = "italic" in low or "oblique" in low
    family = re.sub(r"(?:PS)?MT$", "", plain)
    family = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[-,_]+", " ", family))
    family = re.sub(r"\b(Bold|Italic|Oblique|Regular|Roman|Light|Medium|Semi|Demi|Black|Heavy|Book|Condensed|PS|MT)\b(?!.*\bNew\b)", " ", family)
    family = re.sub(r"\s+", " ", family).replace("Deja Vu", "DejaVu").replace("Times New", "Times New Roman").strip()
    return family or plain, bold, italic


def links_of(page):
    out = []
    for link in page.hyperlinks or []:
        uri = link.get("uri")
        if uri and re.match(r"^(https?|mailto|tel):", uri, re.I):
            out.append((link["x0"], link["top"], link["x1"], link["bottom"], uri))
    return out


def make_lines(chars, links=()):
    """Letters -> lines, splitting where a gap is wide enough to be another column."""
    chars = sorted(chars, key=lambda c: ((c["top"] + c["bottom"]) / 2, c["x0"]))
    rows = []
    for c in chars:
        middle, high = (c["top"] + c["bottom"]) / 2, max(c["bottom"] - c["top"], 1)
        for row in reversed(rows[-6:]):
            if abs(row["middle"] - middle) < 0.45 * max(high, row["high"]):
                row["chars"].append(c)
                if high > row["high"]:
                    row["high"], row["middle"] = high, middle
                break
        else:
            rows.append({"middle": middle, "high": high, "chars": [c]})
    lines = []
    for row in rows:
        letters = sorted(row["chars"], key=lambda c: c["x0"])
        if any(nepali.DEVANAGARI.search(c["text"]) for c in letters):
            # the order it was written in: a vowel sign can be drawn before its letter
            letters = in_order(letters)
        part = []
        for c in letters:
            if part:
                gap = c["x0"] - max(p["x1"] for p in part[-3:])
                if gap > 1.9 * max(c["size"], 6):
                    add_line(lines, part, links)
                    part = []
            part.append(c)
        add_line(lines, part, links)
    return lines


def in_order(letters):
    """Written order, where the line was written left to right; else as placed."""
    written = sorted(letters, key=lambda c: c["_n"])
    back = sum(1 for a, b in zip(written, written[1:]) if b["x0"] < a["x0"] - 2.5 * max(a["size"], 4))
    return letters if back else written


def add_line(lines, chars, links):
    if not any(c["text"].strip() for c in chars):
        return
    while chars and not chars[0]["text"].strip():
        chars = chars[1:]
    while chars and not chars[-1]["text"].strip():
        chars = chars[:-1]
    runs, previous = [], None
    for c in chars:
        family, bold, italic = font_style(c.get("fontname"))
        text = c["text"].replace(" ", " ").replace("­", "-")
        x, y = (c["x0"] + c["x1"]) / 2, (c["top"] + c["bottom"]) / 2
        link = next((l[4] for l in links if l[0] <= x <= l[2] and l[1] <= y <= l[3]), "")
        run = Run(text, float(c["size"]), bold or c.get("_bold", False), italic, hex_color(c.get("non_stroking_color")), family, link)
        if previous is not None and text.strip() and runs[-1].text[-1:].strip():
            gap = c["x0"] - previous["x1"]
            nepal = nepali.DEVANAGARI.search(text) or nepali.DEVANAGARI.search(previous["text"])
            if gap > (0.32 if nepal else 0.18) * max(c["size"], 4):
                runs[-1].text += " "
        if runs and (runs[-1].style == run.style or not text.strip()):
            runs[-1].text += text if text.strip() or runs[-1].text[-1:] != " " else ""
        else:
            runs.append(run)
        previous = c
    lines.append(
        Line(runs, min(c["x0"] for c in chars), max(c["x1"] for c in chars), min(c["top"] for c in chars), max(c["bottom"] for c in chars),
             tuple({c.get("fontname") or "" for c in chars}))
    )


# --- tables ------------------------------------------------------------------


def find_tables(page):
    out = []
    try:
        found = page.find_tables({"snap_tolerance": 3, "join_tolerance": 3, "intersection_tolerance": 4})
    except Exception:
        return out
    for table in found:
        x0, top, x1, bottom = table.bbox
        rows = table.extract() or []
        if len(rows) < 2 or max((len(r) for r in rows), default=0) < 2:
            continue
        cells = [[clean_cell(c) for c in r] for r in rows]
        filled = sum(1 for r in cells for c in r if c)
        if filled < 3:
            continue
        edges = sorted({round(v, 1) for c in table.cells for v in (c[0], c[2])})
        widths = [b - a for a, b in zip(edges, edges[1:])]
        if len(widths) != max(len(r) for r in cells):
            widths = []
        made = Table(cells, (float(x0), float(top), float(x1), float(bottom)), widths)
        for r, (row, texts) in enumerate(zip(table.rows, cells)):
            for n, (where, text) in enumerate(zip(row.cells, texts)):
                if where and text:
                    made.cells.append({
                        "box": tuple(float(v) for v in where), "text": text, "table": made, "row": r, "column": n, **cell_style(page, where),
                    })
        out.append(made)
    return out


def cell_style(page, where):
    inside = [
        c for c in page.chars
        if where[0] <= (c["x0"] + c["x1"]) / 2 <= where[2] and where[1] <= (c["top"] + c["bottom"]) / 2 <= where[3] and c["text"].strip()
    ]
    if not inside:
        return {"size": 10, "bold": False, "color": "#000000", "left": where[0] + 3, "top": where[1] + 2, "align": "left", "fonts": ()}
    sizes = sorted(float(c["size"]) for c in inside)
    left, right = min(c["x0"] for c in inside), max(c["x1"] for c in inside)
    before, after = left - where[0], where[2] - right
    align = "left" if before < 8 else "right" if after < 8 and before > 12 else "center" if abs(before - after) < 8 else "left"
    return {
        "size": sizes[len(sizes) // 2], "bold": font_style(inside[0].get("fontname"))[1],
        "color": hex_color(inside[0].get("non_stroking_color")), "left": left, "top": min(c["top"] for c in inside), "align": align,
        "fonts": tuple({c.get("fontname") or "" for c in inside}),
    }


def clean_cell(value):
    return re.sub(r"[ \t]+", " ", (value or "").replace(" ", " ")).strip()


# --- pictures ----------------------------------------------------------------


def find_pictures(page, index, renderer, width, height):
    out = []
    for image in page.images[:60]:
        x0, top = max(0.0, float(image["x0"])), max(0.0, float(image["top"]))
        x1, bottom = min(width, float(image["x1"])), min(height, float(image["bottom"]))
        w, h = x1 - x0, bottom - top
        if w < 12 or h < 12 or w * h < 400:
            continue
        if w * h > 0.9 * width * height:
            continue  # a background, or the scan the page is
        try:
            shown = renderer[index]
            sw, sh = shown.get_size()
            scale = min(4, 1600 / max(w, h))
            bitmap = shown.render(
                scale=max(1.0, scale),
                crop=(x0 * sw / width, (height - bottom) * sh / height, (width - x1) * sw / width, top * sh / height),
            ).to_pil()
            data, ext = small_picture(bitmap.convert("RGB"))
            out.append(Picture((x0, top, x1, bottom), data, ext))
        except Exception:
            continue
    return out


def small_picture(image):
    """(data, "png" or "jpg"): a drawing or a screenshot stays exact, a photo is not kept at ten times its size."""
    import io

    exact = io.BytesIO()
    image.save(exact, "PNG", optimize=True)
    if len(exact.getvalue()) < 120_000:
        return exact.getvalue(), "png"
    close = io.BytesIO()
    image.save(close, "JPEG", quality=85, optimize=True)
    if len(close.getvalue()) < 0.7 * len(exact.getvalue()):
        return close.getvalue(), "jpg"
    return exact.getvalue(), "png"


# --- reading order and paragraphs --------------------------------------------


def box_of(item):
    return (item.x0, item.top, item.x1, item.bottom) if isinstance(item, Line) else item.box


def order(lines, blocks, width, height):
    """Lines, tables and pictures in reading order, the lines joined into paragraphs."""
    items = list(lines) + list(blocks)
    if not items:
        return []
    low = min(box_of(i)[0] for i in items)
    # pages mostly have the same margin on both sides: how far a full line reaches
    whole = (low, max(max(box_of(i)[2] for i in items), width - low))
    out = []
    for group, column in xy_cut(items, 0, False):
        edges = None if column else whole
        pending = []
        for item in group:
            if isinstance(item, Line):
                pending.append(item)
                continue
            out += paragraphs(pending, edges)
            pending = []
            out.append(item)
        out += paragraphs(pending, edges)
    return out


def top_down(items):
    return sorted(items, key=lambda i: (box_of(i)[1], box_of(i)[0]))


def xy_cut(items, depth, column):
    """[(items in reading order, whether they are a column)]."""
    if len(items) < 2 or depth > 12:
        return [(top_down(items), column)]
    cut = vertical_gap(items)
    if cut is not None:
        left = [i for i in items if box_of(i)[2] <= cut + 0.1]
        right = [i for i in items if box_of(i)[2] > cut + 0.1]
        return xy_cut(left, depth + 1, True) + xy_cut(right, depth + 1, True)
    # Rows from the top, then neighbouring rows that share the same gap are
    # columns under whatever spans the page above them.
    groups = []
    for band in rows_of(items):
        gap = widest_gap(band)
        last = groups[-1] if groups else None
        shared = None
        if last and last["gap"]:
            if gap:
                low, high = max(last["gap"][0], gap[0]), min(last["gap"][1], gap[1])
                shared = (low, high) if high - low > 8 else None
            elif all(box_of(i)[2] <= last["gap"][0] + 1 or box_of(i)[0] >= last["gap"][1] - 1 for i in band):
                # a last line on its own, in one of the columns
                shared = last["gap"] if any(box_of(i)[2] - box_of(i)[0] > 0.2 * (box_of(i)[2]) for i in band) else None
        if shared:
            last["items"] += band
            last["gap"] = shared
        else:
            groups.append({"items": list(band), "gap": gap})
    out, plain = [], []
    for group in groups:
        if group["gap"] and len(groups) > 1 and vertical_gap(group["items"]) is not None:
            if plain:
                out.append((top_down(plain), column))
                plain = []
            out += xy_cut(group["items"], depth + 1, True)
        else:
            plain += group["items"]
    if plain:
        out.append((top_down(plain), column))
    return out


def rows_of(items):
    bands, bottom = [], None
    for item in top_down(items):
        b = box_of(item)
        if bottom is None or b[1] >= bottom - 1.5:
            bands.append([item])
            bottom = b[3]
        else:
            bands[-1].append(item)
            bottom = max(bottom, b[3])
    return bands


def widest_gap(items):
    spans = sorted((box_of(i)[0], box_of(i)[2]) for i in items)
    best, end = None, spans[0][1]
    for x0, x1 in spans[1:]:
        if x0 - end > 10 and (best is None or x0 - end > best[1] - best[0]):
            best = (end, x0)
        end = max(end, x1)
    return best


def vertical_gap(items):
    """The middle of a gap with text down both sides of it, or None."""
    gap = widest_gap(items)
    if gap is None:
        return None
    cut = (gap[0] + gap[1]) / 2
    for side in ([i for i in items if box_of(i)[2] <= cut], [i for i in items if box_of(i)[2] > cut]):
        if not side:
            return None
        tall = max(box_of(i)[3] for i in side) - min(box_of(i)[1] for i in side)
        wide = max(box_of(i)[2] for i in side) - min(box_of(i)[0] for i in side)
        # A real column is several lines tall and wide enough to be prose; labels
        # beside their values ("Name:   Ram") are one line read across.
        if len(side) < 4 or tall < 50 or wide < 90:
            return None
    return cut


def paragraphs(lines, edges=None):
    if not lines:
        return []
    lines = merge_same_row(sorted(lines, key=lambda l: (l.top, l.x0)))
    left = min(l.x0 for l in lines)
    right = max(l.x1 for l in lines) if edges is None else edges[1]
    gaps = [b.top - a.bottom for a, b in zip(lines, lines[1:]) if 0 <= b.top - a.bottom < 2 * a.size]
    usual = sorted(gaps)[len(gaps) // 2] if gaps else 2
    out, current = [], []
    for line in lines:
        if current and starts_new(current, line, left, right, usual):
            out.append(finish(current, left, right))
            current = []
        current.append(line)
    if current:
        out.append(finish(current, left, right))
    return out


def merge_same_row(lines):
    """Pieces of one printed row, put back together with a tab between them."""
    out = []
    for line in lines:
        previous = out[-1] if out else None
        if previous and abs((previous.top + previous.bottom) / 2 - (line.top + line.bottom) / 2) < 0.4 * previous.size:
            first, second = (previous, line) if previous.x0 <= line.x0 else (line, previous)
            # copies: the pieces themselves are still read apart elsewhere
            runs = [replace(r) for r in first.runs + second.runs]
            runs[len(first.runs) - 1].text = runs[len(first.runs) - 1].text.rstrip() + "\t"
            out[-1] = Line(runs, first.x0, max(previous.x1, line.x1), min(previous.top, line.top), max(previous.bottom, line.bottom))
        else:
            out.append(line)
    return out


def starts_new(current, line, left, right, usual):
    last = current[-1]
    gap = line.top - last.bottom
    if gap > max(usual * 1.6, usual + 0.35 * last.size) or gap < -0.6 * last.size:
        return True
    if gap > 0.6 * last.size and last.x1 < right - 4 * last.size:
        return True  # it stopped short of the edge, with space below it
    if abs(line.size - last.size) > 0.12 * last.size:
        return True
    if BULLET.match(line.text) or (NUMBERED.match(line.text) and line.x0 <= current[0].x0 + 4):
        return True
    if "\t" in line.text or "\t" in last.text:
        return True
    if is_bold(line) != is_bold(last):
        return True
    if BULLET.match(current[0].text) or NUMBERED.match(current[0].text):
        return line.x0 < current[0].x0 + 2 and last.x1 < right - 4 * last.size
    # a first-line indent, or a line that stopped well short
    if line.x0 - left > 0.9 * line.size and abs(last.x0 - left) < 2:
        return True
    return last.x1 < right - max(8 * last.size, 0.22 * (right - left)) and abs(line.x0 - last.x0) < 3


def is_bold(line):
    runs = [r for r in line.runs if r.text.strip()]
    return bool(runs) and all(r.bold for r in runs)


def finish(lines, left, right):
    para = Para(lines)
    text = lines[0].text
    if match := BULLET.match(text):
        para.kind, para.marker = "bullet", match.group(1)
        strip_marker(para, match.end())
    elif (match := NUMBERED.match(text)) and len(text) < 2000:
        para.kind, para.marker = "number", match.group(1).strip()
        strip_marker(para, match.end())
    wide = right - left
    if wide > 0 and para.kind == "text":
        middle = (left + right) / 2
        centred = all(abs((l.x0 + l.x1) / 2 - middle) < 0.03 * wide + 2 and l.x0 - left > 0.04 * wide for l in lines)
        righted = all(abs(l.x1 - right) < 3 and l.x0 - left > 0.3 * wide for l in lines)
        if centred:
            para.align = "center"
        elif righted:
            para.align = "right"
        elif len(lines) > 2 and all(abs(l.x1 - right) < 2.5 for l in lines[:-1]):
            para.align = "justify"
    return para


def strip_marker(para, count):
    runs = para.lines[0].runs
    while count and runs:
        take = min(count, len(runs[0].text))
        runs[0].text = runs[0].text[take:]
        count -= take
        if not runs[0].text and len(runs) > 1:
            runs.pop(0)


def mark_headings(pages):
    sizes = Counter()
    for page in pages:
        for para in page.paras:
            sizes[round(para.size * 2) / 2] += len(para.text)
    if not sizes:
        return
    body = sizes.most_common(1)[0][0]
    bigger = sorted({round(p.size * 2) / 2 for page in pages for p in page.paras if p.size > body * 1.12 and len(p.text) < 200}, reverse=True)
    for page in pages:
        for para in page.paras:
            text = para.text
            if para.kind not in ("text", "number") or not text or len(text) > 200 or "\t" in text:
                continue
            size = round(para.size * 2) / 2
            if size in bigger and len(para.lines) <= 3:
                para.kind, para.level = "heading", min(1 + bigger.index(size), 4)
                if para.marker:
                    text_run = para.lines[0].runs[0]
                    text_run.text = f"{para.marker} {text_run.text}"
                    para.marker = ""
            elif para.kind == "text" and para.bold and len(para.lines) == 1 and len(text) < 90 and not text.endswith((".", ",", ";")):
                para.kind, para.level = "heading", min(len(bigger) + 1, 4)


# A line with a number is a header or footer only when it is a page's label: a
# report card that begins "Roll No 12" on one sheet and "Roll No 13" on the next
# is saying something different on each.
PAGE_LABEL = re.compile(r"\b(?:page|pg|p)\b|पृष्ठ|पेज", re.I)
NUMBER_IN = re.compile(r"[\d०-९]+")


def running_lines(pages):
    """Headers and footers: the same line, or the page's number, at the top or the foot of most pages."""
    if len(pages) < 3:
        return set()
    seen = {}
    for n, page in enumerate(pages):
        for line in page.lines:
            if line.zone:
                seen.setdefault(key_of(line), {}).setdefault(n, line)
    need = max(3, 0.6 * len(pages))
    return {k for k, found in seen.items() if len(found) >= need and ("#" not in k[0] or counts_pages(found))}


def counts_pages(found):
    """One of a line's numbers goes up with the pages, and any other ("of 12") never changes."""
    rows = [(n, [int(x) for x in NUMBER_IN.findall(line.text)]) for n, line in found.items()]
    if len({len(numbers) for _, numbers in rows}) != 1:
        return False
    moving = [len({numbers[k] - n for n, numbers in rows}) == 1 for k in range(len(rows[0][1]))]
    still = [len({numbers[k] for _, numbers in rows}) == 1 for k in range(len(rows[0][1]))]
    return sum(moving) == 1 and all(m or s for m, s in zip(moving, still))


def key_of(line):
    text = line.text.strip()
    letters = re.sub(r"[\W\d_०-९]+", "", text)
    if len(text) < 80 and (not letters or PAGE_LABEL.search(text)):
        text = NUMBER_IN.sub("#", text)
    return text, line.zone


def without_lines(pages, keys):
    """The same pages read without those lines. A row's pieces are taken out before they are joined."""
    if not keys:
        return pages
    out = []
    for page in pages:
        kept = [line for line in page.lines if key_of(line) not in keys]
        blocks = [b for b in page.blocks if not isinstance(b, Para)]
        out.append(replace(page, lines=kept, blocks=order([fresh(line) for line in kept], blocks, page.width, page.height)))
    mark_headings(out)
    return out


def fresh(line):
    """A copy with everything it had when it was read."""
    return replace(line, runs=[replace(r) for r in (line.kept or line.runs)])
