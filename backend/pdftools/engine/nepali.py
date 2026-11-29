"""
Nepali text that copies wrongly.

A PDF stores shapes, and a note of which letters each shape stands for. For
Devanagari many programs write that note badly (the letters of a cluster in the
order they are drawn, or left out), and files typed in Preeti, Kantipur and the
other old fonts hold English letters that only look Nepali. Both copy as
nonsense. So Nepali text is checked; poppler, which reads the corrections some
programs do add, is asked next; and what is still wrong is read off the page
with OCR.
"""

import re
import xml.etree.ElementTree as ET

from .common import find_program, run

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
OLD_FONTS = re.compile(
    r"preeti|kantipur|sagarmatha|himali|himalb|navjeevan|nayanepal|pcsnepali|pcs[-_ ]?nepali|fontasy|aakriti|ganess|shangrila|ananda[-_ ]?akchyar|"
    r"jagahimali|suryodaya|kanchan|sumod|aalekh|devanagarihimal",
    re.I,
)
SIGN = "ऀ-ःऺ-़ा-ॏॕ-ॗॢॣ"
VOWEL_SIGN = "ा-ौ"
WRONG = re.compile(
    rf"(?:^|[\s(\[\"'“‘])[{SIGN}]"  # a sign with no letter to sit on
    rf"|[{VOWEL_SIGN}][{VOWEL_SIGN}]"  # two vowel signs on one letter
    rf"|्[{VOWEL_SIGN}]"  # a vowel sign after a letter cut short
    r"|\(cid:\d+\)|[-�]"
)


def wrong(text):
    return len(WRONG.findall(text))


def is_old_font(name):
    return bool(OLD_FONTS.search(name or ""))


def concerns(text, fonts=()):
    return bool(DEVANAGARI.search(text)) or "(cid:" in text or any(is_old_font(f) for f in fonts)


def poppler_words(path, index, width, height):
    """[(word, x0, top, x1, bottom)] on one page, in points, or None."""
    program = find_program("pdftotext")
    if not program:
        return None
    try:
        code, out, _ = run([program, "-bbox", "-f", index + 1, "-l", index + 1, path, "-"], timeout=30)
        if code:
            return None
        root = ET.fromstring(re.sub(rb"<!DOCTYPE[^>]*>", b"", out))
    except Exception:
        return None
    words = []
    for page in root.iter():
        if not page.tag.endswith("page"):
            continue
        sx, sy = width / float(page.get("width")), height / float(page.get("height"))
        for word in page:
            if word.text:
                words.append((
                    word.text, float(word.get("xMin")) * sx, float(word.get("yMin")) * sy,
                    float(word.get("xMax")) * sx, float(word.get("yMax")) * sy,
                ))
    return words


def inside(words, box):
    """The words whose middle is in `box`, as one line of text."""
    x0, top, x1, bottom = box
    mine = [w for w in words if x0 - 2 <= (w[1] + w[3]) / 2 <= x1 + 2 and top - 1 <= (w[2] + w[4]) / 2 <= bottom + 1]
    if not mine:
        return ""
    rows = []
    for w in sorted(mine, key=lambda w: (w[2] + w[4]) / 2):
        middle = (w[2] + w[4]) / 2
        if rows and abs(rows[-1][0] - middle) < 0.6 * (w[4] - w[2]):
            rows[-1][1].append(w)
        else:
            rows.append((middle, [w]))
    return "\n".join(" ".join(w[0] for w in sorted(row, key=lambda w: w[1])) for _, row in rows)


class Reader:
    """Gives the right text for places on one page."""

    def __init__(self, ctx, path, page, index, renderer):
        self.ctx, self.path, self.index = ctx, path, index
        self.width, self.height = float(page.width), float(page.height)
        # Where the page is cropped the programs count from different corners.
        self.whole = abs(page.bbox[0]) < 1 and abs(page.bbox[1]) < 1
        self.renderer = renderer

    def fix(self, places):
        """`places`: [(box, text, fonts)] -> the texts, right ones where they were wrong."""
        out = [text for _, text, _ in places]
        mine = [n for n, (_, text, fonts) in enumerate(places) if concerns(text, fonts)]
        if not mine or not self.whole:
            return out
        old = {n for n in mine if any(is_old_font(f) for f in places[n][2])}
        words = poppler_words(self.path, self.index, self.width, self.height)
        if words:
            for n in mine:
                better = inside(words, places[n][0])
                if better and n not in old:
                    out[n] = better
        many = sum(len(out[n].split()) for n in mine) or 1
        bad = sum(wrong(out[n]) for n in mine)
        if not old and (bad == 0 or bad / many < 0.01):
            return out
        read = self.by_eye()
        if not read:
            self.ctx.note("Some Nepali text in this file is stored in a way that copies wrongly. Check it against the original.")
            return out
        for n in mine:
            better = inside(read, places[n][0])
            if better:
                out[n] = better
        self.ctx.note("The Nepali text in this file copies wrongly, so it was read off the page with OCR. Check names and numbers.")
        return out

    def by_eye(self):
        from . import ocr

        if self.renderer is None or "nep" not in ocr.languages():
            return None
        image = self.renderer[self.index].render(scale=min(300 / 72, 5200 / max(self.width, self.height))).to_pil()
        found = ocr.words(self.ctx, image, "nep+eng" if "eng" in ocr.languages() else "nep")
        return [(t, x * self.width, y * self.height, (x + w) * self.width, (y + h) * self.height) for t, x, y, w, h in found]
