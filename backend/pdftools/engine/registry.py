"""
Every tool: what it takes, its options, what it makes.

The screen draws itself from this (GET /pdf-tools/tools), the API checks a
request against it, and the runner calls what it names, so a tool is described
once. `engine` is "module.function" here; `needs` are the programs it cannot
run without (services/engines.py says which the server has).
"""

import re

from .errors import ToolError

COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
PDF = ("pdf",)
IMAGES = ("jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "gif")
WORD = ("doc", "docx", "odt", "rtf", "txt")
SLIDES = ("ppt", "pptx", "ppsx", "odp")
SHEETS = ("xls", "xlsx", "xlsm", "ods", "csv")


# --- options -----------------------------------------------------------------


def choice(name, label, options, default=None, **more):
    return {"name": name, "type": "choice", "label": label, "options": [{"value": v, "label": t} for v, t in options],
            "default": default if default is not None else options[0][0], **more}


def number(name, label, default, low, high, step=1, unit="", **more):
    return {"name": name, "type": "number", "label": label, "default": default, "min": low, "max": high, "step": step, "unit": unit, **more}


def flag(name, label, default=False, **more):
    return {"name": name, "type": "flag", "label": label, "default": default, **more}


def text(name, label, default="", most=200, **more):
    return {"name": name, "type": "text", "label": label, "default": default, "most": most, **more}


def long_text(name, label, most=4000, **more):
    return {"name": name, "type": "long", "label": label, "default": "", "most": most, **more}


def password(name, label, **more):
    return {"name": name, "type": "password", "label": label, "default": "", "most": 127, **more}


def colour(name, label, default="#000000", **more):
    return {"name": name, "type": "color", "label": label, "default": default, **more}


def several(name, label, options, **more):
    return {"name": name, "type": "several", "label": label, "options": [{"value": v, "label": t} for v, t in options], "default": [], **more}


def data(name, **more):
    """Something a tool's own editor fills in; the engine checks it."""
    return {"name": name, "type": "data", "default": None, **more}


PAGES = text("pages", "Pages", hint="Leave empty for every page. Or write pages like 1-3, 5, 8-.", most=400, kind="pages")
FONT = choice("font", "Font", (("sans", "Sans"), ("serif", "Serif"), ("mono", "Typewriter")))
OCR_LANGUAGE = choice("language", "Language on the page", (("eng+nep", "English and Nepali"), ("eng", "English"), ("nep", "Nepali")))
READ_IN = OCR_LANGUAGE | {"name": "ocr_language", "label": "Language of scanned pages", "when": {"ocr": ["auto"]}}
READ_SCANS = choice("ocr", "Scanned pages", (("auto", "Read them with OCR"), ("off", "Do not read them")))
NINE = (
    ("top-left", "Top left"), ("top", "Top"), ("top-right", "Top right"), ("left", "Left"), ("center", "Centre"),
    ("right", "Right"), ("bottom-left", "Bottom left"), ("bottom", "Bottom"), ("bottom-right", "Bottom right"),
)
SIX = tuple(p for p in NINE if p[0] not in ("left", "center", "right"))
PAPER = (("a4", "A4"), ("letter", "Letter"), ("legal", "Legal"), ("a5", "A5"))


def when(**conditions):
    return {"when": conditions}


TOOLS = {}


def tool(code, title, group, about, engine, accepts=PDF, files=(1, 1), options=(), needs=(), makes="pdf", chain=False, editor=None, assets=0, action=None, **more):
    TOOLS[code] = {
        "code": code, "title": title, "group": group, "about": about, "engine": engine, "accepts": tuple(accepts),
        "min_files": files[0], "max_files": files[1], "options": tuple(options), "needs": tuple(needs), "makes": makes,
        "chain": chain, "editor": editor, "assets": assets, "action": action or title, **more,
    }


# The groups, in the order the page shows them.
GROUPS = (
    ("organize", "Organize pages"), ("optimize", "Improve a file"), ("to", "Make a PDF"), ("from", "Turn a PDF into"),
    ("edit", "Edit and sign"), ("security", "Security"), ("read", "Read and compare"),
)

tool("merge", "Merge PDF", "organize", "Join several PDFs into one, in the order you want.", "organize.merge", files=(2, 40), action="Merge",
     options=(flag("bookmarks", "Add a bookmark for each file", True), flag("blank_between", "Start each file on a new sheet when printed on both sides")))
tool("split", "Split PDF", "organize", "Take pages out, or cut one PDF into several.", "organize.split", action="Split", editor="pick",
     options=(choice("mode", "How to split", (("ranges", "By page ranges"), ("extract", "Take some pages out"), ("each", "Every page on its own"), ("every", "Every few pages"), ("size", "By file size"))),
              text("pages", "Pages", most=2000, hint="One file for each range, with ; between them: 1-3; 4-6. To take pages out, list them: 1, 3, 5-7.", **when(mode=["ranges", "extract"])),
              number("every", "Pages in each file", 1, 1, 500, **when(mode=["every"])),
              number("megabytes", "Largest file", 5, 1, 20, 0.5, "MB", **when(mode=["size"]))))
tool("organize", "Organize PDF", "organize", "Sort, turn, add and delete pages.", "organize.organize", files=(1, 10), editor="organize", action="Save", options=(data("pages"),))
tool("rotate", "Rotate PDF", "organize", "Turn pages the right way up, in many files at once.", "organize.rotate", files=(1, 30), chain=True, action="Rotate",
     options=(choice("angle", "Turn", (("90", "Right 90°"), ("270", "Left 90°"), ("180", "Upside down"))),
              choice("which", "Which pages", (("all", "All pages"), ("portrait", "Upright pages only"), ("landscape", "Sideways pages only"))), PAGES))
tool("crop", "Crop PDF", "organize", "Cut the margins, or keep one area of the page.", "organize.crop", chain=True, editor="crop", action="Crop",
     options=(choice("mode", "How to crop", (("area", "Draw the area to keep"), ("margins", "Cut the margins"), ("content", "Trim the empty space around the page"))),
              data("area"), number("top", "Top", 10, 0, 300, 1, "mm", **when(mode=["margins"])), number("right", "Right", 10, 0, 300, 1, "mm", **when(mode=["margins"])),
              number("bottom", "Bottom", 10, 0, 300, 1, "mm", **when(mode=["margins"])), number("left", "Left", 10, 0, 300, 1, "mm", **when(mode=["margins"])),
              number("margin", "Space to leave", 5, 0, 50, 1, "mm", **when(mode=["content"])), PAGES))
tool("page_numbers", "Page numbers", "organize", "Number the pages, in English or Nepali figures.", "edit.page_numbers", files=(1, 30), chain=True, needs=("draw",), action="Add numbers",
     options=(choice("place", "Place", SIX, "bottom", kind="grid"), text("format", "Format", "{n}", 60, hint="{n} is the page, {total} the last one: Page {n} of {total}."),
              choice("numerals", "Figures", (("english", "1, 2, 3"), ("nepali", "१, २, ३"), ("roman", "i, ii, iii"))),
              number("first", "First number", 1, 0, 9999), number("size", "Size", 10, 5, 60, 1, "pt"), number("margin", "From the edge", 10, 0, 60, 1, "mm"),
              FONT, flag("bold", "Bold"), colour("color", "Colour"), flag("mirror", "Swap sides on every second page"), PAGES))

tool("compress", "Compress PDF", "optimize", "Make a file smaller while it still looks right.", "optimize.compress", files=(1, 20), chain=True, action="Compress",
     options=(choice("level", "How much", (("recommended", "Recommended: small and clear"), ("light", "Less: keeps more detail"), ("extreme", "Most: smallest file"))), flag("gray", "Black and white")))
tool("repair", "Repair PDF", "optimize", "Recover pages from a damaged PDF.", "optimize.repair", files=(1, 10), chain=True, action="Repair")
tool("ocr", "OCR PDF", "optimize", "Make a scanned PDF searchable, in English and Nepali.", "ocr.ocr", files=(1, 5), chain=True, needs=("ocr",), action="Read the text",
     options=(OCR_LANGUAGE, flag("force", "Also read pages that already have text"), flag("text", "Give the text as a file too"), PAGES))
tool("pdfa", "PDF to PDF/A", "optimize", "Make the archive version, for keeping for years.", "optimize.to_pdfa", files=(1, 10), chain=True, needs=("gs",), action="Convert",
     options=(choice("level", "Version", (("2", "PDF/A-2b (most used)"), ("1", "PDF/A-1b (oldest)"), ("3", "PDF/A-3b (may carry attachments)"))),))

tool("word_to_pdf", "Word to PDF", "to", "Turn DOC and DOCX files into PDF.", "office.to_pdf", WORD, (1, 10), needs=("office",), chain=True, action="Convert")
tool("powerpoint_to_pdf", "PowerPoint to PDF", "to", "Turn PPT and PPTX slides into PDF.", "office.to_pdf", SLIDES, (1, 10), needs=("office",), chain=True, action="Convert")
tool("excel_to_pdf", "Excel to PDF", "to", "Turn Excel sheets into PDF.", "office.to_pdf", SHEETS, (1, 10), needs=("office",), chain=True, action="Convert",
     options=(flag("landscape", "Sideways pages", hint="For XLSX files."), flag("fit_width", "Fit every column on the page", hint="For XLSX files.")))
tool("jpg_to_pdf", "JPG to PDF", "to", "Put pictures into a PDF, with the paper and margins you choose.", "images.images_to_pdf", IMAGES, (1, 100), chain=True, action="Convert",
     options=(choice("paper", "Paper", (*PAPER, ("fit", "Same size as the picture"))), choice("orientation", "Direction", (("auto", "As each picture is"), ("portrait", "Upright"), ("landscape", "Sideways"))),
              number("margin", "Margin", 0, 0, 60, 1, "mm"), flag("separate", "A PDF for each picture")))
tool("html_to_pdf", "HTML to PDF", "to", "Save a web page, or an HTML file, as a PDF.", "web.to_pdf", ("html", "htm"), (0, 5), needs=("draw",), editor="web", action="Convert",
     options=(text("url", "Web address", most=2000), choice("paper", "Paper", PAPER), choice("orientation", "Direction", (("portrait", "Upright"), ("landscape", "Sideways"))),
              number("margin", "Margin", 12, 0, 60, 1, "mm"), choice("look", "Look", (("screen", "As on the screen"), ("print", "As the page wants to be printed")))))
tool("scan_to_pdf", "Scan to PDF", "to", "Photograph paper with your phone and get a clean PDF here.", "images.scan_to_pdf", IMAGES, (1, 60), chain=True, editor="scan", action="Make the PDF",
     options=(choice("look", "Look", (("color", "Clean, in colour"), ("bw", "Black and white"), ("photo", "Leave the photo as it is"))), choice("paper", "Paper", (*PAPER, ("fit", "Same shape as the photo"))),
              flag("trim", "Cut away the table around the paper", True)))

tool("pdf_to_word", "PDF to Word", "from", "Turn a PDF into a Word file you can edit.", "convert.to_word", files=(1, 5), makes="docx", chain=True, action="Convert",
     options=(choice("format", "Format", (("docx", "DOCX"), ("doc", "DOC, for Word before 2007"))), READ_SCANS, READ_IN, flag("drop_running", "Leave out headers and footers that repeat"), PAGES))
tool("pdf_to_powerpoint", "PDF to PowerPoint", "from", "Turn a PDF into slides you can edit.", "convert.to_powerpoint", files=(1, 5), makes="pptx", chain=True, action="Convert",
     options=(choice("format", "Format", (("pptx", "PPTX"), ("ppt", "PPT, for PowerPoint before 2007"))), READ_SCANS, READ_IN, PAGES))
tool("pdf_to_excel", "PDF to Excel", "from", "Take the tables out of a PDF into Excel.", "convert.to_excel", files=(1, 5), makes="xlsx", chain=True, action="Convert",
     options=(choice("take", "Take", (("tables", "The tables"), ("all", "All the text"))), choice("sheets", "Sheets", (("page", "One for each page"), ("one", "All on one"))),
              flag("numbers", "Turn figures into numbers", True), READ_SCANS, READ_IN, PAGES))
tool("pdf_to_jpg", "PDF to JPG", "from", "Every page as a picture, or the pictures inside it.", "images.pdf_to_images", files=(1, 5), makes="jpg", chain=True, action="Convert",
     options=(choice("mode", "Take", (("pages", "Every page as a picture"), ("pictures", "The pictures inside the PDF"))), choice("format", "Format", (("jpg", "JPG"), ("png", "PNG")), **when(mode=["pages"])),
              choice("dpi", "Sharpness", (("150", "Normal (150 dpi)"), ("96", "Screen (96 dpi)"), ("300", "Print (300 dpi)")), whole=True, **when(mode=["pages"])),
              number("quality", "JPG quality", 85, 30, 100, **when(mode=["pages"])), PAGES))
tool("pdf_to_markdown", "PDF to Markdown", "from", "Headings, lists, tables and links as plain Markdown.", "convert.to_markdown", files=(1, 5), makes="md", chain=True, action="Convert",
     options=(flag("pictures", "Include the pictures"), flag("drop_running", "Leave out headers and footers that repeat", True), READ_SCANS, READ_IN, PAGES))

tool("edit", "Edit PDF", "edit", "Add text, pictures, shapes and drawings to pages.", "edit.edit", needs=("draw",), editor="edit", assets=20, action="Save", options=(data("elements"),))
tool("sign", "Sign PDF", "edit", "Sign a PDF yourself, or ask others to sign it.", "edit.sign", needs=("draw",), editor="sign", assets=20, action="Sign", options=(data("elements"),))
tool("watermark", "Watermark", "edit", "Stamp words or a picture over the pages.", "edit.watermark", files=(1, 30), needs=("draw",), chain=True, assets=1, editor="watermark", action="Stamp",
     options=(choice("kind", "Stamp", (("text", "Words"), ("image", "A picture"))), long_text("text", "Words", 200, **when(kind=["text"])),
              FONT | when(kind=["text"]), number("size", "Size", 60, 6, 200, 1, "pt", **when(kind=["text"])), colour("color", "Colour", "#6b7280", **when(kind=["text"])),
              flag("bold", "Bold", True, **when(kind=["text"])), flag("italic", "Italic", **when(kind=["text"])), number("scale", "Width of the page", 40, 5, 100, 1, "%", **when(kind=["image"])),
              choice("place", "Place", NINE, "center", kind="grid", when={"tile": [False]}), flag("tile", "Repeat over the whole page"), number("angle", "Turn", 45, -180, 180, 5, "°"),
              number("opacity", "Strength", 30, 5, 100, 5, "%"), choice("layer", "Layer", (("over", "Over the page"), ("under", "Under the page"))), PAGES))
tool("form_fill", "PDF Forms", "edit", "Fill a form, or turn a plain PDF into one.", "forms.fill", needs=("draw",), editor="forms", action="Save",
     options=(data("values"), flag("flatten", "Lock the answers so they cannot be changed")))
tool("form_create", "Create a form", "edit", "", "forms.create", needs=("draw",), hidden=True, options=(data("fields"),))
tool("form_read", "Read a form", "edit", "", "forms.read", hidden=True, makes="data")

tool("protect", "Protect PDF", "security", "Lock a PDF with a password.", "security.protect", files=(1, 20), chain=True, action="Protect",
     options=(password("password", "Password", need=True), password("again", "Password again", need=True, same="password"), flag("no_print", "Do not allow printing"), flag("no_copy", "Do not allow copying text"), flag("no_edit", "Do not allow changes")))
tool("unlock", "Unlock PDF", "security", "Take the password off a PDF you can open.", "security.unlock", files=(1, 20), chain=True, action="Unlock", options=(password("password", "Its password", hint="Leave empty if it opens without one."),))
tool("redact", "Redact PDF", "security", "Remove private text and pictures for good.", "security.redact", editor="redact", action="Redact",
     options=(data("areas"), long_text("words", "Words to remove", hint="One on each line. Every place they appear is removed."), flag("match_case", "Capital letters matter"),
              several("find", "Find and remove", (("email", "Email addresses"), ("phone", "Phone numbers"), ("date", "Dates"), ("number", "Long numbers"))),
              choice("fill", "Cover with", (("black", "Black"), ("white", "White"), ("gray", "Grey")))))

tool("compare", "Compare PDF", "read", "See what changed between two versions.", "compare.compare", files=(2, 2), editor="compare", needs=("draw",), action="Compare",
     options=(choice("mode", "Compare", (("text", "The words"), ("look", "How the pages look"))),))
tool("summarize", "AI Summarizer", "read", "The key points of a long document.", "ai.summarize", needs=("draw",), editor="summary", makes="md", action="Summarize", sends="optional",
     options=(choice("length", "Length", (("medium", "Medium"), ("short", "Short"), ("long", "Long"))),
              choice("language", "In", (("same", "The document's language"), ("en", "English"), ("ne", "Nepali"), ("hi", "Hindi"))), READ_SCANS, READ_IN, PAGES))
tool("translate", "Translate PDF", "read", "Translate a PDF and keep its layout.", "ai.translate", needs=("draw", "ai"), action="Translate", sends="always",
     options=(choice("to", "Into", (("ne", "Nepali"), ("en", "English"), ("hi", "Hindi"), ("mai", "Maithili"), ("bho", "Bhojpuri"), ("new", "Nepal Bhasa (Newar)"), ("bn", "Bengali"),
                                    ("fr", "French"), ("de", "German"), ("es", "Spanish"), ("pt", "Portuguese"), ("ru", "Russian"))),
              choice("tone", "Tone", (("same", "As the document is"), ("formal", "Formal"), ("plain", "Everyday words"))), READ_SCANS, READ_IN, PAGES))
tool("sign_apply", "Sign", "edit", "", "signing.apply", needs=("draw",), hidden=True, assets=2, options=(data("elements"), data("certificate")))
tool("workflow", "Workflow", "organize", "", "workflow.run", PDF + IMAGES + WORD + SLIDES + SHEETS, (1, 30), hidden=True, makes="any", options=(data("steps"),))

# Not for a request to ask for by name: each is reached through its own address.
INTERNAL = ("sign_apply",)
CHAINABLE = tuple(code for code, t in TOOLS.items() if t["chain"])


def get(code):
    found = TOOLS.get(code) if isinstance(code, str) else None
    if not found:
        raise ToolError("There is no such tool.")
    return found


def clean_options(spec, given):
    """The options a tool declares, each of its own type and within its limits."""
    if given is None:
        given = {}
    if not isinstance(given, dict):
        raise ToolError("The options could not be read.")
    out = {}
    for option in spec["options"]:
        out[option["name"]] = clean_option(option, given.get(option["name"], option["default"]))
    for option in spec["options"]:
        if option.get("need") and not out[option["name"]]:
            raise ToolError(f"{option['label']} is needed.")
        if option.get("same") and out[option["name"]] != out[option["same"]]:
            raise ToolError("The two passwords are not the same.")
    return out


def clean_option(option, value):
    kind, label = option["type"], option.get("label", option["name"])
    if value is None:
        value = option["default"]
    if kind == "data":
        return value
    if kind == "flag":
        return value if isinstance(value, bool) else str(value).lower() in ("true", "1", "yes", "on")
    if kind == "choice":
        value = str(value)
        if value not in [o["value"] for o in option["options"]]:
            raise ToolError(f"“{label}” is not one of its choices.")
        return int(value) if option.get("whole") else value
    if kind == "several":
        if not isinstance(value, list):
            raise ToolError(f"“{label}” could not be read.")
        have = [o["value"] for o in option["options"]]
        return [v for v in value if v in have]
    if kind == "number":
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ToolError(f"“{label}” must be a number.")
        if not option["min"] <= value <= option["max"]:
            raise ToolError(f"“{label}” must be from {option['min']} to {option['max']}.")
        return int(value) if value == int(value) else value
    if kind == "color":
        if not isinstance(value, str) or not COLOR.match(value):
            raise ToolError(f"“{label}” is not a colour.")
        return value
    if not isinstance(value, str):
        raise ToolError(f"“{label}” must be text.")
    value = value.replace("\x00", "")
    if len(value) > option["most"]:
        raise ToolError(f"“{label}” is too long.")
    return value


def public(spec):
    """What the screen is told about a tool."""
    keys = ("code", "title", "group", "about", "accepts", "min_files", "max_files", "options", "makes", "chain", "editor", "assets", "action", "needs")
    return {k: spec[k] for k in keys} | {"sends": spec.get("sends", "")}
