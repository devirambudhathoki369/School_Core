"""Compress, repair, PDF/A."""

import io
from pathlib import Path

import pikepdf
from PIL import Image

from .common import MAX_PIXELS, find_program, human_size, need_program, open_pdf, out_path, run, save_pdf
from .errors import ToolError

# most pixels per inch a picture keeps, and the JPEG quality it is saved at
LEVELS = {"light": (220, 85), "recommended": (150, 72), "extreme": (96, 50)}


def compress(ctx, sources, options):
    dpi, quality = LEVELS[options["level"]]
    for n, source in enumerate(sources):
        before = source.path.stat().st_size
        ctx.progress(n, len(sources), f"Compressing {source.name}")
        best = None
        with open_pdf(source) as pdf:
            shrink_pictures(ctx, pdf, dpi, quality, options.get("gray"))
            drop_waste(pdf)
            path = ctx.scratch(".pdf")
            save_pdf(pdf, path, recompress_flate=True)
            best = path
        gs = find_program("gs")
        if gs and before < 60 * 1024 * 1024:
            other = ctx.scratch(".pdf")
            try:
                code, _, _ = run(ghostscript_compress(gs, best, other, dpi, quality, options.get("gray")), timeout=150)
                if code == 0 and 0 < other.stat().st_size < best.stat().st_size and same_pages(best, other):
                    best = other
            except ToolError:
                pass
        target = out_path(ctx, f"{source.stem} compressed", "pdf")
        after = best.stat().st_size
        if after >= before:
            target.write_bytes(source.path.read_bytes())
            ctx.note(f"{source.name} is already as small as this can make it, so it is unchanged.")
            after = before
        else:
            target.write_bytes(best.read_bytes())
            saved = round(100 * (before - after) / before)
            ctx.note(f"{source.name}: {human_size(before)} to {human_size(after)}, {saved}% smaller.")
        ctx.data.setdefault("sizes", []).append({"name": source.name, "before": before, "after": after})


def ghostscript_compress(gs, source, target, dpi, quality, gray):
    command = [
        gs, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.6",
        "-dDetectDuplicateImages=true", "-dCompressFonts=true", "-dSubsetFonts=true", "-dAutoRotatePages=/None",
        "-dPreserveAnnots=true", "-dDownsampleColorImages=true", "-dDownsampleGrayImages=true",
        "-dDownsampleMonoImages=true", f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
        f"-dMonoImageResolution={max(300, dpi)}", "-dColorImageDownsampleThreshold=1.2",
        "-dGrayImageDownsampleThreshold=1.2", f"-dJPEGQ={quality}",
    ]
    if gray:
        command += ["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray"]
    return command + [f"-sOutputFile={target}", str(source)]


def same_pages(a, b):
    try:
        with pikepdf.open(a) as one, pikepdf.open(b) as two:
            return len(one.pages) == len(two.pages)
    except Exception:
        return False


def placed_widths(pdf):
    """The widest each picture is drawn, in inches, by object id."""
    widest = {}
    for page in pdf.pages:
        try:
            walk_images(page, page.obj.get("/Resources"), widest, 0)
        except Exception:
            continue
    return widest


def walk_images(holder, resources, widest, depth, base=None):
    if depth > 4 or resources is None:
        return
    xobjects = resources.get("/XObject") or {}
    matrix = base or pikepdf.Matrix()
    stack = []
    for op in pikepdf.parse_content_stream(holder):
        name = str(op.operator)
        if name == "q":
            stack.append(matrix)
        elif name == "Q":
            matrix = stack.pop() if stack else (base or pikepdf.Matrix())
        elif name == "cm":
            matrix = pikepdf.Matrix(*[float(v) for v in op.operands]) @ matrix
        elif name == "Do":
            item = xobjects.get(str(op.operands[0]))
            if item is None:
                continue
            if item.get("/Subtype") == pikepdf.Name.Image:
                width = max((matrix.a**2 + matrix.b**2) ** 0.5, 1) / 72
                widest[item.objgen] = max(widest.get(item.objgen, 0), width)
            elif item.get("/Subtype") == pikepdf.Name.Form:
                inner = pikepdf.Matrix(*[float(v) for v in item.get("/Matrix", [1, 0, 0, 1, 0, 0])]) @ matrix
                walk_images(item, item.get("/Resources") or resources, widest, depth + 1, inner)


