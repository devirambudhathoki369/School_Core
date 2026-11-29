"""Forms: finding places to write, making fields, filling fields."""

import pikepdf

from .common import open_pdf, out_path, save_pdf, shown_matrix, shown_rect_to_pdf, shown_size
from .errors import ToolError
from .overlay import FONTS, box, esc, html_to_pages, text_width

KINDS = ("text", "checkbox", "radio", "choice", "list")


# --- reading what a form has -------------------------------------------------


def widgets(pdf):
    """(field, widget, page index) for each widget, with inherited keys found by `inherited`."""
    for i, page in enumerate(pdf.pages):
        for annot in page.obj.get("/Annots", []):
            try:
                if annot.get("/Subtype") == pikepdf.Name.Widget:
                    yield annot, i
            except Exception:
                continue


def inherited(widget, key):
    node, depth = widget, 0
    while node is not None and depth < 16:
        if key in node:
            return node[key]
        node, depth = node.get("/Parent"), depth + 1
    return None


def full_name(widget):
    names, node, depth = [], widget, 0
    while node is not None and depth < 16:
        if "/T" in node:
            names.append(str(node["/T"]))
        node, depth = node.get("/Parent"), depth + 1
    return ".".join(reversed(names))


def kind_of(widget):
    kind, flags = str(inherited(widget, "/FT") or ""), int(inherited(widget, "/Ff") or 0)
    if kind == "/Tx":
        return "text", flags
    if kind == "/Btn":
        return ("button" if flags & (1 << 16) else "radio" if flags & (1 << 15) else "checkbox"), flags
    if kind == "/Ch":
        return ("choice" if flags & (1 << 17) else "list"), flags
    if kind == "/Sig":
        return "signature", flags
    return "", flags


def on_state(widget):
    states = [k for k in ((widget.get("/AP") or {}).get("/N") or {}).keys() if k != "/Off"]
    return states[0].lstrip("/") if states else "Yes"


def options_of(widget):
    out = []
    for item in inherited(widget, "/Opt") or []:
        if isinstance(item, pikepdf.Array):
            out.append({"value": str(item[0]), "label": str(item[1] if len(item) > 1 else item[0])})
        else:
            out.append({"value": str(item), "label": str(item)})
    return out


def shown_fraction(page, rect):
    """A rectangle in PDF space -> fractions of the shown page."""
    a, b, c, d, e, f = shown_matrix(page)
    det = a * d - b * c
    sw, sh = shown_size(page)
    pts = []
    x0, y0, x1, y1 = (float(v) for v in rect)
    for px, py in ((x0, y0), (x1, y1)):
        qx, qy = px - e, py - f
        pts.append(((d * qx - c * qy) / det, (-b * qx + a * qy) / det))
    left, right = sorted((pts[0][0], pts[1][0]))
    low, high = sorted((pts[0][1], pts[1][1]))
    return {"x": left / sw, "y": 1 - high / sh, "w": (right - left) / sw, "h": (high - low) / sh}


def read(ctx, sources, options):
    """The fields a file has, or places that look like they want one."""
    source = sources[0]
    with open_pdf(source) as pdf:
        fields = []
        for widget, i in widgets(pdf):
            kind, flags = kind_of(widget)
            name = full_name(widget)
            if not kind or not name or kind == "button":
                continue
            value = inherited(widget, "/V")
            field = {
                "name": name, "type": kind, "page": i, **shown_fraction(pdf.pages[i], widget.Rect),
                "label": str(inherited(widget, "/TU") or name), "readonly": bool(flags & 1), "required": bool(flags & 2),
                "multiline": kind == "text" and bool(flags & (1 << 12)),
            }
            if kind in ("checkbox", "radio"):
                field["state"] = on_state(widget)
                field["value"] = str(value or "").lstrip("/")
            elif isinstance(value, pikepdf.Array):
                field["value"] = [str(v) for v in value]
            else:
                field["value"] = str(value) if value is not None else ""
            if kind in ("choice", "list"):
                field["options"] = options_of(widget)
                field["multiple"] = bool(flags & (1 << 21))
            fields.append(field)
        ctx.data["pages"] = [{"w": shown_size(p)[0], "h": shown_size(p)[1]} for p in pdf.pages]
        ctx.data["fields"] = fields
        ctx.data["xfa"] = "/XFA" in (pdf.Root.get("/AcroForm") or {})
    ctx.data["suggested"] = [] if fields else suggest(ctx, source)


