"""OCR: an invisible layer of text over scanned pages, with Tesseract."""

import os
import re

import pikepdf
import pypdfium2

from .common import Source, find_program, need_program, open_pdf, out_path, parse_pages, place_text, run, save_pdf
from .errors import ToolError, Unavailable

LANGUAGE = re.compile(r"^[a-z_]{3,10}(\+[a-z_]{3,10}){0,3}$")


_LANGUAGES = None


def languages():
    global _LANGUAGES
    if _LANGUAGES is None:
        _LANGUAGES = find_languages()
    return _LANGUAGES


def find_languages():
    program = find_program("tesseract")
    if not program:
        return []
    code, out, err = run([program, "--list-langs"], timeout=20)
    return [l.strip() for l in (out or err).decode("utf-8", "replace").splitlines()[1:] if l.strip() not in ("", "osd")]


def check_language(language):
    if not LANGUAGE.match(language or ""):
        raise ToolError("Choose the language the pages are in.")
    have = set(languages())
    missing = [l for l in language.split("+") if l not in have]
    if missing:
        names = {"nep": "Nepali", "eng": "English", "hin": "Hindi"}
        raise Unavailable(f"OCR for {', '.join(names.get(m, m) for m in missing)} is not installed on this server.")


def environment():
    env = {"PATH": os.environ.get("PATH", ""), "OMP_THREAD_LIMIT": "2", "LANG": "C.UTF-8"}
    for key in ("TESSDATA_PREFIX", "LD_LIBRARY_PATH"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def words(ctx, image, language):
    """[(word, x, y, w, h)] read off a picture, the places as fractions of it."""
    program = need_program("Tesseract (OCR)", "tesseract")
    check_language(language)
    path = ctx.scratch(".png")
    image.convert("L").save(path, "PNG")
    code, out, _ = run([program, path, "stdout", "-l", language, "--psm", "3", "tsv"], timeout=120, env=environment())
    path.unlink(missing_ok=True)
    found = []
    if code:
        return found
    w, h = image.size
    for row in out.decode("utf-8", "replace").splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or cells[0] != "5" or not cells[11].strip():
            continue
        x, y, ww, wh = (int(v) for v in cells[6:10])
        if float(cells[10]) >= 25:
            found.append((cells[11].strip(), x / w, y / h, ww / w, wh / h))
    return found


def ocr(ctx, sources, options):
    for source in sources:
        with open_pdf(source) as pdf:
            chosen = parse_pages(options.get("pages"), len(pdf.pages))
        made = searchable(ctx, source, options["language"], sorted(set(chosen)), options.get("force"))
        target = out_path(ctx, f"{source.stem} OCR", "pdf")
        os.replace(made.path, target)
        if options.get("text"):
            document = pypdfium2.PdfDocument(str(target))
            try:
                text = "\n\n".join(document[i].get_textpage().get_text_range() for i in sorted(set(chosen)))
            finally:
                document.close()
            out_path(ctx, f"{source.stem} text", "txt").write_text(text.replace("\r\n", "\n"), encoding="utf-8")


def searchable(ctx, source, language, chosen, force=False):
    """A copy of `source` whose scanned pages have text that can be found and copied."""
    program = need_program("Tesseract (OCR)", "tesseract")
    check_language(language)
    document = pypdfium2.PdfDocument(str(source.path))
    skipped, done = [], 0
    try:
        with open_pdf(source) as pdf:
            for n, i in enumerate(chosen):
                ctx.progress(n, len(chosen), f"Reading page {n + 1} of {len(chosen)}")
                page = document[i]
                if not force and len(page.get_textpage().get_text_range().strip()) > 20:
                    skipped.append(i + 1)
                    continue
                w, h = page.get_size()
                scale = min(300 / 72, 5200 / max(w, h))
                image = ctx.scratch(".png")
                page.render(scale=scale).to_pil().convert("L").save(image, "PNG", dpi=(scale * 72, scale * 72))
                base = ctx.scratch("")
                code, _, _ = run(
                    [program, image, base, "-l", language, "--dpi", str(round(scale * 72)), "--psm", "3",
                     "-c", "textonly_pdf=1", "pdf"],
                    timeout=120, env=environment(),
                )
                layer = base.with_name(base.name + ".pdf")
                image.unlink(missing_ok=True)
                if code or not layer.exists():
                    ctx.note(f"Page {i + 1} could not be read.")
                    continue
                with pikepdf.open(layer) as text:
                    place_text(pdf, pdf.pages[i], text.pages[0])
                layer.unlink()
                done += 1
            made = ctx.scratch(".pdf")
            save_pdf(pdf, made)
    finally:
        document.close()
    if skipped and not done:
        ctx.note("These pages already have text that can be selected, so nothing was changed.")
    elif skipped:
        ctx.note(f"{len(skipped)} page{'s' if len(skipped) != 1 else ''} already had text and {'were' if len(skipped) != 1 else 'was'} left alone.")
    return Source(made, source.name)
