"""What most tools need: opening a PDF, naming results, page ranges, programs."""

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import pikepdf

from .errors import ToolError, Unavailable
from .names import clean_stem

MAX_PAGES = 1000
# All a job's files together: what it was given, what it is doing, what it has made.
MOST_SPACE = 400 * 1024 * 1024
# Pillow refuses a bigger picture: a few kilobytes can claim gigabytes of pixels.
MAX_PIXELS = 80_000_000


class Context:
    """One run: where its files are, and how it reports how far it has got."""

    def __init__(self, folder, progress=None, engines=None, secrets=None):
        self.folder = Path(folder)
        self.out = self.folder / "out"
        self.tmp = self.folder / "tmp"
        self.out.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.assets = []
        self.data = {}
        self.notes = []
        self.made = []  # results, in the order they were made
        self.secrets = secrets or {}
        self._progress = progress or (lambda done, total, text: None)
        self._looked = 0.0

    def progress(self, done, total, text=""):
        self.check_room()
        self._progress(done, total, text)

    def check_room(self):
        """One job's files may not fill the server's disk, whatever was asked of it."""
        now = time.monotonic()
        if now - self._looked < 1:
            return
        self._looked = now
        if sum(f.stat().st_size for f in self.folder.rglob("*") if f.is_file()) > MOST_SPACE:
            raise ToolError("This would make more than the server has room for. Do fewer pages or files at a time.")

    def note(self, text):
        """Something the person should know about the result."""
        if text not in self.notes:
            self.notes.append(text)

    def scratch(self, suffix=""):
        fd, path = tempfile.mkstemp(suffix=suffix, dir=self.tmp)
        os.close(fd)
        return Path(path)


class Source:
    """A file handed in: where it is, and the name it came with."""

    def __init__(self, path, name):
        self.path = Path(path)
        self.name = name

    @property
    def stem(self):
        return clean_stem(os.path.splitext(self.name)[0])

    @property
    def ext(self):
        return os.path.splitext(self.name)[1].lower().lstrip(".")


def results(ctx):
    """What was really made, in order. A path can be given out twice, or never written."""
    return [p for p in dict.fromkeys(ctx.made) if p.is_file()]


def out_path(ctx, stem, ext):
    """A path in the results folder no earlier result has taken."""
    stem = clean_stem(stem)
    path = ctx.out / f"{stem}.{ext}"
    n = 2
    while path.exists() or path in ctx.made:
        path = ctx.out / f"{stem} ({n}).{ext}"
        n += 1
    ctx.made.append(path)
    return path


# --- PDFs --------------------------------------------------------------------


@contextmanager
def open_pdf(source, password="", limit=MAX_PAGES):
    """Open a PDF, saying what is wrong in plain words when it cannot be."""
    path = source.path if isinstance(source, Source) else Path(source)
    name = source.name if isinstance(source, Source) else "The file"
    try:
        pdf = pikepdf.open(path, password=password or "")
    except pikepdf.PasswordError:
        raise ToolError(
            f"{name} is locked with a password. Use Unlock PDF first."
            if not password
            else f"That password does not open {name}."
        )
    except Exception:
        raise ToolError(f"{name} could not be read as a PDF. Try Repair PDF on it.")
    try:
        try:
            count = len(pdf.pages)
        except Exception:
            raise ToolError(f"{name} is damaged. Try Repair PDF on it.")
        if count < 1:
            raise ToolError(f"{name} has no pages.")
        if count > limit:
            raise ToolError(f"{name} has {count} pages. The most this tool takes is {limit}.")
        yield pdf
    finally:
        pdf.close()


def save_pdf(pdf, path, **kwargs):
    options = {"object_stream_mode": pikepdf.ObjectStreamMode.generate, "compress_streams": True}
    options.update(kwargs)
    pdf.save(path, **options)
    return path


def page_box(page):
    """(x0, y0, x1, y1) of what is shown, before the page's own rotation."""

    def norm(box):
        a, b, c, d = (float(v) for v in box)
        return min(a, c), min(b, d), max(a, c), max(b, d)

    media = norm(page.mediabox)
    try:
        crop = norm(page.cropbox)
    except Exception:
        crop = media
    box = (max(media[0], crop[0]), max(media[1], crop[1]), min(media[2], crop[2]), min(media[3], crop[3]))
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        box = media
    if box[2] - box[0] < 1 or box[3] - box[1] < 1:
        box = (0.0, 0.0, 595.0, 842.0)
    return box


def page_rotation(page):
    """0, 90, 180 or 270: the page's own, or the one it inherits."""
    node, depth = page.obj, 0
    while node is not None and depth < 32:
        if "/Rotate" in node:
            try:
                return int(node["/Rotate"]) % 360 // 90 * 90
            except Exception:
                return 0
        node, depth = node.get("/Parent"), depth + 1
    return 0