def suggest(ctx, source):
    """Blank lines to write on, and small squares to tick, with the words beside them."""
    import pdfplumber

    out, used = [], set()
    with pdfplumber.open(str(source.path)) as document:
        for i, page in enumerate(document.pages[:60]):
            w, h = float(page.width), float(page.height)
            words = page.extract_words(keep_blank_chars=False)
            tables = [t.bbox for t in page.find_tables()]

            def add(kind, x0, top, x1, bottom, label):
                for f in out:
                    if f["page"] == i and abs(f["x"] * w - x0) < 4 and abs(f["y"] * h - top) < 6:
                        return
                name = label or f"field {len(out) + 1}"
                base, n = name, 2
                while name in used:
                    name, n = f"{base} {n}", n + 1
                used.add(name)
                out.append({"type": kind, "page": i, "x": x0 / w, "y": top / h, "w": (x1 - x0) / w, "h": (bottom - top) / h, "name": name})

            # "Name: ________" or "Name: ........"
            for word in words:
                text = word["text"]
                run = max(text.count("_"), text.count("."), text.count("…") * 3)
                if run >= 5 and run > len(text) * 0.6:
                    start = word["x0"]
                    lead = len(text) - len(text.lstrip("".join(c for c in text if c not in "_.…")))
                    if lead:
                        start += (word["x1"] - word["x0"]) * lead / len(text)
                    add("text", start, word["top"] - 3, word["x1"], word["bottom"] + 1, label_before(words, word, start))
            # a drawn line with space above it
            for line in list(page.lines) + [r for r in page.rects if r["height"] < 2]:
                if abs(line["top"] - line["bottom"]) > 2 or line["x1"] - line["x0"] < 40 or line["x1"] - line["x0"] > w * 0.8:
                    continue
                if any(t[0] - 2 <= line["x0"] and line["x1"] <= t[2] + 2 and t[1] - 2 <= line["top"] <= t[3] + 2 for t in tables):
                    continue
                above = [x for x in words if x["x0"] < line["x1"] and x["x1"] > line["x0"] and -7 < line["top"] - x["bottom"] < 6]
                if above:
                    continue  # it underlines something already written
                here = {"top": line["top"] - 12, "bottom": line["top"]}
                add("text", line["x0"], line["top"] - 16, line["x1"], line["top"], label_before(words, here, line["x0"]))
            for square in page.rects:
                sw, sh = square["width"], square["height"]
                if 6 <= sw <= 22 and 6 <= sh <= 22 and abs(sw - sh) < 3:
                    if any(x["x0"] < square["x1"] and x["x1"] > square["x0"] and x["top"] < square["bottom"] and x["bottom"] > square["top"] for x in words):
                        continue
                    add("checkbox", square["x0"], square["top"], square["x1"], square["bottom"], label_after(words, square))
            # an empty cell beside one that names it
            for table in page.find_tables():
                for row in table.rows:
                    cells = [c for c in row.cells if c]
                    texts = [cell_text(words, c) for c in cells]
                    for k in range(1, len(cells)):
                        c = cells[k]
                        if not texts[k] and texts[k - 1] and c[2] - c[0] > 40 and c[3] - c[1] > 10:
                            add("text", c[0] + 2, c[1] + 2, c[2] - 2, c[3] - 2, clean(texts[k - 1]))
            page.close()
    return out[:400]


def cell_text(words, c):
    inside = [x["text"] for x in words if c[0] <= (x["x0"] + x["x1"]) / 2 <= c[2] and c[1] <= (x["top"] + x["bottom"]) / 2 <= c[3]]
    return " ".join(inside)


def clean(text):
    return "".join(c for c in text if c not in "_….:").strip()[:60]


def label_before(words, spot, start):
    middle = (spot["top"] + spot["bottom"]) / 2
    row = [x for x in words if abs((x["top"] + x["bottom"]) / 2 - middle) < 8 and x["x0"] < start - 1]
    row.sort(key=lambda x: -x["x1"])
    taken, edge = [], start
    for x in row:
        if edge - x["x1"] > 24 or (taken and max(x["text"].count("_"), x["text"].count(".")) >= 5):
            break
        taken.append(x["text"])
        edge = x["x0"]
        if len(taken) >= 6:
            break
    return clean(" ".join(reversed(taken)))


