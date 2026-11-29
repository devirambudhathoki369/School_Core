"""Two versions of a file, and what is different between them."""

import difflib
import re

import pikepdf
import pypdfium2
from PIL import Image, ImageChops

from .common import open_pdf, out_path, save_pdf, shown_size
from .overlay import box, esc, html_to_pages
from .security import page_chars

RED, GREEN = "#dc2626", "#15803d"


def words_of(document, index):
    chars, text = page_chars(document, index)
    out = []
    for match in re.finditer(r"\S+", text):
        cells = [c for c in chars[match.start():match.end()] if c]
        if not cells:
            continue
        x0, y0 = min(c[0] for c in cells), min(c[1] for c in cells)
        x1, y1 = max(c[0] + c[2] for c in cells), max(c[1] + c[3] for c in cells)
        out.append((match.group(), index, (x0, y0, x1 - x0, y1 - y0)))
    return out


def compare(ctx, sources, options):
    old, new = sources[0], sources[1]
    with open_pdf(old, limit=200) as a, open_pdf(new, limit=200) as b:
        sizes = [[shown_size(p) for p in a.pages], [shown_size(p) for p in b.pages]]
    one, two = pypdfium2.PdfDocument(str(old.path)), pypdfium2.PdfDocument(str(new.path))
    try:
        by_picture = options["mode"] == "look"
        marks = [{}, {}]
        changes = []
        if not by_picture:
            left = [w for i in range(len(one)) for w in words_of(one, i)]
            right = [w for i in range(len(two)) for w in words_of(two, i)]
            if not left or not right:
                by_picture = True
                ctx.note("One of these files has no text, so the pages were compared by how they look.")
            else:
                ctx.progress(1, 3, "Comparing the words")
                changes = compare_words(left, right, marks)
        if by_picture:
            changes = compare_look(ctx, one, two, marks)
        ctx.data.update(
            {
                "by": "look" if by_picture else "text",
                "changes": changes[:2000],
                "marks": [{str(k): v for k, v in side.items()} for side in marks],
                "pages": [[{"w": w, "h": h} for w, h in side] for side in sizes],
            }
        )
        ctx.progress(2, 3, "Writing the report")
        report(ctx, old, new, sizes, marks, changes)
        if not changes:
            ctx.note("No differences were found.")
        else:
            ctx.note(f"{len(changes)} difference{'s' if len(changes) != 1 else ''} found.")
    finally:
        one.close()
        two.close()


def compare_words(left, right, marks):
    matcher = difflib.SequenceMatcher(None, [w[0] for w in left], [w[0] for w in right], autojunk=False)
    if len(left) * len(right) > 60_000_000:
        matcher = difflib.SequenceMatcher(None, [w[0] for w in left], [w[0] for w in right], autojunk=True)
    changes = []
    for kind, i1, i2, j1, j2 in matcher.get_opcodes():
        if kind == "equal":
            continue
        gone, came = left[i1:i2], right[j1:j2]
        for side, words in ((0, gone), (1, came)):
            for _, page, rect in words:
                marks[side].setdefault(page, []).append([round(v, 5) for v in rect])
        changes.append(
            {
                "kind": {"replace": "changed", "delete": "removed", "insert": "added"}[kind],
                "old": " ".join(w[0] for w in gone)[:400],
                "new": " ".join(w[0] for w in came)[:400],
                "old_page": (gone[0] if gone else left[min(i1, len(left) - 1)])[1],
                "new_page": (came[0] if came else right[min(j1, len(right) - 1)])[1],
            }
        )
    return changes


def compare_look(ctx, one, two, marks):
    changes = []
    both = max(len(one), len(two))
    for i in range(both):
        ctx.progress(i, both, f"Comparing page {i + 1} of {both}")
        if i >= len(one) or i >= len(two):
            side = 0 if i < len(one) else 1
            marks[side][i] = [[0, 0, 1, 1]]
            changes.append({"kind": "removed" if side == 0 else "added", "old": "", "new": "", "old_page": min(i, len(one) - 1), "new_page": min(i, len(two) - 1), "whole": True})
            continue
        a = one[i].render(scale=1.2).to_pil().convert("L")
        b = two[i].render(scale=1.2).to_pil().convert("L").resize(a.size)
        found = ImageChops.difference(a, b).point(lambda v: 255 if v > 40 else 0)
        for rect in regions(found):
            marks[0].setdefault(i, []).append(rect)
            marks[1].setdefault(i, []).append(rect)
            changes.append({"kind": "changed", "old": "", "new": "", "old_page": i, "new_page": i})
    return changes


