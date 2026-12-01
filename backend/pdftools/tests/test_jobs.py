"""Running tools through the API: who may, what is refused, and whose files are whose."""

import io
import json
import os
import signal
import time
from pathlib import Path
from unittest import mock

import pikepdf
from django.test import SimpleTestCase, override_settings

from main.constants.staff_permissions import STAFF_PERMISSIONS

from ..engine import registry
from ..engine.errors import ToolError
from ..services import jobs
from .base import PdfToolsCase, a_pdf, a_png, upload

PDF_TOOLS = 2801


class JobTests(PdfToolsCase):
    def test_merge_from_upload_to_download(self):
        job = self.run_tool("merge", [upload(a_pdf(2), "one.pdf"), upload(a_pdf(3), "two.pdf")])
        self.assertEqual(job["status"], "done", job)
        with pikepdf.open(io.BytesIO(self.result(job))) as pdf:
            self.assertEqual(len(pdf.pages), 5)

    def test_a_result_is_saved_never_opened(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        answer = self.admin.get(f"/pdf-tools/jobs/{job['job']}/files/0")
        self.assertTrue(answer["Content-Disposition"].startswith("attachment"))
        self.assertIn("sandbox", answer["Content-Security-Policy"])
        self.assertIn("no-store", answer["Cache-Control"])
        self.assertEqual(answer["X-Content-Type-Options"], "nosniff")
        b"".join(answer.streaming_content)

    def test_many_results_come_as_a_zip(self):
        job = self.run_tool("split", [upload(a_pdf(3))], {"mode": "each"})
        self.assertEqual(len(job["files"]), 3)
        answer = self.admin.get(f"/pdf-tools/jobs/{job['job']}/files/zip")
        self.assertEqual(b"".join(answer.streaming_content)[:2], b"PK")

    def test_another_school_cannot_see_or_remove_a_job(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        for path in (f"/pdf-tools/jobs/{job['job']}", f"/pdf-tools/jobs/{job['job']}/files/0"):
            self.assertEqual(self.outsider.get(path).status_code, 404)
        self.assertEqual(self.outsider.delete(f"/pdf-tools/jobs/{job['job']}").status_code, 404)
        self.assertEqual(self.outsider.get("/pdf-tools/jobs").data["jobs"], [])

    def test_a_colleague_cannot_see_a_job_either(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        self.assertEqual(self.staff(PDF_TOOLS).get(f"/pdf-tools/jobs/{job['job']}").status_code, 404)

    def test_deleting_removes_the_files(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        folder = Path(self.folder) / "jobs" / job["job"]
        self.assertTrue(folder.is_dir())
        self.assertEqual(self.admin.delete(f"/pdf-tools/jobs/{job['job']}").status_code, 200)
        self.assertFalse(folder.exists())

    def test_files_go_after_an_hour(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        folder = Path(self.folder) / "jobs" / job["job"]
        info = json.loads((folder / "job.json").read_text())
        (folder / "job.json").write_text(json.dumps({**info, "created_at": time.time() - jobs.TTL - 1}))
        self.assertEqual(self.admin.get(f"/pdf-tools/jobs/{job['job']}").status_code, 404)
        jobs.clean()
        self.assertFalse(folder.exists())

    def test_the_uploaded_file_is_gone_once_the_job_is_done(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        self.assertFalse((Path(self.folder) / "jobs" / job["job"] / "in").exists())

    def test_a_password_is_never_written_down(self):
        job = self.run_tool("protect", [upload(a_pdf())], {"password": "correct-horse", "again": "correct-horse"})
        self.assertEqual(job["status"], "done", job)
        for path in (Path(self.folder) / "jobs").rglob("*"):
            if path.is_file():
                self.assertNotIn(b"correct-horse", path.read_bytes(), path)

    def test_the_process_gets_none_of_the_servers_secrets(self):
        with mock.patch.dict(os.environ, {"SECRET_KEY": "s3cret", "POSTGRES_PASSWORD": "p4ss", "ANTHROPIC_API_KEY": "key"}):
            env = jobs.environment(Path(self.folder))
        self.assertFalse({"SECRET_KEY", "POSTGRES_PASSWORD", "ANTHROPIC_API_KEY", "DJANGO_SETTINGS_MODULE"} & set(env))

    def test_a_job_whose_process_dies_is_reported(self):
        folder, info, told = jobs.make("someone", 1, "rotate", {"angle": "90", "which": "all", "pages": ""}, [upload(a_pdf())], [])
        told["slots"], told["workers"] = str(Path(self.folder) / "none"), 0  # nowhere to work: it waits
        process = jobs.launch(folder, info, told)
        self.assertEqual(jobs.state(folder, info)["status"], "queued")
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        self.assertEqual(jobs.state(folder, info)["status"], "failed")

    def test_three_at_a_time(self):
        with mock.patch.object(jobs, "alive", return_value=True), mock.patch.object(jobs, "stop"):
            with mock.patch.object(jobs, "mine", return_value=[(Path("x"), {})] * 3):
                self.assertEqual(self.send("rotate", [upload(a_pdf())], {"angle": "90"}).status_code, 429)

    def test_no_room_on_the_disk(self):
        with mock.patch.object(jobs.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            self.assertEqual(self.send("rotate", [upload(a_pdf())], {"angle": "90"}).status_code, 503)

    def test_one_person_cannot_take_everyones_room(self):
        job = self.run_tool("rotate", [upload(a_pdf())], {"angle": "90"})
        with mock.patch.object(jobs, "MOST_EACH", 10):
            refused = self.send("rotate", [upload(a_pdf())], {"angle": "90"})
            self.assertEqual(refused.status_code, 503)
            self.assertIn("delete some", refused.data["message"])
            self.assertEqual(self.send("rotate", [upload(a_pdf())], {"angle": "90"}, client=self.outsider).status_code, 202)
            self.admin.delete(f"/pdf-tools/jobs/{job['job']}")
            self.assertEqual(self.send("rotate", [upload(a_pdf())], {"angle": "90"}).status_code, 202)

    def test_a_job_that_fails_leaves_nothing(self):
        job = self.run_tool("split", [upload(a_pdf(2))], {"mode": "ranges", "pages": "1; 9"})
        self.assertEqual(job["status"], "failed")
        self.assertFalse((Path(self.folder) / "jobs" / job["job"] / "out").exists())

    def test_starting_is_rate_limited(self):
        with mock.patch("pdftools.views.BaseViews.JobStartThrottle.rate", "2/min"):
            codes = [self.send("rotate", []).status_code for _ in range(3)]
        self.assertEqual(codes, [400, 400, 429])


class RefusalTests(PdfToolsCase):
    def refused(self, *args, **kwargs):
        answer = self.send(*args, **kwargs)
        self.assertEqual(answer.status_code, 400, answer.data)
        return answer.data["message"]

    def test_what_is_not_a_pdf(self):
        self.assertIn("not a PDF", self.refused("rotate", [upload(b"MZ this is a program", "a.pdf")]))
        self.assertIn("not a file", self.refused("rotate", [upload(a_png(), "a.png")]))
        self.assertIn("empty", self.refused("rotate", [upload(b"", "a.pdf")]))
        self.assertIn("Choose a file", self.refused("rotate", []))
        self.assertIn("one file", self.refused("split", [upload(a_pdf()), upload(a_pdf())]))

    def test_too_large(self):
        with override_settings(PDF_TOOLS_MAX_MB=0):
            self.assertIn("at once", self.refused("rotate", [upload(a_pdf())]))

    def test_tools_that_are_not_there(self):
        for tool in ("nope", "", "sign_apply", "../runner", None):
            self.assertIn("no such tool", self.refused(tool or "", [upload(a_pdf())]))

    def test_options_are_checked(self):
        self.assertIn("choices", self.refused("rotate", [upload(a_pdf())], {"angle": "45; rm"}))
        self.assertIn("number", self.refused("page_numbers", [upload(a_pdf())], {"size": "big"}))
        self.assertIn("from 5 to 60", self.refused("page_numbers", [upload(a_pdf())], {"size": 1000}))
        self.assertIn("colour", self.refused("page_numbers", [upload(a_pdf())], {"color": "red;background:url(x)"}))
        self.assertIn("not the same", self.refused("protect", [upload(a_pdf())], {"password": "one1", "again": "two2"}))
        self.assertIn("could not be read", self.refused("rotate", [upload(a_pdf())], ["list"]))

    def test_a_locked_file_says_so(self):
        locked = a_pdf(encryption=pikepdf.Encryption(user="u", owner="o"))
        self.assertIn("Unlock PDF", self.run_tool("rotate", [upload(locked)], {"angle": "90"})["message"])
        opened = self.run_tool("unlock", [upload(locked)], {"password": "u"})
        with pikepdf.open(io.BytesIO(self.result(opened))) as pdf:
            self.assertFalse(pdf.is_encrypted)

    def test_rubbish_inside_a_pdf_fails_politely(self):
        job = self.run_tool("rotate", [upload(b"%PDF-1.7\n" + os.urandom(4000))], {"angle": "90"})
        self.assertEqual(job["status"], "failed")
        self.assertIn("Repair PDF", job["message"])

    def test_a_name_cannot_leave_its_folder(self):
        job = self.run_tool("rotate", [upload(a_pdf(), "..\\..\\etc\\pass<wd>.pdf")], {"angle": "90"})
        self.assertEqual(job["status"], "done", job)
        self.assertNotIn("\\", job["files"][0]["name"])
        self.assertNotIn("<", job["files"][0]["name"])
        for bad in ("0/../job.json", "../job.json", "99", "-1"):
            self.assertEqual(self.admin.get(f"/pdf-tools/jobs/{job['job']}/files/{bad}").status_code, 404)
        self.assertEqual(self.admin.get("/pdf-tools/jobs/" + "0" * 32).status_code, 404)


class AccessTests(PdfToolsCase):
    def test_signed_out(self):
        self.client.logout()
        from rest_framework.test import APIClient

        for path in ("tools", "jobs", "workflows", "scans", "sign-requests"):
            self.assertIn(APIClient().get(f"/pdf-tools/{path}").status_code, (401, 403), path)

    def test_a_school_without_the_facility(self):
        from account.auth.AuthToken import AdminAuthToken
        from main.test_school_modules import client_for

        client = client_for(AdminAuthToken.objects.create(user=self.without.account))
        for path in ("tools", "jobs", "workflows", "scans", "sign-requests"):
            self.assertEqual(client.get(f"/pdf-tools/{path}").status_code, 403, path)

    def test_staff_need_the_permission(self):
        self.assertEqual(self.staff(101, name="pdf-no").get("/pdf-tools/tools").status_code, 403)
        self.assertEqual(self.staff(PDF_TOOLS, name="pdf-yes").get("/pdf-tools/tools").status_code, 200)

    def test_every_view_of_ours_is_listed_for_staff(self):
        for view in ("JobViews.PdfToolListView", "JobViews.PdfJobListView", "JobViews.PdfJobView", "JobViews.PdfJobFileView",
                     "WorkflowViews.PdfWorkflowView", "ScanViews.PdfScanSessionView", "ScanViews.PdfScanPhotoView",
                     "SignViews.SignRequestView", "SignViews.SignRequestFileView"):
            methods = STAFF_PERMISSIONS.get(f"pdftools.views.{view}")
            self.assertTrue(methods, view)
            for method, needed in methods.items():
                self.assertEqual(tuple(needed), (PDF_TOOLS,), (view, method))


class WithoutTheLibrariesTests(SimpleTestCase):
    """A release can reach a server before its libraries do. The rest of the product must not notice."""

    def test_the_site_still_starts_and_says_what_is_missing(self):
        import subprocess
        import sys

        code = (
            "import sys\n"
            "for name in ('pikepdf', 'pypdfium2', 'pdfplumber', 'docx', 'pptx', 'openpyxl', 'weasyprint', 'anthropic', 'fontTools'): sys.modules[name] = None\n"
            "import django; django.setup()\n"
            "from django.urls import get_resolver; get_resolver().url_patterns\n"
            "import pdftools.urls.v1\n"
            "from unittest import mock\n"
            "from pdftools.services import engines\n"
            "from pdftools.engine import registry\n"
            "with mock.patch('subprocess.run', side_effect=OSError): print(engines.missing(registry.get('merge')))\n"
        )
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "DJANGO_SETTINGS_MODULE": os.environ.get("DJANGO_SETTINGS_MODULE", "backend.settings")}, cwd=str(Path(__file__).resolve().parents[2]))
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertIn("PDF libraries", done.stdout)


class RegistryTests(SimpleTestCase):
    def test_every_tool_names_a_function_that_exists(self):
        import importlib

        for spec in registry.TOOLS.values():
            module, function = spec["engine"].split(".")
            self.assertTrue(callable(getattr(importlib.import_module(f"pdftools.engine.{module}"), function)), spec["code"])

    def test_all_thirty_two_boxes(self):
        shown = [t for t in registry.TOOLS.values() if not t.get("hidden")]
        self.assertEqual(len(shown), 31)  # and the workflow builder, a page of its own
        for spec in shown:
            self.assertTrue(spec["title"] and spec["about"] and spec["group"] in dict(registry.GROUPS), spec["code"])

    def test_defaults_are_valid(self):
        for spec in registry.TOOLS.values():
            if spec["code"] in ("protect",):
                continue
            registry.clean_options(spec, {})

    def test_options_never_pass_through_unknown_keys(self):
        self.assertEqual(set(registry.clean_options(registry.get("compress"), {"evil": 1})), {"level", "gray"})

    def test_page_ranges(self):
        from ..engine.common import parse_pages

        self.assertEqual(parse_pages("", 3), [0, 1, 2])
        self.assertEqual(parse_pages("1-2, 4", 5), [0, 1, 3])
        self.assertEqual(parse_pages("3-1", 5), [2, 1, 0])
        self.assertEqual(parse_pages("4-", 5), [3, 4])
        for bad in ("0", "9", "a", "1--2", "-"):
            with self.assertRaises(ToolError):
                parse_pages(bad, 5)
