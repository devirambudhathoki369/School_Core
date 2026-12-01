"""Asking others to sign, the sender's side (the signer's is public/SignViews.py)."""

import io

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

from account.throttles import AuthenticatedUserThrottle

from ..engine import registry
from ..engine.errors import ToolError
from ..models import SignRequest, SignSigner
from ..services import engines, signing
from .BaseViews import JobStartThrottle, PdfToolsView, check_files
from .JobViews import send


def origin_of(request):
    """Where the portal is, for a link in an email: an origin the API already trusts, or nothing."""
    origin = (request.headers.get("Origin") or "").rstrip("/")
    return origin if origin in settings.CORS_ALLOWED_ORIGINS else ""


def shown(row):
    return {
        "id": row.id, "title": row.title, "message": row.message, "file_name": row.file_name, "status": signing.label(row),
        "created_by": row.created_by, "created_at": row.created_at, "expires_at": row.expires_at, "completed_at": row.completed_at,
        "signers": [
            {"id": s.id, "name": s.name, "email": s.email, "status": dict(SignSigner.STATUS)[s.status], "answered_at": s.answered_at, "reason": s.reason}
            for s in row.signers.all()
        ],
    }


class SignRequestView(PdfToolsView):
    throttle_classes = (AuthenticatedUserThrottle, JobStartThrottle)

    def rows(self, request):
        """The sender's own. A document sent for signing can be a contract: not everyone's."""
        return SignRequest.objects.filter(
            school_id=self.school_id(request), owner=self.owner(request), is_active=True
        ).prefetch_related("signers")

    def get(self, request):
        return Response({"requests": [shown(r) for r in self.rows(request).order_by("-id")[:100]], "email": bool(settings.EMAIL_HOST)})

    def post(self, request):
        school = self.school_id(request)
        if not school:
            return self.RESPONSE__INVALID_REQUEST
        if engines.missing(registry.get("sign_apply")):
            return self.refuse("This server cannot draw on PDFs yet (Pango is missing).", status.HTTP_503_SERVICE_UNAVAILABLE)
        files = request.FILES.getlist("files")
        check_files(registry.get("sign"), files)
        data = files[0].read()
        # here, not above: a server without the PDF libraries must still start
        import pikepdf

        try:
            with pikepdf.open(io.BytesIO(data)) as pdf:
                pages = len(pdf.pages)
        except pikepdf.PasswordError:
            raise ToolError("This file is locked with a password. Use Unlock PDF first.")
        except Exception:
            raise ToolError("This file could not be read as a PDF. Try Repair PDF on it.")
        title = signing.line(request.data.get("title"), 120) or signing.line(files[0].name, 120)
        message = str(request.data.get("message") or "").replace("\x00", "").strip()[:1000]
        try:
            days = max(1, min(90, int(request.data.get("days") or 14)))
        except (TypeError, ValueError):
            days = 14
        signers = signing.read_signers(self.json_part(request, "signers"), pages)
        row, links = signing.create(
            school, self.owner(request), self.entered_by(request, school), title, message, signing.line(files[0].name, 120), data, signers, days
        )
        return Response({"request": shown(row), "links": self.deliver(request, row, links)}, status=status.HTTP_201_CREATED)

    def deliver(self, request, row, links):
        """Email each link, and hand them to the sender, once: they are not kept."""
        base = origin_of(request)
        out = []
        for signer, token in links:
            sent = signing.email_link(row, signer, f"{base}/sign/{token}" if base else "")
            out.append({"signer": signer.id, "name": signer.name, "email": signer.email, "path": f"/sign/{token}", "emailed": sent})
        return out

    def put(self, request):
        """A new link for one signer; the old one stops working."""
        row = self.rows(request).filter(pk=self.as_record_id(request.data.get("id"))).first()
        signer = row and row.signers.filter(pk=self.as_record_id(request.data.get("signer"))).first()
        if not signer:
            return self.RESPONSE__NOT_FOUND
        if not signing.is_open(row) or signer.status in (SignSigner.SIGNED, SignSigner.DECLINED):
            return self.refuse("This person is no longer waited for.")
        token, signer.token_hash = signing.new_token()
        signer.save(update_fields=["token_hash"])
        return Response({"links": self.deliver(request, row, [(signer, token)])})

    def delete(self, request):
        """Cancel while it waits; delete, files and all, once it is over."""
        row = self.rows(request).filter(pk=self.as_record_id(request.query_params.get("id"))).first()
        if not row:
            return self.RESPONSE__NOT_FOUND
        if signing.is_open(row):
            row.status = SignRequest.CANCELLED
            row.save(update_fields=["status", "updated_at"])
            return Response({"message": "Cancelled. The links no longer work."})
        row.delete()
        return Response({"message": "Deleted."})


class SignRequestFileView(PdfToolsView):
    def get(self, request, pk, which):
        pk = self.as_record_id(pk)
        if which not in ("original", "signed") or pk is None:
            raise FileNotFoundError
        row = SignRequest.objects.filter(
            pk=pk, school_id=self.school_id(request), owner=self.owner(request), is_active=True
        ).first()
        field = row and (row.original if which == "original" else row.current)
        if not field:
            raise FileNotFoundError
        stem = row.file_name.rsplit(".", 1)[0]
        return send(field.path, f"{stem}{' signed' if which == 'signed' else ''}.pdf")