def label_after(words, spot):
    middle, edge, taken = (spot["top"] + spot["bottom"]) / 2, spot["x1"], []
    for x in sorted((x for x in words if x["x0"] > spot["x1"] - 1 and abs((x["top"] + x["bottom"]) / 2 - middle) < 8), key=lambda x: x["x0"]):
        if x["x0"] - edge > 14 or len(taken) >= 6:
            break
        taken.append(x["text"])
        edge = x["x1"]
    return clean(" ".join(taken))


# --- making fields -----------------------------------------------------------


def create(ctx, sources, options):
    source = sources[0]
    wanted = options.get("fields")
    if not isinstance(wanted, list) or not wanted:
        raise ToolError("Place at least one field on a page.")
    if len(wanted) > 800:
        raise ToolError("That is more than 800 fields.")
    with open_pdf(source) as pdf:
        form = acroform(pdf)
        taken = {full_name(w) for w, _ in widgets(pdf)}
        groups = {}
        for item in wanted:
            try:
                kind, index = item["type"], int(item["page"])
                place = [float(item[k]) for k in ("x", "y", "w", "h")]
            except (KeyError, TypeError, ValueError):
                raise ToolError("A field could not be read.")
            if kind not in KINDS or not 0 <= index < len(pdf.pages):
                raise ToolError("A field could not be read.")
            page = pdf.pages[index]
            rect = [round(v, 2) for v in shown_rect_to_pdf(page, *place)]
            if rect[2] - rect[0] < 3 or rect[3] - rect[1] < 3:
                continue
            name = str(item.get("name") or kind).replace(".", " ").strip()[:80] or kind
            if kind != "radio":
                base, n = name, 2
                while name in taken:
                    name, n = f"{base} {n}", n + 1
                taken.add(name)
            make_field(pdf, form, page, kind, name, rect, item, groups)
        save_pdf(pdf, out_path(ctx, f"{source.stem} form", "pdf"))


def acroform(pdf):
    if "/AcroForm" not in pdf.Root:
        pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array()))
    form = pdf.Root.AcroForm
    if "/Fields" not in form:
        form.Fields = pikepdf.Array()
    if "/DR" not in form:
        form.DR = pikepdf.Dictionary()
    if "/Font" not in form.DR:
        form.DR.Font = pikepdf.Dictionary()
    for key, font in (("/Helv", "/Helvetica"), ("/ZaDb", "/ZapfDingbats")):
        if key not in form.DR.Font:
            made = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name(font))
            if key == "/Helv":
                made.Encoding = pikepdf.Name.WinAnsiEncoding
            form.DR.Font[key] = pdf.make_indirect(made)
    form.DA = pikepdf.String("/Helv 0 Tf 0 g")
    if "/XFA" in form:
        del form["/XFA"]
    return form


