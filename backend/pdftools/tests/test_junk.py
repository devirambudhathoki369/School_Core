"""Malformed input is the caller's 4xx, never the server's 500."""

import json

from rest_framework.test import APIClient

from .base import PdfToolsCase, a_pdf, upload

JUNK = (None, "", "x", "0", "-1", "9" * 20, "1.5", "nan", "'\"><script>", "../../etc/passwd", "अ" * 3000, [], [1], {}, {"a": 1}, True)
BODIES = (None, [], [1, 2], "text", 5, {"a": {"b": {"c": {"d": 1}}}})


class JunkTests(PdfToolsCase):
    def fine(self, answer, what):
        self.assertLess(answer.status_code, 500, (what, getattr(answer, "data", None)))
        if getattr(answer, "streaming", False):
            b"".join(answer.streaming_content)

    def test_addresses(self):
        for value in ("0", "x", "-1", "9" * 25, "a" * 32, "%2e%2e", "अ", "'", "zip", "original"):
            for path in (
                f"jobs/{value}", f"jobs/{value}/files/{value}", f"jobs/{'0' * 32}/files/{value}", f"scans/photos/{value}?token={value}",
                f"sign-requests/{value}/{value}", f"sign-requests/1/{value}", f"scans?token={value}", f"workflows?id={value}", f"sign-requests?id={value}",
            ):
                self.fine(self.admin.get(f"/pdf-tools/{path}"), path)
                self.fine(self.admin.delete(f"/pdf-tools/{path}"), path)
            for path in (f"public/scan/{value}", f"public/sign/{value}", f"public/sign/{value}/file"):
                for method in ("get", "post", "delete"):
                    self.fine(getattr(APIClient(), method)(f"/pdf-tools/{path}"), path)

    def test_bodies(self):
        for body in BODIES:
            for path in ("jobs", "workflows", "scans", "sign-requests"):
                for method in ("post", "put"):
                    self.fine(getattr(self.admin, method)(f"/pdf-tools/{path}", body, format="json"), (path, body))

    def test_fields(self):
        for value in JUNK:
            self.fine(self.admin.post("/pdf-tools/jobs", {"tool": value, "options": value, "files": value}, format="json"), value)
            self.fine(self.admin.post("/pdf-tools/workflows", {"name": value, "steps": value}, format="json"), value)
            self.fine(self.admin.post("/pdf-tools/workflows", {"name": "Good name", "steps": [value, {"tool": value, "options": value}]}, format="json"), value)
            self.fine(self.admin.put("/pdf-tools/workflows", {"id": value, "name": value, "steps": value}, format="json"), value)
            self.fine(self.admin.put("/pdf-tools/sign-requests", {"id": value, "signer": value}, format="json"), value)
            for signers in (value, [value], [{"name": value, "email": value, "fields": value}], [{"name": "Ram", "fields": [value, {"kind": value, "page": value, "x": value}]}]):
                form = {"files": [upload(a_pdf(1))], "signers": json.dumps(signers), "title": str(value), "days": str(value)}
                self.fine(self.admin.post("/pdf-tools/sign-requests", form, format="multipart"), signers)

    def test_every_tool_with_the_wrong_things(self):
        """Whatever an editor could send: the job fails with words for the person, and the server's log stays clean."""
        from ..engine import registry

        for tool, name in (("organize", "pages"), ("edit", "elements"), ("sign", "elements"), ("redact", "areas"), ("form_fill", "values"), ("form_create", "fields"), ("crop", "area")):
            spec = registry.get(tool)
            for value in (None, "x", [None], [{}], [{"page": "x", "x": {}, "type": []}], {"a": []}, [[]], 5):
                with self.subTest(tool=tool, value=value):
                    answer = self.send(tool, [upload(a_pdf(1))], {name: value})
                    self.fine(answer, value)
                    if answer.status_code == 202:
                        done = self.wait(answer.data["job"])
                        self.assertTrue(done["status"] == "done" or done["message"], done)
                        if done["status"] == "failed":
                            self.assertNotIn("could not be handled", done["message"], (tool, value))
                    elif answer.status_code == 429:
                        from django.core.cache import cache

                        cache.clear()
            self.assertTrue(spec)
