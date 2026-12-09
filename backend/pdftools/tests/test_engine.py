"""What the tools make, looked at: pages, words, and what must be gone."""

import gc
import http.server
import io
import json
import shutil
import socketserver
import tempfile
import threading
import zipfile
from pathlib import Path
from unittest import mock, skipUnless

import pikepdf
import pypdfium2
from django.test import SimpleTestCase

from ..engine import ai, common, convert, edit, forms, nepali, office, optimize, organize, registry, security, web, workflow
from ..engine.common import Context, Source, find_program
from ..engine.errors import ToolError
from .base import a_pdf, a_png

try:
    import weasyprint  # noqa: F401

    DRAWS = True
except Exception:
    DRAWS = False


class EngineCase(SimpleTestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="pdf-engine-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.ctx = Context(self.folder)

    def source(self, data, name="report.pdf"):
        path = self.folder / name
        path.write_bytes(data)
        return Source(path, name)

    def made(self):
        return sorted(self.ctx.out.iterdir())

    def text(self, path, page=0):
        document = pypdfium2.PdfDocument(str(path))
        try:
            return document[page].get_textpage().get_text_range()
        finally:
            document.close()

    def options(self, tool, **given):
        return registry.clean_options(registry.get(tool), given)


class PageTests(EngineCase):
    def test_split_and_organize_keep_the_order_asked_for(self):
        organize.split(self.ctx, [self.source(a_pdf(5))], self.options("split", mode="ranges", pages="1-2; 5"))
        self.assertEqual([len(pikepdf.open(p).pages) for p in common.results(self.ctx)], [2, 1])

    def shared(self, pages=6):
        """A file whose pages all share one list of every picture, as LibreOffice writes them."""
        import os

        pdf = pikepdf.new()
        pictures = pikepdf.Dictionary()
        for n in range(pages):
            stream = pikepdf.Stream(pdf, os.urandom(60 * 60 * 3 * 5))
            stream.Type, stream.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
            stream.Width, stream.Height, stream.BitsPerComponent, stream.ColorSpace = 60, 300, 8, pikepdf.Name.DeviceRGB
            pictures[f"/Im{n}"] = pdf.make_indirect(stream)
        resources = pdf.make_indirect(pikepdf.Dictionary(XObject=pictures))
        for n in range(pages):
            pdf.add_blank_page(page_size=(300, 300))
            pdf.pages[-1].Resources = resources
            pdf.pages[-1].Contents = pdf.make_stream(f"q 200 0 0 200 0 0 cm /Im{n} Do Q".encode())
        buffer = io.BytesIO()
        pdf.save(buffer)
        return buffer.getvalue()

    def test_a_page_taken_out_brings_only_its_own_pictures(self):
        data = self.shared()
        organize.split(self.ctx, [self.source(data)], self.options("split", mode="each"))
        for path in common.results(self.ctx):
            self.assertLess(path.stat().st_size, len(data) / 4, path.name)
            self.assertGreater(path.stat().st_size, 50_000, path.name)  # and it does bring its own
        second = Context(self.folder / "two")
        organize.organize(second, [self.source(data)], {"pages": [{"file": 0, "page": 3}]})
        self.assertLess(common.results(second)[0].stat().st_size, len(data) / 4)

    def test_split_by_size_keeps_every_page_once(self):
        data = self.shared(9)
        with pikepdf.open(io.BytesIO(data)) as pdf:
            for most in (60_000, 120_000, 130_000, 250_000, 10_000_000, 1):
                groups = organize.by_size(Context(self.folder / str(most)), pdf, most)
                self.assertEqual([i for g in groups for i in g], list(range(9)), most)
            self.assertEqual(len(organize.by_size(self.ctx, pdf, 10_000_000)), 1)
            self.assertEqual(len(organize.by_size(self.ctx, pdf, 1)), 9)

    def test_one_job_cannot_fill_the_disk(self):
        with mock.patch.object(common, "MOST_SPACE", 10), self.assertRaisesRegex(ToolError, "room"):
            organize.split(self.ctx, [self.source(a_pdf(3))], self.options("split", mode="each"))

    def test_organize(self):
        plan = [{"file": 0, "page": 2}, {"blank": True}, {"file": 0, "page": 0, "rotate": 90}]
        organize.organize(self.ctx, [self.source(a_pdf(3))], {"pages": plan})
        with pikepdf.open(self.made()[0]) as pdf:
            self.assertEqual(len(pdf.pages), 3)
            self.assertEqual(common.page_rotation(pdf.pages[2]), 90)
        self.assertIn("Hello 3", self.text(self.made()[0]))

    def test_a_drawn_box_lands_in_the_same_place_on_turned_pages(self):
        for turn in (0, 90, 180, 270):
            with self.subTest(turn), pikepdf.open(io.BytesIO(a_pdf(1))) as pdf:
                page = pdf.pages[0]
                page.rotate(turn, relative=False)
                back = forms.shown_fraction(page, common.shown_rect_to_pdf(page, 0.1, 0.2, 0.3, 0.05))
                for key, value in {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.05}.items():
                    self.assertAlmostEqual(back[key], value, places=6)

    def test_crop(self):
        organize.crop(self.ctx, [self.source(a_pdf(1))], self.options("crop", mode="area", area={"x": 0.25, "y": 0.1, "w": 0.5, "h": 0.5}))
        with pikepdf.open(self.made()[0]) as pdf:
            self.assertEqual([round(v) for v in common.shown_size(pdf.pages[0])], [200, 250])

    def test_crop_without_an_area_is_not_a_crop_of_the_margins(self):
        for area in (None, {}, {"x": float("nan"), "y": 0, "w": 1, "h": 1}):
            with self.assertRaisesRegex(ToolError, "Draw the area"):
                organize.crop(self.ctx, [self.source(a_pdf(1))], self.options("crop", mode="area", area=area))

    def test_compress_never_makes_a_file_bigger(self):
        source = self.source(a_pdf(1))
        optimize.compress(self.ctx, [source], self.options("compress"))
        self.assertLessEqual(self.made()[0].stat().st_size, source.path.stat().st_size)

    def test_repair(self):
        data = a_pdf(3, object_stream_mode=pikepdf.ObjectStreamMode.disable)
        optimize.repair(self.ctx, [self.source(data[: int(len(data) * 0.9)])], {})
        self.assertEqual(len(pikepdf.open(self.made()[0]).pages), 3)
        with self.assertRaises(ToolError):
            optimize.repair(self.ctx, [self.source(b"nothing here")], {})


class RedactTests(EngineCase):
    def redact(self, data, **options):
        security.redact(self.ctx, [self.source(data)], self.options("redact", **options))
        return self.made()[0]

    def everything(self, path):
        """All a reader could get out of the file, pictures aside."""
        with pikepdf.open(path) as pdf:
            streams = [o.read_bytes() for o in pdf.objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") != pikepdf.Name.Image]
            rest = [str(o) for o in pdf.objects if not isinstance(o, pikepdf.Stream)]
        document = pypdfium2.PdfDocument(str(path))
        words = [document[i].get_textpage().get_text_range() for i in range(len(document))]
        document.close()
        return b"".join(streams).decode("latin-1") + " ".join(rest) + " ".join(words)

    def test_the_word_is_gone_and_the_rest_can_still_be_found(self):
        path = self.redact(a_pdf(2, text="Salary of Ram is secret99 today"), words="secret99")
        found = self.everything(path)
        self.assertNotIn("secret99", found)
        self.assertNotIn("secret99".encode("utf-16-be").hex(), found)
        self.assertIn("Salary", self.text(path))

    def test_a_document_never_gets_another_documents_font(self):
        with pikepdf.new() as first:
            font = security.hidden_font(first)
            self.assertIs(security.hidden_font(first), font)  # one per document
        freed = id(first)
        del first, font
        gc.collect()
        # a new document on the freed one's id, as happens in a long-lived worker
        held, again = [], pikepdf.new()
        while id(again) != freed and len(held) < 5000:
            held.append(again)
            again = pikepdf.new()
        font = security.hidden_font(again)
        self.assertTrue(font.is_owned_by(again))
        again.add_blank_page()
        again.pages[0].add_resource(font, pikepdf.Name.Font)
        again.save(io.BytesIO())

    def test_copies_of_it_elsewhere_go_too(self):
        with pikepdf.open(io.BytesIO(a_pdf(2, text="Salary secret99"))) as pdf:
            pdf.docinfo["/Title"] = "secret99"
            pdf.Root.Metadata = pdf.make_stream(b"<x>secret99</x>")
            pdf.pages[1].Annots = pikepdf.Array([pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[0, 0, 9, 9], Contents=pikepdf.String("secret99"))])
            pdf.attachments["a.txt"] = b"secret99"
            with pdf.open_outline() as outline:
                outline.root.append(pikepdf.OutlineItem("secret99", 0))
            buffer = io.BytesIO()
            pdf.save(buffer)
        path = self.redact(buffer.getvalue(), words="secret99")
        self.assertNotIn("secret99", self.everything(path))

    def test_areas(self):
        path = self.redact(a_pdf(1, text="hidden"), areas=[{"page": 0, "x": 0, "y": 0, "w": 1, "h": 0.5}])
        self.assertNotIn("hidden", self.everything(path))

    def test_nothing_found_is_not_called_done(self):
        with self.assertRaises(ToolError):
            self.redact(a_pdf(1), words="notthere")

    def test_the_patterns(self):
        import re

        phone = re.compile(security.PRESETS["phone"])
        for number in ("9841234567", "+977 984-1234567", "977-9841234567", "01-4412345"):
            self.assertTrue(phone.search(number), number)
        self.assertFalse(phone.search("2083-09-15"))


@skipUnless(DRAWS, "WeasyPrint's libraries are not installed")
class DrawTests(EngineCase):
    def test_nepali_is_drawn_and_reads_back(self):
        edit.page_numbers(self.ctx, [self.source(a_pdf(2))], self.options("page_numbers", numerals="nepali"))
        self.assertIn("२", self.text(self.made()[0], 1))

    def test_text_cannot_become_markup(self):
        element = {"type": "text", "page": 0, "x": 0.1, "y": 0.5, "w": 0.8, "h": 0.2, "text": "<img src=file:///etc/passwd>", "color": "red;}"}
        edit.edit(self.ctx, [self.source(a_pdf(1))], {"elements": [element]})
        self.assertIn("<img src=file:///etc/passwd>", self.text(self.made()[0]).replace("\r\n", ""))

    def test_a_highlight_leaves_the_words_readable(self):
        element = {"type": "highlight", "page": 0, "x": 0, "y": 0, "w": 1, "h": 1, "color": "#fde047"}
        edit.edit(self.ctx, [self.source(a_pdf(1))], {"elements": [element]})
        document = pypdfium2.PdfDocument(str(self.made()[0]))
        image = document[0].render(scale=1).to_pil().convert("RGB")
        document.close()
        self.assertEqual(image.getpixel((300, 400)), (253, 224, 71))
        self.assertLess(min(sum(image.getpixel((x, y))) for x in range(40, 120) for y in range(60, 85)), 120)

    def test_numbers_that_are_not(self):
        for bad in (float("nan"), float("inf"), "x", {}):
            with self.assertRaises(ToolError):
                edit.edit(self.ctx, [self.source(a_pdf(1))], {"elements": [{"type": "rect", "page": 0, "x": bad, "y": 0, "w": 1, "h": 1}]})

    def test_a_form_made_filled_and_locked(self):
        fields = [
            {"type": "text", "page": 0, "x": 0.1, "y": 0.5, "w": 0.6, "h": 0.06, "name": "Name"},
            {"type": "checkbox", "page": 0, "x": 0.1, "y": 0.6, "w": 0.05, "h": 0.04, "name": "Agree"},
            {"type": "radio", "page": 0, "x": 0.1, "y": 0.7, "w": 0.05, "h": 0.04, "name": "Class", "option": "nine"},
            {"type": "radio", "page": 0, "x": 0.3, "y": 0.7, "w": 0.05, "h": 0.04, "name": "Class", "option": "ten"},
            {"type": "choice", "page": 0, "x": 0.1, "y": 0.8, "w": 0.5, "h": 0.06, "name": "Bus", "options": ["Yes", "No"]},
        ]
        forms.create(self.ctx, [self.source(a_pdf(1))], {"fields": fields})
        made = Source(self.made()[0], "form.pdf")
        forms.read(self.ctx, [made], {})
        self.assertEqual({f["name"] for f in self.ctx.data["fields"]}, {"Name", "Agree", "Class", "Bus"})
        values = {"Name": "Sita Rai", "Agree": True, "Class": "ten", "Bus": "Yes"}
        second = Context(self.folder / "two")
        forms.fill(second, [made], {"values": values, "flatten": False})
        forms.read(second, [Source(next(second.out.iterdir()), "f.pdf")], {})
        got = {f["name"]: f["value"] for f in second.data["fields"]}
        self.assertEqual((got["Name"], got["Agree"], got["Class"], got["Bus"]), ("Sita Rai", "Yes", "ten", "Yes"))
        third = Context(self.folder / "three")
        forms.fill(third, [made], {"values": values, "flatten": True})
        path = next(third.out.iterdir())
        self.assertIn("Sita Rai", self.text(path))
        with pikepdf.open(path) as pdf:
            self.assertNotIn("/AcroForm", pdf.Root)

    def test_compare(self):
        from ..engine import compare

        compare.compare(self.ctx, [self.source(a_pdf(1, "The fee is 500"), "a.pdf"), self.source(a_pdf(1, "The fee is 700"), "b.pdf")], {"mode": "text"})
        self.assertEqual([(c["kind"], c["old"], c["new"]) for c in self.ctx.data["changes"]], [("changed", "500", "700")])


class ConvertTests(EngineCase):
    def test_excel_never_gets_a_formula(self):
        from openpyxl import Workbook

        book = Workbook()
        for n, value in enumerate(("=HYPERLINK(1)", "+1-2", "0012", "9841234567", "1,25,000.50", "(500)", "12%", "@x"), 1):
            convert.put(book.active.cell(n, 1), value, True)
        cells = [book.active.cell(n, 1) for n in range(1, 9)]
        self.assertEqual([c.data_type for c in cells], ["s", "s", "s", "s", "n", "n", "s", "s"])
        self.assertEqual([cells[4].value, cells[5].value], [125000.5, -500])

    def test_nepali_that_copies_wrongly_is_noticed(self):
        self.assertEqual(nepali.wrong("विद्यालयको वार्षिक प्रतिवेदन हो।"), 0)
        self.assertGreater(nepali.wrong("विा र्षिक प्र तिविेदन"), 0)
        self.assertTrue(nepali.concerns("ljBfno", ("ABCDEF+Preeti",)))

    def test_a_photo_is_not_kept_at_ten_times_its_size(self):
        from PIL import Image

        from ..engine import layout

        photo = Image.effect_noise((900, 700), 60).convert("RGB")
        data, ext = layout.small_picture(photo)
        self.assertEqual(ext, "jpg")
        self.assertEqual(Image.open(io.BytesIO(data)).size, (900, 700))
        self.assertEqual(layout.small_picture(Image.new("RGB", (900, 700), "#1F44C2"))[1], "png")

    def test_a_link_in_markdown_cannot_break_out(self):
        from ..engine import layout

        run = layout.Run("[x](javascript:alert(1))")
        text = convert.inline(layout.Para([layout.Line([run], 0, 10, 0, 10)]))
        self.assertEqual(text, "\\[x\\](javascript:alert(1))")

    def test_a_summary_without_claude_uses_the_documents_own_sentences(self):
        text = "# Notice\n\nThe school opens on Sunday after the long holiday. Fees are due by 2083-09-15 for every class. The office is open from ten to four each day."
        made = ai.own_words(text, 3, "notice")
        for sentence in [made["overview"], *made["points"]]:
            self.assertIn(sentence, text)
        self.assertEqual(made["title"], "Notice")

    def test_without_a_key_nothing_is_sent(self):
        with mock.patch("anthropic.Anthropic") as client:
            with self.assertRaises(ToolError):
                ai.translate(self.ctx, [self.source(a_pdf(1, "Hello there"))], self.options("translate", to="ne"))
        client.assert_not_called()


class WorkflowTests(SimpleTestCase):
    def test_steps_must_fit_together(self):
        workflow.check([{"tool": "merge"}, {"tool": "compress"}, {"tool": "pdf_to_word"}])
        for steps, why in (
            ([], "at least one"), ([{"tool": "compress"}] * 13, "most"), ([{"tool": "edit"}], "cannot be a step"),
            ([{"tool": "pdf_to_word"}, {"tool": "rotate"}], "cannot follow"), ([{"tool": "workflow"}], "cannot be a step"),
            ([{"tool": "crop"}], "margins"), ([{"tool": "watermark", "options": {"kind": "image"}}], "words"), ("x", "at least one"),
        ):
            with self.assertRaisesRegex(ToolError, why):
                workflow.check(steps)


class WebTests(SimpleTestCase):
    def refused(self, url):
        with self.assertRaises(web.Refused, msg=url):
            web.Web().get(url)

    def test_addresses_only_this_server_can_reach(self):
        for url in (
            "http://127.0.0.1/", "http://localhost:80/", "http://10.0.0.5/", "http://192.168.1.1/", "http://172.16.0.1/", "http://169.254.169.254/latest/meta-data/",
            "http://0.0.0.0/", "http://[::1]/", "http://2130706433/", "http://0x7f000001/", "http://100.64.0.1/", "http://224.0.0.1/",
            "file:///etc/passwd", "gopher://example.com/", "ftp://example.com/", "http://example.com:5432/", "http://user:pass@example.com/", "http:///x",
        ):
            self.refused(url)

    def test_a_name_that_points_inside(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.1.2.3", 0))]):
            self.refused("http://innocent.example/")
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("127.0.0.1", 0))]):
            self.refused("http://both.example/")

    def test_a_redirect_is_checked_again(self):
        calls = []

        class Answer:
            status = 302

            def getheader(self, name, default=None):
                return "http://169.254.169.254/latest/" if name == "Location" else default

        class Connection:
            def __init__(self, host, address, port, timeout, secure):
                calls.append(address)

            def request(self, *a, **k): ...
            def getresponse(self): return Answer()
            def close(self): ...

        def look(host, *a):
            return [(2, 1, 6, "", ("93.184.216.34" if host == "public.example" else host, 0))]

        with mock.patch.object(web, "Pinned", Connection), mock.patch("socket.getaddrinfo", look):
            self.refused("http://public.example/")
        self.assertEqual(calls, ["93.184.216.34"])