def make_field(pdf, form, page, kind, name, rect, item, groups):
    flags = (1 if item.get("readonly") else 0) | (2 if item.get("required") else 0)
    size = max(0, min(72, float(item.get("size") or 0)))
    widget = pikepdf.Dictionary(
        Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, Rect=rect, F=4, P=page.obj,
        MK=pikepdf.Dictionary(BC=[0.55, 0.6, 0.7]), BS=pikepdf.Dictionary(W=0.75, S=pikepdf.Name.S),
        DA=pikepdf.String(f"/Helv {size:g} Tf 0 g"),
    )
    label = str(item.get("label") or name)[:200]
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    if kind == "radio":
        choice = "".join(c if c.isalnum() and c.isascii() else "-" for c in str(item.get("option") or "")).strip("-")[:40]
        parent = groups.get(name)
        if parent is None:
            parent = pdf.make_indirect(
                pikepdf.Dictionary(FT=pikepdf.Name.Btn, T=pikepdf.String(name), TU=pikepdf.String(label), Ff=flags | (1 << 15) | (1 << 14), V=pikepdf.Name.Off, Kids=pikepdf.Array())
            )
            groups[name] = parent
            form.Fields.append(parent)
        state = choice or f"option-{len(parent.Kids) + 1}"
        have = {on_state(k) for k in parent.Kids}
        base, n = state, 2
        while state in have:
            state, n = f"{base}-{n}", n + 1
        widget.Parent = parent
        widget.AS = pikepdf.Name.Off
        widget.AP = pikepdf.Dictionary(N=pikepdf.Dictionary({f"/{state}": mark(pdf, w, h, "dot"), "/Off": mark(pdf, w, h, "ring")}))
        made = pdf.make_indirect(widget)
        parent.Kids.append(made)
    else:
        widget.T, widget.TU = pikepdf.String(name), pikepdf.String(label)
        if kind == "text":
            widget.FT = pikepdf.Name.Tx
            widget.Ff = flags | ((1 << 12) if item.get("multiline") else 0)
            widget.V = pikepdf.String(str(item.get("value") or "")[:2000])
            if item.get("max"):
                widget.MaxLen = max(1, min(2000, int(item["max"])))
            widget.AP = pikepdf.Dictionary(N=text_look(pdf, w, h, str(item.get("value") or ""), size, bool(item.get("multiline")), border=True))
        elif kind == "checkbox":
            widget.FT, widget.Ff = pikepdf.Name.Btn, flags
            on = bool(item.get("value"))
            widget.V = widget.AS = pikepdf.Name.Yes if on else pikepdf.Name.Off
            widget.AP = pikepdf.Dictionary(N=pikepdf.Dictionary({"/Yes": mark(pdf, w, h, "check"), "/Off": mark(pdf, w, h, "box")}))
        else:
            choices = [str(o).strip()[:120] for o in (item.get("options") or []) if str(o).strip()]
            if not choices:
                raise ToolError(f"“{name}” needs its choices.")
            widget.FT = pikepdf.Name.Ch
            widget.Ff = flags | ((1 << 17) if kind == "choice" else ((1 << 21) if item.get("multiple") else 0))
            widget.Opt = pikepdf.Array([pikepdf.String(c) for c in choices[:200]])
            value = str(item.get("value") or "")
            widget.V = pikepdf.String(value if value in choices else "")
            shown = value if kind == "choice" else "\n".join(choices)
            widget.AP = pikepdf.Dictionary(N=text_look(pdf, w, h, shown if kind == "list" or value in choices else "", size, kind == "list", border=True))
        made = pdf.make_indirect(widget)
        form.Fields.append(made)
    if "/Annots" not in page.obj:
        page.obj.Annots = pikepdf.Array()
    page.obj.Annots.append(made)


def mark(pdf, w, h, kind):
    line = b"0.55 0.6 0.7 RG 0.75 w "
    def ring(r):
        k, cx, cy = 0.5523 * r, w / 2, h / 2
        return (
            f"{cx + r:.2f} {cy:.2f} m {cx + r:.2f} {cy + k:.2f} {cx + k:.2f} {cy + r:.2f} {cx:.2f} {cy + r:.2f} c "
            f"{cx - k:.2f} {cy + r:.2f} {cx - r:.2f} {cy + k:.2f} {cx - r:.2f} {cy:.2f} c "
            f"{cx - r:.2f} {cy - k:.2f} {cx - k:.2f} {cy - r:.2f} {cx:.2f} {cy - r:.2f} c "
            f"{cx + k:.2f} {cy - r:.2f} {cx + r:.2f} {cy - k:.2f} {cx + r:.2f} {cy:.2f} c"
        ).encode()

    small = min(w, h) / 2
    if kind in ("dot", "ring"):
        data = b"q " + line + ring(max(1, small - 0.6)) + b" S Q"
        if kind == "dot":
            data += b" q 0 g " + ring(max(0.8, small * 0.5)) + b" f Q"
    else:
        data = b"q " + line + f"0.4 0.4 {w - 0.8:.2f} {h - 0.8:.2f} re S Q".encode()
        if kind == "check":
            data += f" q 0 G {max(1, small * 0.22):.2f} w 1 J 1 j {w * .22:.2f} {h * .52:.2f} m {w * .42:.2f} {h * .28:.2f} l {w * .8:.2f} {h * .78:.2f} l S Q".encode()
    made = pikepdf.Stream(pdf, data)
    made.Type, made.Subtype, made.BBox = pikepdf.Name.XObject, pikepdf.Name.Form, [0, 0, w, h]
    made.Resources = pikepdf.Dictionary()
    return pdf.make_indirect(made)


def text_look(pdf, w, h, text, size, multiline, border=False):
    """How a text field looks. Drawn as a page is, so that Nepali reads correctly."""
    points = size or (min(12, max(6, h * 0.62)) if not multiline else 10)
    edge = "border:0.75pt solid #8c99b3;" if border else ""
    inner = esc(text)
    if multiline:
        style = f"padding:2pt 3pt;white-space:pre-wrap;overflow-wrap:break-word;font-size:{points:.1f}pt;line-height:1.25;"
    else:
        if text and not size:
            # a long answer is made smaller until it fits the box
            while points > 4 and text_width(text, points) > w - 6:
                points -= 0.5
        style = f"padding:0 3pt;white-space:nowrap;font-size:{points:.1f}pt;line-height:{max(1, h - 1.5):.2f}pt;"
    with html_to_pages([(w, h, box(0, 0, w, h, inner, f"font-family:{FONTS['sans']};color:#000;overflow:hidden;{edge}{style}"))]) as made:
        form = made.pages[0].as_form_xobject()
        return pdf.copy_foreign(form)