def shrink_pictures(ctx, pdf, dpi, quality, gray):
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    widths = placed_widths(pdf)
    pictures = [o for o in pdf.objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == pikepdf.Name.Image]
    for n, stream in enumerate(pictures):
        ctx.progress(n, len(pictures), f"Picture {n + 1} of {len(pictures)}")
        try:
            shrink_picture(pdf, stream, widths.get(stream.objgen), dpi, quality, gray)
        except Exception:
            continue  # a kind of picture this cannot read is left as it is


def shrink_picture(pdf, stream, inches, dpi, quality, gray):
    if stream.get("/ImageMask") or "/Mask" in stream or "/Decode" in stream:
        return
    if int(stream.get("/BitsPerComponent", 8)) == 1:
        return  # black-and-white scans are small already, and blur when resized
    size = len(stream.read_raw_bytes())
    if size < 8 * 1024:
        return
    image = pikepdf.PdfImage(stream).as_pil_image()
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    if gray:
        image = image.convert("L")
    if inches and image.width / inches > dpi * 1.15:
        scale = dpi * inches / image.width
        image = image.resize(
            (max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS
        )
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
    data = buffer.getvalue()
    if len(data) > size * 0.92:
        return
    mask = stream.get("/SMask")
    stream.write(data, filter=pikepdf.Name.DCTDecode)
    stream.Width, stream.Height, stream.BitsPerComponent = image.width, image.height, 8
    stream.ColorSpace = pikepdf.Name.DeviceGray if image.mode == "L" else pikepdf.Name.DeviceRGB
    for key in ("/DecodeParms", "/Intent"):
        if key in stream:
            del stream[key]
    if mask is not None:
        stream.SMask = mask


def drop_waste(pdf):
    """Thumbnails, editing leftovers and unused resources."""
    for page in pdf.pages:
        for key in ("/Thumb", "/PieceInfo"):
            if key in page.obj:
                del page.obj[key]
    if "/PieceInfo" in pdf.Root:
        del pdf.Root["/PieceInfo"]
    pdf.remove_unreferenced_resources()


def repair(ctx, sources, options):
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Reading {source.name}")
        target = out_path(ctx, f"{source.stem} repaired", "pdf")
        pages, how = rescue(ctx, source, target)
        ctx.note(f"{source.name}: {pages} page{'s' if pages != 1 else ''} recovered{how}.")


def rescue(ctx, source, target):
    data = source.path.read_bytes()
    start = data.find(b"%PDF-")
    if start > 0:
        # an email or a web page saved in front of the file itself
        path = ctx.scratch(".pdf")
        path.write_bytes(data[start:])
    else:
        path = source.path
    # each attempt keeps the copy with the most pages
    best = (0, "")
    for attempt, how in ((by_qpdf, ""), (by_pdfium, " by reading page by page"), (by_ghostscript, " by redrawing it")):
        made = ctx.scratch(".pdf")
        try:
            attempt(path, made)
            with pikepdf.open(made) as pdf:
                pages = sum(1 for page in pdf.pages if readable(page))
            if not shows_something(made):
                continue  # blank pages are not a recovery
        except pikepdf.PasswordError:
            raise ToolError(f"{source.name} is locked with a password. Use Unlock PDF first.")
        except Exception:
            continue
        if pages > best[0]:
            target.write_bytes(made.read_bytes())
            best = (pages, how)
        if best[0] and attempt is by_qpdf and intact(path):
            break
    if not best[0]:
        raise ToolError(f"Nothing in {source.name} could be recovered. It may not be a PDF, or it may be cut short.")
    return best


def readable(page):
    try:
        page.mediabox
        pikepdf.parse_content_stream(page)
        return True
    except Exception:
        return False


def shows_something(path):
    import pypdfium2

    document = pypdfium2.PdfDocument(str(path))
    try:
        for i in range(min(len(document), 20)):
            low, high = document[i].render(scale=0.5).to_pil().convert("L").getextrema()
            if high - low > 20:
                return True
        return False
    finally:
        document.close()


def intact(path):
    """True when qpdf finds nothing wrong, so no other attempt could do better."""
    try:
        with pikepdf.open(path) as pdf:
            return not pdf.check_pdf_syntax()
    except Exception:
        return False


def by_qpdf(path, made):
    with pikepdf.open(path) as pdf:
        if not len(pdf.pages):
            raise ToolError("empty")
        pdf.remove_unreferenced_resources()
        pdf.save(made)


def by_pdfium(path, made):
    import pypdfium2

    document = pypdfium2.PdfDocument(str(path))
    try:
        if not len(document):
            raise ToolError("empty")
        document.save(str(made))
    finally:
        document.close()


def by_ghostscript(path, made):
    gs = need_program("Ghostscript", "gs")
    if not Path(path).read_bytes()[:1024].lstrip().startswith(b"%PDF-"):
        raise ToolError("not a PDF")  # Ghostscript would run it as a PostScript program
    code, _, _ = run(
        [gs, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite", "-dAutoRotatePages=/None",
         f"-sOutputFile={made}", str(path)],
        timeout=150,
    )
    if code:
        raise ToolError("no")


SRGB_PLACES = (
    "/usr/share/color/icc/ghostscript/srgb.icc",
    "/usr/share/color/icc/sRGB.icc",
    "/usr/share/color/icc/colord/sRGB.icc",
)


def srgb_profile(ctx):
    for place in SRGB_PLACES:
        if Path(place).exists():
            return Path(place)
    from PIL import ImageCms

    path = ctx.scratch(".icc")
    path.write_bytes(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    return path


def to_pdfa(ctx, sources, options):
    gs = need_program("Ghostscript", "gs")
    part = int(options["level"])
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Converting {source.name}")
        clean = ctx.scratch(".pdf")
        with open_pdf(source) as pdf:
            if "/EmbeddedFiles" in (pdf.Root.get("/Names") or {}) and part < 3:
                ctx.note("Files attached to the PDF were left out: this kind of PDF/A does not allow them.")
            title = str(pdf.docinfo.get("/Title", "") or "") or source.stem
            for key in ("/OpenAction", "/AA"):
                if key in pdf.Root:
                    del pdf.Root[key]
            save_pdf(pdf, clean)
        profile = srgb_profile(ctx)
        setup = ctx.scratch(".ps")
        setup.write_text(pdfa_setup(profile, title))
        target = out_path(ctx, f"{source.stem} PDF-A", "pdf")
        code, _, err = run(
            [gs, "-q", "-dSAFER", f"--permit-file-read={profile}", "-dBATCH", "-dNOPAUSE", f"-dPDFA={part}",
             "-dPDFACompatibilityPolicy=1", "-sDEVICE=pdfwrite", "-sColorConversionStrategy=RGB",
             "-sProcessColorModel=DeviceRGB", "-dAutoRotatePages=/None", "-dEmbedAllFonts=true",
             f"-sOutputFile={target}", str(setup), str(clean)],
            timeout=200,
        )
        if code or not target.exists() or not same_pages(clean, target):
            target.unlink(missing_ok=True)
            raise ToolError(f"{source.name} could not be converted to PDF/A.")
        with pikepdf.open(target) as pdf:
            with pdf.open_metadata() as meta:
                claimed = meta.get("pdfaid:part")
        if claimed != str(part):
            target.unlink(missing_ok=True)
            raise ToolError(f"{source.name} holds something PDF/A does not allow, so it could not be converted.")


def pdfa_setup(profile, title):
    hexed = ("﻿" + title).encode("utf-16-be").hex()
    return f"""%!
[ /Title <{hexed}> /DOCINFO pdfmark
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} << /N 3 >> /PUT pdfmark
[{{icc_PDFA}} ({profile}) (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} << /Type /OutputIntent /S /GTS_PDFA1 /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB) >> /PUT pdfmark
[{{Catalog}} << /OutputIntents [ {{OutputIntent_PDFA}} ] >> /PUT pdfmark
"""
