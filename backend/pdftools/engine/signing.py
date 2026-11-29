"""Putting one signer's marks on a document, and the last page that says who signed."""

from .common import open_pdf, out_path, save_pdf
from .edit import stamp_elements
from .overlay import FONTS, box, esc, html_to_pages


def apply(ctx, sources, options):
    source = sources[0]
    with open_pdf(source) as pdf:
        stamp_elements(ctx, pdf, options["elements"])
        if options.get("certificate"):
            with html_to_pages(certificate(options["certificate"])) as made:
                for page in made.pages:
                    pdf.pages.append(page)
        save_pdf(pdf, out_path(ctx, source.stem, "pdf"))


def certificate(c):
    """A record of the signing, drawn on pages of their own."""
    w, h = 595.276, 841.89
    pages, body, y = [], "", 0

    def line(text, size=9.5, colour="#374151", bold=False, gap=4, left=48):
        nonlocal y, body
        body += box(left, y, w - left - 48, size * 3, esc(text), f"font-size:{size}pt;color:{colour};font-weight:{700 if bold else 400};line-height:1.35")
        rows = max(1, -(-int(len(text) * size * 0.52) // int(w - left - 48)))
        y += rows * size * 1.35 + gap

    def start():
        nonlocal y, body
        body, y = box(0, 0, w, h, "", f"font-family:{FONTS['sans']}"), 48

    start()
    line("Record of signatures", 18, "#142B6F", True, 10)
    line(c["title"], 12, "#111827", True)
    line(f"Sent by {c['sender']} on {c['sent_at']}", gap=3)
    line(f"Completed on {c['completed_at']}", gap=3)
    line(f"Fingerprint of the document as it was sent (SHA-256): {c['sha256']}", 8, "#6b7280", gap=14)
    for signer in c["signers"]:
        if y > h - 150:
            pages.append((w, h, body))
            start()
        body += box(48, y, w - 96, 0.75, "", "background:#d1d5db")
        y += 9
        line(signer["name"], 11, "#111827", True, 3)
        if signer.get("email"):
            line(signer["email"], gap=3)
        line(f"Opened {signer['seen_at']}. Signed {signer['signed_at']}.", gap=3)
        line(f"Signed as “{signer['signed_name']}” from {signer['ip']}", gap=3)
        line(signer["device"], 8, "#6b7280", gap=8)
    pages.append((w, h, body))
    return pages