def shown_size(page):
    """(width, height) in points as the reader sees the page."""
    x0, y0, x1, y1 = page_box(page)
    w, h = x1 - x0, y1 - y0
    return (h, w) if page_rotation(page) in (90, 270) else (w, h)


def shown_matrix(page):
    """Maps a point on the page as shown (origin bottom left) to PDF space."""
    x0, y0, x1, y1 = page_box(page)
    w, h = x1 - x0, y1 - y0
    return {
        0: (1, 0, 0, 1, x0, y0),
        90: (0, 1, -1, 0, x0 + w, y0),
        180: (-1, 0, 0, -1, x0 + w, y0 + h),
        270: (0, -1, 1, 0, x0, y0 + h),
    }[page_rotation(page)]


def shown_rect_to_pdf(page, x, y, w, h):
    """A box given as fractions of the shown page, top-left origin -> (x0, y0, x1, y1)."""
    sw, sh = shown_size(page)
    left, right = x * sw, (x + w) * sw
    top, bottom = sh - y * sh, sh - (y + h) * sh
    a, b, c, d, e, f = shown_matrix(page)
    pts = [(a * px + c * py + e, b * px + d * py + f) for px, py in ((left, bottom), (right, top))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def place_form(pdf, page, form, matrix, under=False, blend=None):
    """Draw a form XObject on a page through `matrix`, mixed with what is there when `blend` says how."""
    name = page.add_resource(form, pikepdf.Name.XObject)
    numbers = " ".join(f"{float(v):.6f}".rstrip("0").rstrip(".") for v in matrix)
    mix = ""
    if blend:
        state = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.ExtGState, BM=pikepdf.Name("/" + blend)))
        mix = f"{page.add_resource(state, pikepdf.Name.ExtGState)} gs "
    draw = f"q {mix}{numbers} cm {name} Do Q\n".encode()
    if under:
        page.contents_add(draw, prepend=True)
        return
    # The page's own drawing may leave its graphics state changed; close it off.
    page.contents_add(b"q\n", prepend=True)
    page.contents_add(b"\nQ\n" + draw)


def place_text(pdf, page, layer):
    """Lay a page the size of `page` as shown (OCR's text layer) over it."""
    form = pdf.copy_foreign(layer.as_form_xobject())
    sw, sh = shown_size(page)
    x0, y0, x1, y1 = page_box(layer)
    sx, sy = sw / max(1, x1 - x0), sh / max(1, y1 - y0)
    a, b, c, d, e, f = shown_matrix(page)
    place_form(pdf, page, form, (a * sx, b * sx, c * sy, d * sy, e, f))


def parse_pages(text, total, default_all=True):
    """"1-3, 5, 8-" -> zero-based page numbers, in the order written."""
    text = (text or "").strip().lower()
    if not text or text == "all":
        return list(range(total)) if default_all else []
    if text in ("odd", "even"):
        return [i for i in range(total) if (i % 2 == 0) == (text == "odd")]
    pages = []
    for part in re.split(r"[,;\s]+(?![-–])", text):
        part = part.strip().replace("–", "-").replace(" ", "")
        if not part:
            continue
        match = re.fullmatch(r"(\d*)-(\d*)|(\d+)", part)
        if not match or part == "-":
            raise ToolError(f"“{part}” is not a page or a range. Write pages like 1-3, 5, 8.")
        if match.group(3):
            first = last = int(match.group(3))
        else:
            first = int(match.group(1) or 1)
            last = int(match.group(2) or total)
        if not (1 <= first <= total and 1 <= last <= total):
            raise ToolError(f"Page {part} is outside this file, which has {total} page{'s' if total != 1 else ''}.")
        step = 1 if last >= first else -1
        pages.extend(range(first - 1, last - 1 + step, step))
        if len(pages) > MAX_PAGES * 2:
            raise ToolError("That is too many pages.")
    return pages


# --- other programs ----------------------------------------------------------


def find_program(*names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def need_program(label, *names):
    path = find_program(*names)
    if not path:
        raise Unavailable(f"{label} is not installed on this server, so this tool cannot run.")
    return path


def run(command, timeout, cwd=None, env=None, stdin=None):
    """Run a program in its own process group and kill all of it on a timeout."""
    process = subprocess.Popen(
        [str(c) for c in command],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = process.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolError("This file took too long. Try a smaller one, or fewer pages.")
    finally:
        # also when this process itself is being stopped (SystemExit)
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    return process.returncode, out, err


def human_size(n):
    for unit in ("B", "KB", "MB"):
        if n < 1024 or unit == "MB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