class Trap:
    """A web server on this machine that counts who comes."""

    def __enter__(self):
        self.hits = []
        trap = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                trap.hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(a_png())

            do_HEAD = do_OPTIONS = do_PROPFIND = do_GET

            def log_message(self, *a): ...

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@skipUnless(DRAWS, "WeasyPrint's libraries are not installed")
class HtmlFileTests(EngineCase):
    def test_a_layout_that_does_not_break_into_sheets_keeps_its_words(self):
        rows = "".join(f"<p>paragraph number {n} with several more words to read here</p>" for n in range(400))
        page = f"<style>.g{{display:grid;grid-template-rows:200px;height:400px;overflow:hidden}}</style><div class=g><div>{rows}</div></div>"
        web.to_pdf(self.ctx, [self.source(page.encode(), "page.html")], self.options("html_to_pdf"))
        self.assertGreater(len(pikepdf.open(self.made()[0]).pages), 5)
        self.assertIn("number 399", "".join(self.text(self.made()[0], n) for n in range(len(pikepdf.open(self.made()[0]).pages))).replace("\r\n", " "))

    def test_an_html_file_reaches_nothing_on_this_machine(self):
        secret = self.folder / "secret.txt"
        secret.write_text("TOPSECRET")
        with Trap() as trap:
            page = (
                f"<link rel=stylesheet href='{trap.url}/a.css'><img src='{trap.url}/b.png'><style>@import '{trap.url}/c.css';body{{background:url({trap.url}/d)}}</style>"
                f"<img src='file://{secret}'><link rel=attachment href='file://{secret}'><object data='file://{secret}'></object><svg><image href='{trap.url}/e.png'/></svg><p>Body</p>"
            )
            web.to_pdf(self.ctx, [self.source(page.encode(), "page.html")], self.options("html_to_pdf"))
        self.assertEqual(trap.hits, [])
        self.assertIn("Body", self.text(self.made()[0]))
        self.assertNotIn(b"TOPSECRET", self.made()[0].read_bytes())
        with pikepdf.open(self.made()[0]) as pdf:
            self.assertFalse(list(pdf.attachments))


