"""A school with the PDF tools, its sign-ins, and small files to work on."""

import io
import json
import shutil
import tempfile
import time

import pikepdf
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from account.auth.AuthToken import AdminAuthToken, StaffAuthToken
from account.auth.context import users_context
from account.models import StaffAccount
from main.models.FiscalYears import EconomicYear
from main.models.Staff import Staff, StaffRole
from main.test_school_modules import client_for, make_school


def a_pdf(pages=2, text="Hello", **save):
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    for n in range(pages):
        pdf.add_blank_page(page_size=(400, 500))
        page = pdf.pages[-1]
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
        page.Contents = pdf.make_stream(f"BT /F1 18 Tf 40 420 Td ({text} {n + 1}) Tj ET".encode())
    buffer = io.BytesIO()
    pdf.save(buffer, **save)
    return buffer.getvalue()


def a_png(size=(60, 30), colour="#1F44C2"):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, "PNG")
    return buffer.getvalue()


def upload(data, name="file.pdf", kind="application/pdf"):
    return SimpleUploadedFile(name, data, content_type=kind)


class PdfToolsCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.year = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-31")
        cls.school = make_school(cls.year, "pdf-one", pdf_tools=True)
        cls.other = make_school(cls.year, "pdf-two", pdf_tools=True)
        cls.without = make_school(cls.year, "pdf-none")

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="pdf-tools-test-")
        self.private = tempfile.mkdtemp(prefix="pdf-tools-private-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.addCleanup(shutil.rmtree, self.private, True)
        settings = override_settings(PDF_TOOLS_DIR=self.folder, PRIVATE_MEDIA_ROOT=self.private, ANTHROPIC_API_KEY="")
        settings.enable()
        self.addCleanup(settings.disable)
        self.addCleanup(users_context.set, None)
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = client_for(AdminAuthToken.objects.create(user=self.school.account))
        self.outsider = client_for(AdminAuthToken.objects.create(user=self.other.account))

    def staff(self, *permissions, school=None, name="pdf-staff"):
        account = StaffAccount.objects.create(username=name)
        Staff.objects.create(
            role=StaffRole.objects.create(role=f"Office {name}"), first_name="Sita", last_name="Rai", primary_contact="9800000000",
            location="Tulsipur", school=school or self.school, account=account, permissions=list(permissions),
        )
        return client_for(StaffAuthToken.objects.create(user=account))

    def send(self, tool, files, options=None, assets=(), client=None):
        return (client or self.admin).post(
            "/pdf-tools/jobs",
            {"tool": tool, "options": json.dumps(options or {}), "files": files, "assets": list(assets)},
            format="multipart",
        )

    def wait(self, job, client=None, seconds=60):
        until = time.time() + seconds
        while time.time() < until:
            answer = (client or self.admin).get(f"/pdf-tools/jobs/{job}")
            self.assertEqual(answer.status_code, 200, answer.data)
            if answer.data["status"] in ("done", "failed"):
                return answer.data
            time.sleep(0.1)
        self.fail("the job did not finish")

    def run_tool(self, tool, files, options=None, assets=(), client=None):
        answer = self.send(tool, files, options, assets, client)
        self.assertEqual(answer.status_code, 202, answer.data)
        return self.wait(answer.data["job"], client)

    def result(self, job, n=0, client=None):
        answer = (client or self.admin).get(f"/pdf-tools/jobs/{job['job']}/files/{n}")
        self.assertEqual(answer.status_code, 200)
        return b"".join(answer.streaming_content)