def regions(image, cell=14):
    """Boxes (as fractions) around the parts of a difference picture that are not black."""
    w, h = image.size
    small = image.resize((max(1, w // cell), max(1, h // cell)), Image.Resampling.BOX).point(lambda v: 255 if v > 2 else 0)
    cols, rows = small.size
    pixels = small.load()
    seen, out = set(), []
    for y in range(rows):
        for x in range(cols):
            if not pixels[x, y] or (x, y) in seen:
                continue
            stack, part = [(x, y)], []
            seen.add((x, y))
            while stack:
                cx, cy = stack.pop()
                part.append((cx, cy))
                for nx in range(cx - 2, cx + 3):
                    for ny in range(cy - 1, cy + 2):
                        if 0 <= nx < cols and 0 <= ny < rows and (nx, ny) not in seen and pixels[nx, ny]:
                            seen.add((nx, ny))
                            stack.append((nx, ny))
            x0, y0 = min(p[0] for p in part), min(p[1] for p in part)
            x1, y1 = max(p[0] for p in part) + 1, max(p[1] for p in part) + 1
            out.append([round(v, 4) for v in (x0 / cols, y0 / rows, (x1 - x0) / cols, (y1 - y0) / rows)])
    return out[:300]


def report(ctx, old, new, sizes, marks, changes):
    """Both versions side by side, what differs marked on each."""
    with pikepdf.new() as out, pikepdf.open(old.path) as a, pikepdf.open(new.path) as b:
        both = max(len(a.pages), len(b.pages))
        head, gap = 30, 16
        sections, places = [], []
        for i in range(both):
            lw, lh = sizes[0][i] if i < len(sizes[0]) else sizes[1][i]
            rw, rh = sizes[1][i] if i < len(sizes[1]) else sizes[0][i]
            w, h = lw + gap + rw, max(lh, rh) + head
            body = (
                box(8, 8, lw - 16, 16, f"Before: {esc(old.name)}, page {i + 1}", "font-size:10pt;font-weight:700;color:#374151;white-space:nowrap;overflow:hidden")
                + box(lw + gap + 8, 8, rw - 16, 16, f"After: {esc(new.name)}, page {i + 1}", "font-size:10pt;font-weight:700;color:#374151;white-space:nowrap;overflow:hidden")
                + box(lw + gap / 2 - 0.5, 0, 1, h, "", "background:#d1d5db")
            )
            for side, (left, pw, ph, tint) in enumerate(((0, lw, lh, RED), (lw + gap, rw, rh, GREEN))):
                for x, y, mw, mh in marks[side].get(i, []):
                    body += box(left + x * pw - 1, head + y * ph - 1, mw * pw + 2, mh * ph + 2, "", f"background:{tint};opacity:.25")
            sections.append((w, h, body))
            places.append(((0, lw, lh), (lw + gap, rw, rh), h))
        with html_to_pages(sections) as drawn:
            for i in range(both):
                w, h, _ = sections[i]
                out.add_blank_page(page_size=(w, h))
                page = out.pages[-1]
                for source, (left, pw, ph) in ((a, places[i][0]), (b, places[i][1])):
                    if i >= len(source.pages):
                        continue
                    place_shown(out, page, source.pages[i], left, h - head - ph)
                form = out.copy_foreign(drawn.pages[i].as_form_xobject())
                name = page.add_resource(form, pikepdf.Name.XObject)
                page.contents_add(f"q {name} Do Q".encode())
        save_pdf(out, out_path(ctx, f"{old.stem} compared", "pdf"))


def place_shown(out, target, source_page, left, bottom):
    """Draw a page on another as the reader sees it, its rotation included."""
    from .common import page_box, page_rotation

    form = out.copy_foreign(source_page.as_form_xobject(handle_transformations=False))
    form.BBox = pikepdf.Array([round(v, 3) for v in page_box(source_page)])
    x0, y0, x1, y1 = page_box(source_page)
    w, h = x1 - x0, y1 - y0
    turn = page_rotation(source_page)
    matrix = {
        0: (1, 0, 0, 1, left - x0, bottom - y0),
        90: (0, -1, 1, 0, left - y0, bottom + w + x0),
        180: (-1, 0, 0, -1, left + w + x0, bottom + h + y0),
        270: (0, 1, -1, 0, left + h + y0, bottom - x0),
    }[turn]
    name = target.add_resource(form, pikepdf.Name.XObject)
    target.contents_add(("q " + " ".join(f"{v:.3f}" for v in matrix) + f" cm {name} Do Q\n").encode())
