"""PDF to pictures, and pictures to PDF."""

import io

import pikepdf
import pypdfium2
from PIL import Image

from .common import MAX_PIXELS, open_pdf, out_path, parse_pages, save_pdf
from .errors import ToolError
from .overlay import load_image

PAPER = {"a4": (595.276, 841.89), "letter": (612, 792), "a5": (419.528, 595.276), "legal": (612, 1008)}
MM = 72 / 25.4


def render_page(document, index, dpi):
    page = document[index]
    w, h = page.get_size()
    scale = dpi / 72
    if w * h * scale * scale > MAX_PIXELS:
        scale = (MAX_PIXELS / (w * h)) ** 0.5
    return page.render(scale=scale, draw_annots=True, may_draw_forms=True).to_pil().convert("RGB")


def pdf_to_images(ctx, sources, options):
    kind = options["format"]
    for source in sources:
        with open_pdf(source) as pdf:
            chosen = parse_pages(options.get("pages"), len(pdf.pages))
            if options["mode"] == "pictures":
                take_pictures(ctx, source, pdf, sorted(set(chosen)))
                continue
        document = pypdfium2.PdfDocument(str(source.path))
        try:
            document.init_forms()
            width = len(str(len(document)))
            for n, i in enumerate(chosen):
                ctx.progress(n, len(chosen), f"Page {n + 1} of {len(chosen)}")
                image = render_page(document, i, options["dpi"])
                target = out_path(ctx, f"{source.stem} page {i + 1:0{width}d}", "png" if kind == "png" else "jpg")
                if kind == "png":
                    image.save(target, "PNG", optimize=True)
                else:
                    image.save(target, "JPEG", quality=options["quality"], optimize=True)
        finally:
            document.close()


def take_pictures(ctx, source, pdf, chosen):
    seen, found = set(), 0
    for n, i in enumerate(chosen):
        ctx.progress(n, len(chosen), f"Page {n + 1} of {len(chosen)}")
        for stream in page_pictures(pdf.pages[i]):
            if stream.objgen in seen:
                continue
            seen.add(stream.objgen)
            image = picture_of(stream)
            if image is None or min(image.size) < 16:
                continue
            found += 1
            stem = f"{source.stem} picture {found:03d}"
            if image.mode in ("RGBA", "LA"):
                image.save(out_path(ctx, stem, "png"), "PNG", optimize=True)
            else:
                image.convert("RGB").save(out_path(ctx, stem, "jpg"), "JPEG", quality=92)
    if not found:
        raise ToolError(f"{source.name} has no pictures inside its pages. Choose “Every page as a picture” instead.")


def page_pictures(page, depth=0, resources=None):
    resources = resources if resources is not None else page.obj.get("/Resources")
    if resources is None or depth > 4:
        return
    for item in (resources.get("/XObject") or {}).values():
        if item.get("/Subtype") == pikepdf.Name.Image:
            yield item
        elif item.get("/Subtype") == pikepdf.Name.Form and "/Resources" in item:
            yield from page_pictures(page, depth + 1, item.Resources)


def picture_of(stream):
    """A picture from a PDF as a Pillow image, its transparency put back."""
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        if stream.get("/ImageMask"):
            return None
        image = pikepdf.PdfImage(stream).as_pil_image()
        if image.mode in ("CMYK", "P", "I", "I;16", "1"):
            image = image.convert("RGB")
        mask = stream.get("/SMask")
        if mask is not None:
            alpha = pikepdf.PdfImage(mask).as_pil_image().convert("L").resize(image.size)
            if alpha.getextrema() != (255, 255):
                image = image.convert("RGB")
                image.putalpha(alpha)
        return image
    except Exception:
        return None


def images_to_pdf(ctx, sources, options):
    if options.get("separate"):
        for n, source in enumerate(sources):
            ctx.progress(n, len(sources), source.name)
            with pikepdf.new() as pdf:
                add_source(pdf, source, options)
                save_pdf(pdf, out_path(ctx, source.stem, "pdf"))
        return
    with pikepdf.new() as pdf:
        for n, source in enumerate(sources):
            ctx.progress(n, len(sources), f"Picture {n + 1} of {len(sources)}")
            add_source(pdf, source, options)
        save_pdf(pdf, out_path(ctx, options.get("name") or (sources[0].stem if len(sources) == 1 else "pictures"), "pdf"))


def add_source(pdf, source, options):
    """Every frame of a picture file (a scanned TIFF holds many) as a page."""
    data = source.path.read_bytes()
    try:
        frames = getattr(Image.open(io.BytesIO(data)), "n_frames", 1)
    except Exception:
        raise ToolError(f"{source.name} could not be read as an image.")
    if source.ext in ("tif", "tiff") and frames > 1:
        image = Image.open(io.BytesIO(data))
        for frame in range(min(frames, 300)):
            image.seek(frame)
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, "PNG")
            add_image(pdf, buffer.getvalue(), source.name, options)
        return
    add_image(pdf, data, source.name, options)


def scan_to_pdf(ctx, sources, options):
    """Photos of paper: straightened by the phone's own rotation, cleaned up, one page each."""
    with pikepdf.new() as pdf:
        for n, source in enumerate(sources):
            ctx.progress(n, len(sources), f"Page {n + 1} of {len(sources)}")
            image = load_image(source.path.read_bytes(), source.name).convert("RGB")
            if max(image.size) > 2600:
                image.thumbnail((2600, 2600), Image.Resampling.LANCZOS)
            if options.get("trim", True):
                image = trim_paper(image)
            image = clean_scan(image, options["look"])
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=80, optimize=True)
            add_image(pdf, buffer.getvalue(), source.name, {"paper": options["paper"], "orientation": "auto", "margin": 0})
        save_pdf(pdf, out_path(ctx, options.get("name") or "scan", "pdf"))