# --- filling -----------------------------------------------------------------


def fill(ctx, sources, options):
    source = sources[0]
    values = options.get("values")
    if not isinstance(values, dict):
        raise ToolError("The answers could not be read.")
    with open_pdf(source) as pdf:
        if "/AcroForm" not in pdf.Root:
            raise ToolError("This file has no form fields. Use the Create tab to add some.")
        form = acroform(pdf)
        filled = set()
        for widget, i in widgets(pdf):
            name = full_name(widget)
            if name not in values:
                continue
            kind, flags = kind_of(widget)
            if flags & 1:
                continue
            fill_one(pdf, widget, kind, flags, values[name])
            filled.add(name)
        form.NeedAppearances = False
        if options.get("flatten"):
            pdf.flatten_annotations("all")
            for page in pdf.pages:
                if "/Annots" in page.obj:
                    kept = [a for a in page.obj.Annots if a.get("/Subtype") != pikepdf.Name.Widget]
                    page.obj.Annots = pikepdf.Array(kept)
            if "/AcroForm" in pdf.Root:
                del pdf.Root["/AcroForm"]
        ctx.data["filled"] = len(filled)
        save_pdf(pdf, out_path(ctx, f"{source.stem} filled", "pdf"))


def holder_of(widget):
    """The dictionary a field's value belongs on: the one that has its name."""
    node, depth = widget, 0
    while "/T" not in node and "/Parent" in node and depth < 16:
        node, depth = node.Parent, depth + 1
    return node


def fill_one(pdf, widget, kind, flags, value):
    holder = holder_of(widget)
    x0, y0, x1, y1 = (float(v) for v in widget.Rect)
    w, h = abs(x1 - x0), abs(y1 - y0)
    if kind in ("checkbox", "radio"):
        state = on_state(widget)
        on = (str(value) == state) if kind == "radio" or isinstance(value, str) else bool(value)
        if kind == "checkbox" and str(value).lower() in ("true", "on", "yes", "1"):
            on = True
        widget.AS = pikepdf.Name(f"/{state}") if on else pikepdf.Name.Off
        if on:
            holder.V = pikepdf.Name(f"/{state}")
        elif kind == "checkbox" or not value:
            holder.V = pikepdf.Name.Off
        if not (widget.get("/AP") or {}).get("/N"):
            widget.AP = pikepdf.Dictionary(N=pikepdf.Dictionary({f"/{state}": mark(pdf, w, h, "check" if kind == "checkbox" else "dot"), "/Off": mark(pdf, w, h, "box")}))
        return
    if kind in ("choice", "list") and isinstance(value, list):
        chosen = [str(v)[:200] for v in value]
        holder.V = pikepdf.Array([pikepdf.String(v) for v in chosen])
        text = "\n".join(chosen)
    else:
        text = str(value if value is not None else "")[:5000]
        most = inherited(widget, "/MaxLen")
        if most is not None:
            text = text[: int(most)]
        holder.V = pikepdf.String(text)
        if kind in ("choice", "list"):
            text = next((o["label"] for o in options_of(widget) if o["value"] == text), text)
    if kind in ("text", "choice", "list"):
        multiline = kind == "list" or bool(flags & (1 << 12))
        size = font_size(inherited(widget, "/DA"))
        turn = int((widget.get("/MK") or {}).get("/R", 0)) % 360
        border = "/BC" in (widget.get("/MK") or {})
        look = text_look(pdf, h if turn in (90, 270) else w, w if turn in (90, 270) else h, text, size, multiline, border)
        if turn:
            look.Matrix = {90: [0, 1, -1, 0, w, 0], 180: [-1, 0, 0, -1, w, h], 270: [0, -1, 1, 0, 0, h]}[turn]
        widget.AP = pikepdf.Dictionary(N=pdf.make_indirect(look) if not look.is_indirect else look)


def font_size(da):
    parts = str(da or "").split()
    try:
        return max(0.0, min(72.0, float(parts[parts.index("Tf") - 1])))
    except (ValueError, IndexError):
        return 0.0


