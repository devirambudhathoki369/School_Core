"""Workflows, phone scans and signing requests."""

import hashlib
import io
import json
from pathlib import Path
from unittest import mock, skipUnless

import pikepdf
import pypdfium2
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from main.models.history_log.HistoryLog import HistoryLog
from main.services.database_backup import write_school_backup

from ..models import PdfWorkflow, SignRequest, SignSigner
from ..services import scans
from .base import PdfToolsCase, a_pdf, a_png, upload
from .test_engine import DRAWS

PLACE = {"kind": "signature", "page": 0, "x": 0.1, "y": 0.7, "w": 0.3, "h": 0.1}


class WorkflowApiTests(PdfToolsCase):
    STEPS = [{"tool": "rotate", "options": {"angle": "180"}}, {"tool": "compress"}]

    def test_save_run_and_delete(self):
        saved = self.admin.post("/pdf-tools/workflows", {"name": "Tidy", "steps": self.STEPS}, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        row = saved.data["workflow"]
        self.assertEqual([s["tool"] for s in row["steps"]], ["rotate", "compress"])
        job = self.run_tool("workflow", [upload(a_pdf())], {"steps": row["steps"]})
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(self.admin.delete(f"/pdf-tools/workflows?id={row['id']}").status_code, 200)
        self.assertEqual(self.admin.get("/pdf-tools/workflows").data["workflows"], [])

    def test_another_school_sees_and_changes_nothing(self):
        row = self.admin.post("/pdf-tools/workflows", {"name": "Tidy", "steps": self.STEPS}, format="json").data["workflow"]
        self.assertEqual(self.outsider.get("/pdf-tools/workflows").data["workflows"], [])
        self.assertEqual(self.outsider.put("/pdf-tools/workflows", {"id": row["id"], "name": "Mine", "steps": self.STEPS}, format="json").status_code, 404)
        self.assertEqual(self.outsider.delete(f"/pdf-tools/workflows?id={row['id']}").status_code, 404)
        self.assertIn(self.outsider.get(f"/pdf-tools/workflows?school={self.school.id}").status_code, (401, 403))

    def test_what_cannot_be_saved(self):
        def save(**body):
            return self.admin.post("/pdf-tools/workflows", {"name": "Tidy", "steps": self.STEPS, **body}, format="json")

        self.assertEqual(save(name="x").status_code, 400)
        self.assertEqual(save(steps=[{"tool": "nope"}]).status_code, 400)
        self.assertIn("password", save(steps=[{"tool": "protect", "options": {"password": "abcd", "again": "abcd"}}]).data["message"])
        self.assertEqual(save().status_code, 200)
        self.assertIn("already", save().data["message"])
        self.assertEqual(PdfWorkflow.objects.count(), 1)

    def test_the_school_export_has_them(self):
        self.admin.post("/pdf-tools/workflows", {"name": "Tidy", "steps": self.STEPS}, format="json")
        buffer = io.BytesIO()
        manifest = write_school_backup(buffer, self.school.id)
        counts = {k.lower(): v for k, v in manifest["record_counts"].items()}
        self.assertEqual(counts["pdftools.pdfworkflow"], 1)
        self.assertEqual(counts["pdftools.pdfworkflowstep"], 2)


class ScanTests(PdfToolsCase):
    def test_a_phone_adds_photos_and_the_computer_picks_them_up(self):
        token = self.admin.post("/pdf-tools/scans").data["token"]
        phone = APIClient()
        self.assertEqual(phone.get(f"/pdf-tools/public/scan/{token}").data["photos"], 0)
        sent = phone.post(f"/pdf-tools/public/scan/{token}", {"photo": upload(a_png(), "p.png", "image/png")}, format="multipart")
        self.assertEqual((sent.status_code, sent.data["photos"]), (200, 1))
        photos = self.admin.get("/pdf-tools/scans", {"token": token}).data["photos"]
        got = self.admin.get(f"/pdf-tools/scans/photos/{photos[0]}", {"token": token})
        self.assertEqual(b"".join(got.streaming_content)[:2], b"\xff\xd8")

    def test_the_link_opens_nothing_else(self):
        token = self.admin.post("/pdf-tools/scans").data["token"]
        self.assertEqual(self.outsider.get("/pdf-tools/scans", {"token": token}).status_code, 404)
        self.assertEqual(APIClient().get("/pdf-tools/public/scan/" + "x" * 32).status_code, 404)
        self.assertEqual(APIClient().get("/pdf-tools/scans", {"token": token}).status_code, 401)
        names = [p.name for p in (Path(self.folder) / "scans").iterdir()]
        self.assertEqual(names, [hashlib.sha256(token.encode()).hexdigest()])

    def test_only_photos(self):
        token = self.admin.post("/pdf-tools/scans").data["token"]
        for data, name in ((b"<html><script>", "a.jpg"), (a_pdf(), "a.jpg"), (b"", "a.jpg")):
            answer = APIClient().post(f"/pdf-tools/public/scan/{token}", {"photo": upload(data, name, "image/jpeg")}, format="multipart")
            self.assertEqual(answer.status_code, 400)

    def test_it_closes(self):
        token = self.admin.post("/pdf-tools/scans").data["token"]
        with mock.patch.object(scans.time, "time", return_value=timezone.now().timestamp() + scans.OPEN_SECONDS + 5):
            self.assertEqual(APIClient().get(f"/pdf-tools/public/scan/{token}").status_code, 404)
        self.admin.delete(f"/pdf-tools/scans?token={token}")
        self.assertEqual(APIClient().get(f"/pdf-tools/public/scan/{token}").status_code, 404)

    def test_a_school_that_loses_the_facility_closes_its_links(self):
        from main.methods.schoolModules import set_school_modules

        token = self.admin.post("/pdf-tools/scans").data["token"]
        set_school_modules(self.school, {"pdf_tools": False})
        self.assertEqual(APIClient().get(f"/pdf-tools/public/scan/{token}").status_code, 404)


@skipUnless(DRAWS, "WeasyPrint's libraries are not installed")
class SigningTests(PdfToolsCase):
    def ask(self, people=None, client=None, **more):
        people = people or [{"name": "Ram Thapa", "email": "ram@example.com", "fields": [PLACE, {**PLACE, "kind": "name", "y": 0.85}]}]
        return (client or self.admin).post(
            "/pdf-tools/sign-requests",
            {"files": [upload(a_pdf(2), "contract.pdf")], "title": "Contract", "signers": json.dumps(people), **more}, format="multipart",
        )

    def token(self, answer, n=0):
        return answer.data["links"][n]["path"].rsplit("/", 1)[1]

    def sign(self, token, **more):
        return APIClient().post(
            f"/pdf-tools/public/sign/{token}", {"name": "Ram Thapa", "agree": "true", "signature": upload(a_png(), "s.png", "image/png"), **more}, format="multipart"
        )

    def test_from_asking_to_signed(self):
        asked = self.ask()
        self.assertEqual(asked.status_code, 201, asked.data)
        token = self.token(asked)
        page = APIClient().get(f"/pdf-tools/public/sign/{token}")
        self.assertEqual((page.data["title"], page.data["me"]["status"], len(page.data["fields"])), ("Contract", "opened", 2))
        self.assertEqual(b"".join(APIClient().get(f"/pdf-tools/public/sign/{token}/file").streaming_content)[:4], b"%PDF")
        signed = self.sign(token)
        self.assertEqual(signed.status_code, 200, signed.data)
        row = SignRequest.objects.get()
        self.assertEqual(row.status, SignRequest.COMPLETED)
        answer = self.admin.get(f"/pdf-tools/sign-requests/{row.id}/signed")
        data = b"".join(answer.streaming_content)
        self.assertEqual(hashlib.sha256(data).hexdigest(), row.current_sha256)
        with pikepdf.open(io.BytesIO(data)) as pdf:
            self.assertEqual(len(pdf.pages), 3)  # and the record of signatures
        document = pypdfium2.PdfDocument(data)
        self.assertIn("Ram Thapa", document[0].get_textpage().get_text_range())
        record = document[2].get_textpage().get_text_range().replace("\r\n", "")
        self.assertIn(row.original_sha256, record)
        document.close()

    def test_the_date_is_nepals(self):
        import datetime

        from ..services import signing

        late = datetime.datetime(2026, 12, 1, 20, 0, tzinfo=datetime.timezone.utc)  # 1:45 the next morning in Kathmandu
        self.assertEqual(signing.when(late), "2026-12-02 01:45 Nepal time")

    def test_signing_twice_or_after_declining(self):
        token = self.token(self.ask())
        self.assertEqual(self.sign(token).status_code, 200)
        self.assertEqual(self.sign(token).status_code, 400)
        other = self.token(self.ask())
        self.assertEqual(APIClient().delete(f"/pdf-tools/public/sign/{other}?reason=no").status_code, 200)
        self.assertEqual(self.sign(other).status_code, 400)
        self.assertEqual(SignRequest.objects.order_by("-id").first().status, SignRequest.DECLINED)

    def test_two_people(self):
        people = [{"name": "Ram Thapa", "fields": [PLACE]}, {"name": "Sita Rai", "fields": [{**PLACE, "x": 0.5}]}]
        asked = self.ask(people)
        self.assertEqual(self.sign(self.token(asked, 0)).status_code, 200)
        self.assertEqual(SignRequest.objects.get().status, SignRequest.WAITING)
        # the second does not see the first's signature before signing
        data = b"".join(APIClient().get(f"/pdf-tools/public/sign/{self.token(asked, 1)}/file").streaming_content)
        self.assertEqual(hashlib.sha256(data).hexdigest(), SignRequest.objects.get().original_sha256)
        self.assertEqual(self.sign(self.token(asked, 1), name="Sita Rai").status_code, 200)
        self.assertEqual(SignRequest.objects.get().status, SignRequest.COMPLETED)

    def test_links(self):
        asked = self.ask()
        token, row = self.token(asked), SignRequest.objects.get()
        self.assertFalse(SignSigner.objects.filter(token_hash=token).exists())
        self.assertFalse(HistoryLog.objects.filter(changes__icontains=token).exists() if hasattr(HistoryLog, "changes") else False)
        fresh = self.admin.put("/pdf-tools/sign-requests", {"id": row.id, "signer": row.signers.get().id}, format="json")
        self.assertEqual(APIClient().get(f"/pdf-tools/public/sign/{token}").status_code, 404)
        self.assertEqual(APIClient().get(f"/pdf-tools/public/sign/{self.token(fresh)}").status_code, 200)
        SignRequest.objects.update(expires_at=timezone.now() - timezone.timedelta(minutes=1))
        self.assertEqual(APIClient().get(f"/pdf-tools/public/sign/{self.token(fresh)}").status_code, 404)
        self.assertEqual(self.sign(self.token(fresh)).status_code, 404)

    def test_cancelled(self):
        token = self.token(self.ask())
        self.assertEqual(self.admin.delete(f"/pdf-tools/sign-requests?id={SignRequest.objects.get().id}").status_code, 200)
        self.assertEqual(APIClient().get(f"/pdf-tools/public/sign/{token}").status_code, 404)

    def test_only_the_sender_sees_it(self):
        self.ask()
        row = SignRequest.objects.get()
        colleague = self.staff(2801)
        for client in (self.outsider, colleague):
            self.assertEqual(client.get("/pdf-tools/sign-requests").data["requests"], [])
            self.assertEqual(client.get(f"/pdf-tools/sign-requests/{row.id}/original").status_code, 404)
            self.assertEqual(client.put("/pdf-tools/sign-requests", {"id": row.id, "signer": row.signers.get().id}, format="json").status_code, 404)
            self.assertEqual(client.delete(f"/pdf-tools/sign-requests?id={row.id}").status_code, 404)

    def test_what_is_refused(self):
        for people in ([], [{"name": "R"}], [{"name": "Ram"}], [{"name": "Ram", "email": "nope", "fields": [PLACE]}], [{"name": "Ram", "fields": [{**PLACE, "page": 9}]}], [{"name": "Ram", "fields": [{**PLACE, "x": "NaN"}]}], [{"name": "Ram", "fields": [PLACE]}] * 11):
            with self.subTest(people=str(people)[:60]):
                answer = self.admin.post("/pdf-tools/sign-requests", {"files": [upload(a_pdf())], "signers": json.dumps(people)}, format="multipart")
                self.assertEqual(answer.status_code, 400, answer.data)
        token = self.token(self.ask())
        self.assertEqual(self.sign(token, agree="false").status_code, 400)
        self.assertEqual(self.sign(token, name="x").status_code, 400)
        self.assertEqual(self.sign(token, signature=upload(b"<svg onload=alert(1)>", "s.png", "image/png")).status_code, 400)
        self.assertEqual(SignSigner.objects.exclude(status=SignSigner.SIGNED).count(), 1)

    def test_a_failure_leaves_the_request_as_it_was(self):
        from ..engine.errors import ToolError

        token = self.token(self.ask())
        with mock.patch("pdftools.services.signing.run_now", side_effect=ToolError("no")):
            self.assertEqual(self.sign(token).status_code, 400)
        self.assertIn(SignSigner.objects.get().status, (SignSigner.WAITING, SignSigner.SEEN))
        self.assertEqual(self.sign(token).status_code, 200)

    @override_settings(EMAIL_HOST="mail.example.com", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", CORS_ALLOWED_ORIGINS=("https://portal.example",))
    def test_email_only_to_our_own_portal(self):
        self.admin.credentials(**{**self.admin._credentials, "HTTP_ORIGIN": "https://portal.example"})
        asked = self.ask()
        self.assertTrue(asked.data["links"][0]["emailed"], asked.data)
        self.assertIn("https://portal.example/sign/", mail.outbox[0].body)
        mail.outbox.clear()
        self.admin.credentials(**{**self.admin._credentials, "HTTP_ORIGIN": "https://evil.example"})
        self.ask()
        self.assertEqual(mail.outbox, [])