def trim_paper(image):
    """Cut away a dark table around bright paper. Left alone when there is no clear edge."""
    from PIL import ImageFilter, ImageStat

    small = image.convert("L")
    small.thumbnail((400, 400))
    small = small.filter(ImageFilter.GaussianBlur(3))
    w, h = small.size
    bright = ImageStat.Stat(small.crop((w // 3, h // 3, 2 * w // 3, 2 * h // 3))).median[0]
    edge = sorted(
        list(small.crop((0, 0, w, 2)).getdata()) + list(small.crop((0, h - 2, w, h)).getdata())
        + list(small.crop((0, 0, 2, h)).getdata()) + list(small.crop((w - 2, 0, w, h)).getdata())
    )
    dark = edge[len(edge) // 2]
    if bright - dark < 50:
        return image
    level = (bright + dark) / 2
    found = small.point(lambda v: 255 if v > level else 0).getbbox()
    if not found or (found[2] - found[0]) * (found[3] - found[1]) < 0.25 * w * h:
        return image
    sx, sy = image.width / w, image.height / h
    return image.crop((int(found[0] * sx), int(found[1] * sy), int(found[2] * sx), int(found[3] * sy)))


def clean_scan(image, look):
    from PIL import ImageChops, ImageFilter, ImageOps

    if look == "photo":
        return image
    # Even out the light: divide by a heavily blurred copy, which is the paper's own shade.
    small = image.resize((max(1, image.width // 8), max(1, image.height // 8)))
    shade = small.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(12)).resize(image.size)
    bands = []
    for band, paper in zip(image.split(), shade.split()):
        inverse = ImageChops.invert(paper)
        # dodge: band / (1 - inverse of paper) -> paper becomes white
        bands.append(dodge(band, inverse))
    image = Image.merge("RGB", bands)
    if look == "bw":
        gray = ImageOps.autocontrast(image.convert("L"), cutoff=(2, 5))
        return gray.point(lambda v: 0 if v < 90 else 255 if v > 190 else int((v - 90) * 2.55))
    return ImageOps.autocontrast(image, cutoff=(1, 2))


def dodge(band, inverse):
    from PIL import ImageMath

    if hasattr(ImageMath, "lambda_eval"):
        return ImageMath.lambda_eval(
            lambda a: a["convert"](a["min"](a["a"] * 255 / a["max"](255 - a["b"], 1), 255), "L"), a=band, b=inverse
        )
    return ImageMath.unsafe_eval("convert(min(a*255/max(255-b,1),255),'L')", a=band, b=inverse)


def add_image(pdf, data, name, options):
    image = load_image(data, name)
    raw = Image.open(io.BytesIO(data))
    upright = raw.getexif().get(0x0112, 1) in (0, 1)
    if raw.format == "JPEG" and upright and raw.mode in ("RGB", "L"):
        stream = pikepdf.Stream(pdf, data)  # as it is: saving a JPEG again only loses detail
        stream.Filter = pikepdf.Name.DCTDecode
        mode = raw.mode
    else:
        if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
            base = Image.new("RGB", image.size, "white")
            rgba = image.convert("RGBA")
            base.paste(rgba, mask=rgba.split()[3])
            image = base
        mode = "L" if image.mode in ("L", "1") else "RGB"
        image = image.convert(mode)
        if raw.format in ("JPEG", "WEBP", "MPO"):
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=92)
            stream = pikepdf.Stream(pdf, buffer.getvalue())
            stream.Filter = pikepdf.Name.DCTDecode
        else:
            import zlib

            stream = pikepdf.Stream(pdf, zlib.compress(image.tobytes(), 6))
            stream.Filter = pikepdf.Name.FlateDecode
    stream.Type, stream.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
    stream.Width, stream.Height, stream.BitsPerComponent = image.width, image.height, 8
    stream.ColorSpace = pikepdf.Name.DeviceGray if mode == "L" else pikepdf.Name.DeviceRGB

    margin = float(options.get("margin") or 0) * MM
    paper = options.get("paper") or "a4"
    if paper == "fit":
        w, h = image.width * 72 / 150, image.height * 72 / 150
        limit = max(w, h) / 2000
        if limit > 1:
            w, h = w / limit, h / limit
        page_w, page_h = w + 2 * margin, h + 2 * margin
    else:
        page_w, page_h = PAPER[paper]
        wide = image.width > image.height
        if options.get("orientation") == "landscape" or (options.get("orientation") == "auto" and wide):
            page_w, page_h = page_h, page_w
        room_w, room_h = page_w - 2 * margin, page_h - 2 * margin
        if room_w < 20 or room_h < 20:
            raise ToolError("The margins leave no room for the picture.")
        scale = min(room_w / image.width, room_h / image.height)
        w, h = image.width * scale, image.height * scale
    pdf.add_blank_page(page_size=(page_w, page_h))
    page = pdf.pages[-1]
    ref = page.add_resource(pdf.make_indirect(stream), pikepdf.Name.XObject)
    x, y = (page_w - w) / 2, (page_h - h) / 2
    page.contents_add(f"q {w:.3f} 0 0 {h:.3f} {x:.3f} {y:.3f} cm {ref} Do Q".encode())