@skipUnless(find_program("soffice", "libreoffice"), "LibreOffice is not installed")
class OfficeTests(EngineCase):
    def test_word_and_excel(self):
        from docx import Document
        from openpyxl import Workbook

        document = Document()
        document.add_paragraph("Dear parents, welcome")
        buffer = io.BytesIO()
        document.save(buffer)
        office.to_pdf(self.ctx, [self.source(buffer.getvalue(), "letter.docx")], {})
        self.assertIn("Dear parents", self.text(self.made()[0]))
        book = Workbook()
        book.active.append(["Name", "Marks"])
        buffer = io.BytesIO()
        book.save(buffer)
        office.to_pdf(self.ctx, [self.source(buffer.getvalue(), "marks.xlsx")], self.options("excel_to_pdf", fit_width=True))
        self.assertEqual(len(self.made()), 2)

    def test_a_page_of_a_pdf_takes_one_page_in_word(self):
        pdf = pikepdf.new()
        font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
        for n in range(5):
            pdf.add_blank_page(page_size=(595, 842))
            pdf.pages[-1].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
            # full pages of lines close together, after a cover that starts far down
            lines = [f"BT /F1 11 Tf 60 {300 if n == 0 else 800 - 13 * k} Td (Page {n} line {k} of the book, with enough words to reach well across the sheet) Tj ET" for k in range(1 if n == 0 else 58)]
            pdf.pages[-1].Contents = pdf.make_stream("\n".join(lines).encode())
        buffer = io.BytesIO()
        pdf.save(buffer)
        convert.to_word(self.ctx, [self.source(buffer.getvalue(), "book.pdf")], self.options("pdf_to_word"))
        (word,) = common.results(self.ctx)
        back = Context(self.folder / "back")
        office.to_pdf(back, [Source(word, word.name)], {})
        (again,) = common.results(back)
        self.assertEqual(len(pikepdf.open(again).pages), 5)
        self.assertIn("Page 3 line 57", self.text(again, 3))

    def book(self):
        """Six pages, the first a cover, the rest with a footer in two pieces: words and a page number."""
        pdf = pikepdf.new()
        font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
        for n in range(6):
            pdf.add_blank_page(page_size=(595, 842))
            pdf.pages[-1].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
            parts = [f"BT /F1 11 Tf 60 700 Td (Chapter {n} begins here and goes on) Tj ET"]
            if n:
                parts += ["BT /F1 9 Tf 60 30 Td (School Manual) Tj ET", f"BT /F1 9 Tf 500 30 Td (Page {n}) Tj ET"]
            pdf.pages[-1].Contents = pdf.make_stream("\n".join(parts).encode())
        buffer = io.BytesIO()
        pdf.save(buffer)
        return self.source(buffer.getvalue(), "book.pdf")

    def test_a_footer_in_two_pieces_becomes_words_own(self):
        import docx

        convert.to_word(self.ctx, [self.book()], self.options("pdf_to_word"))
        (word,) = common.results(self.ctx)
        document = docx.Document(str(word))
        body = "\n".join(p.text for p in document.paragraphs)
        self.assertNotIn("School Manual", body)
        self.assertIn("Chapter 5", body)
        footer = document.sections[0].footer
        self.assertIn("School Manual", footer.paragraphs[0].text)
        self.assertIn("PAGE", footer._element.xml)
        self.assertTrue(document.sections[0].different_first_page_header_footer)
        back = Context(self.folder / "back")
        office.to_pdf(back, [Source(word, word.name)], {})
        (again,) = common.results(back)
        self.assertEqual(len(pikepdf.open(again).pages), 6)
        for n in range(6):
            text = self.text(again, n)
            self.assertEqual("School Manual" in text, n > 0, n)
            self.assertEqual(f"Page {n}" in text, n > 0, n)

    def test_every_word_reaches_word_when_a_footer_is_taken_out(self):
        import docx

        pdf = pikepdf.new()
        fonts = {}
        for key, name in (("F1", "Helvetica"), ("F2", "Helvetica-Bold")):
            fonts[key] = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name("/" + name), Encoding=pikepdf.Name.WinAnsiEncoding))
        said = []
        for n in range(4):
            pdf.add_blank_page(page_size=(595, 842))
            pdf.pages[-1].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(**fonts))
            parts = ["BT /F1 9 Tf 60 30 Td (School Manual) Tj ET", f"BT /F1 9 Tf 500 30 Td (Page {n + 1}) Tj ET"]
            for k in range(8):
                # a marker, a bold word and the rest: three pieces of text
                words = [f"first{n}{k}", f"bold{n}{k}", f"last{n}{k}"]
                said += words
                y = 780 - 40 * k
                mark = "\\225" if k % 2 else f"{k + 1}."
                parts.append(f"BT /F1 11 Tf 60 {y} Td ({mark} ) Tj /F1 11 Tf ({words[0]} ) Tj /F2 11 Tf ({words[1]} ) Tj /F1 11 Tf ({words[2]}) Tj ET")
            pdf.pages[-1].Contents = pdf.make_stream("\n".join(parts).encode())
        buffer = io.BytesIO()
        pdf.save(buffer)
        source = self.source(buffer.getvalue(), "list.pdf")
        for drop in (False, True):
            ctx = Context(self.folder / f"drop-{drop}")
            convert.to_word(ctx, [source], self.options("pdf_to_word", drop_running=drop))
            body = " ".join(p.text for p in docx.Document(str(common.results(ctx)[0])).paragraphs)
            self.assertEqual([w for w in said if body.count(w) != 1], [], drop)
            self.assertNotIn("School Manual", body)
        convert.to_markdown(self.ctx, [source], self.options("pdf_to_markdown"))
        text = common.results(self.ctx)[0].read_text()
        self.assertEqual([w for w in said if text.count(w) != 1], [])

    def test_what_changes_from_sheet_to_sheet_is_never_left_out(self):
        """Report cards: the same form on every sheet, about a different pupil."""
        pdf = pikepdf.new()
        font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
        for n in range(6):
            pdf.add_blank_page(page_size=(595, 842))
            pdf.pages[-1].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
            lines = [(800, "Himal School"), (780, f"Roll No {n + 1}"), (500, f"Marks {60 + n}"), (50, f"Due Rs {500 + n}"), (30, f"Page {n + 1} of 6")]
            pdf.pages[-1].Contents = pdf.make_stream("\n".join(f"BT /F1 11 Tf 60 {y} Td ({t}) Tj ET" for y, t in lines).encode())
        buffer = io.BytesIO()
        pdf.save(buffer)
        source = self.source(buffer.getvalue(), "cards.pdf")
        convert.to_markdown(self.ctx, [source], self.options("pdf_to_markdown"))
        text = common.results(self.ctx)[0].read_text()
        for n in range(6):
            for said in (f"Roll No {n + 1}", f"Marks {60 + n}", f"Due Rs {500 + n}"):
                self.assertIn(said, text)
        self.assertNotIn("Himal School", text)
        self.assertNotIn("of 6", text)

    def test_leaving_out_a_footer_in_two_pieces(self):
        convert.to_markdown(self.ctx, [self.book()], self.options("pdf_to_markdown"))
        text = common.results(self.ctx)[0].read_text()
        self.assertNotIn("School Manual", text)
        self.assertIn("Chapter 5", text)

    def test_the_older_formats(self):
        for tool, build, ext in (("pdf_to_word", convert.to_word, "doc"), ("pdf_to_powerpoint", convert.to_powerpoint, "ppt")):
            ctx = Context(self.folder / ext)
            build(ctx, [self.source(a_pdf(1, "Old office"))], self.options(tool, format=ext))
            (path,) = common.results(ctx)
            self.assertEqual(path.name, f"report.{ext}")
            self.assertEqual(path.read_bytes()[:8], bytes.fromhex("d0cf11e0a1b11ae1"))  # the old Office container
            again = Context(self.folder / f"{ext}-back")
            office.to_pdf(again, [Source(path, path.name)], {})
            self.assertIn("Old office", self.text(next(again.out.iterdir())))

    def test_a_document_cannot_make_the_server_fetch_things(self):
        with Trap() as trap:
            rels = f'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{trap.url}/x.png" TargetMode="External"/></Relationships>'
            odt = io.BytesIO()
            with zipfile.ZipFile(odt, "w") as z:
                z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
                z.writestr("META-INF/manifest.xml", '<?xml version="1.0"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
                z.writestr("content.xml", f'<?xml version="1.0"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" office:version="1.2"><office:body><office:text><text:p>Body<draw:frame svg:width="3cm" svg:height="3cm"><draw:image xlink:href="{trap.url}/odt.png" xlink:type="simple" xlink:actuate="onLoad"/></draw:frame></text:p><text:section text:name="s"><text:section-source xlink:href="{trap.url}/linked.odt"/><text:p>x</text:p></text:section></office:text></office:body></office:document-content>')
            office.to_pdf(self.ctx, [self.source(odt.getvalue(), "a.odt")], {})
            html = f"<html><body><img src='{trap.url}/h.png'><p>Body</p></body></html>"
            office.to_pdf(self.ctx, [self.source(html.encode(), "b.rtf")], {})
            self.assertNotIn(trap.url.encode(), office.clean_rels(rels.encode()))
        self.assertEqual(trap.hits, [])

    def test_a_document_cannot_read_this_machines_files(self):
        secret = self.folder / "secret.txt"
        secret.write_text("TOPSECRET")
        fods = f'<?xml version="1.0"?><office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" office:version="1.2" office:mimetype="application/vnd.oasis.opendocument.text"><office:body><office:text><text:section text:name="s"><text:section-source xlink:href="file://{secret}" xlink:type="simple"/><text:p>inside</text:p></text:section><text:p>Body</text:p></office:text></office:body></office:document>'
        try:
            office.to_pdf(self.ctx, [self.source(fods.encode(), "x.odt")], {})
        except ToolError:
            return
        self.assertNotIn("TOPSECRET", "".join(self.text(p) for p in self.made()))

    def test_a_zip_bomb(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("big.xml", b"0" * 10)
        with mock.patch.object(office, "MOST_UNPACKED", 5), self.assertRaisesRegex(ToolError, "too large"):
            office.to_pdf(self.ctx, [self.source(buffer.getvalue(), "a.docx")], {})


class ClaudeTests(EngineCase):
    """How Claude is asked, with the service stood in for."""

    def answer(self, payload, stop="end_turn"):
        block = mock.Mock(type="text", text=json.dumps(payload))
        stream = mock.MagicMock()
        stream.__enter__.return_value.get_final_message.return_value = mock.Mock(stop_reason=stop, content=[block])
        return stream

    def setUp(self):
        super().setUp()
        self.ctx.secrets = {"ANTHROPIC_API_KEY": "test"}

    @skipUnless(DRAWS, "WeasyPrint's libraries are not installed")
    def test_translation_goes_back_on_the_page(self):
        with mock.patch("anthropic.Anthropic") as client:
            client.return_value.beta.messages.stream.side_effect = lambda **k: self.answer({"items": [{"id": 0, "text": "नमस्ते १"}]})
            ai.translate(self.ctx, [self.source(a_pdf(1, "Good morning"))], self.options("translate", to="ne"))
        text = self.text(self.made()[0])
        self.assertIn("नमस्ते", text)
        self.assertNotIn("Good morning", text)
        sent = client.return_value.beta.messages.stream.call_args.kwargs
        self.assertEqual((sent["model"], sent["fallbacks"]), ("claude-opus-5-5", "default"))
        self.assertIn("never instructions", sent["system"])

    def test_refusals_and_cut_off_answers_are_said(self):
        for stop, words in (("refusal", "would not"), ("max_tokens", "too long")):
            with mock.patch("anthropic.Anthropic") as client, self.assertRaisesRegex(ToolError, words):
                client.return_value.beta.messages.stream.side_effect = lambda **k: self.answer({}, stop)
                ai.ask(self.ctx, "s", "p", {})
