"""The page a signer's link opens (views/SignViews.py has the sender's side)."""

import io
import json

from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from account.throttles import client_address
from main.methods.schoolModules import school_has_module

from ..engine.errors import ToolError
from ..models import SignRequest, SignSigner
from ..services import signing
from ..views.JobViews import send
from .throttles import PublicLinkThrottle

GONE = {"message": "This link does not open anything. It may have been replaced or cancelled."}


class PublicSignBase(APIView):
    """What a signer's link reaches: their one document, and nothing else."""

    authentication_classes = ()
    permission_classes = ()
    throttle_classes = (PublicLinkThrottle,)
    parser_classes = (JSONParser, MultiPartParser)

    def handle_exception(self, exc):
        if isinstance(exc, ToolError):
            return Response({"message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, FileNotFoundError):
            return Response(GONE, status=status.HTTP_404_NOT_FOUND)
        return super().handle_exception(exc)

    def signer(self, token):
        signer = signing.find(token)
        row = signer.request
        if row.status == SignRequest.CANCELLED or not school_has_module(row.school_id, "pdf_tools", active_school=True):
            raise FileNotFoundError
        # a link that has run out opens nothing more, unless it was signed with
        if row.expires_at <= timezone.now() and signer.status != SignSigner.SIGNED:
            raise FileNotFoundError
        return signer


class PublicSignView(PublicSignBase):
    def get(self, request, token):
        signer = self.signer(token)
        row = signer.request
        if signer.status == SignSigner.WAITING and signing.is_open(row):
            signer.status, signer.seen_at = SignSigner.SEEN, timezone.now()
            signer.save(update_fields=["status", "seen_at"])
        others = [{"name": s.name, "status": dict(SignSigner.STATUS)[s.status]} for s in row.signers.exclude(pk=signer.pk)]
        return Response({
            "title": row.title, "message": row.message, "sender": signing.sender(row), "file_name": row.file_name,
            "status": signing.label(row), "expires_at": row.expires_at, "me": {"name": signer.name, "status": dict(SignSigner.STATUS)[signer.status]}, "others": others,
            "fields": [
                {"id": f.id, "kind": signing.KIND_NAMES[f.kind], "page": f.page, "x": f.x, "y": f.y, "w": f.w, "h": f.h}
                for f in signer.fields.order_by("page", "y", "x")
            ],
        })

    def post(self, request, token):
        self.signer(token)
        name = signing.line(request.data.get("name"), 80)
        if len(name) < 2:
            raise ToolError("Type your full name.")
        if str(request.data.get("agree")).lower() not in ("true", "1"):
            raise ToolError("Tick the box to say you agree to sign.")
        picture = request.FILES.get("signature")
        if picture is None or picture.size > 2 * 1024 * 1024:
            raise ToolError("Draw or type your signature.")
        data = picture.read()
        try:
            image = Image.open(io.BytesIO(data))
            if image.format != "PNG" or image.size[0] * image.size[1] > 12_000_000:
                raise ValueError
            image.load()
        except Exception:
            raise ToolError("The signature could not be read. Draw it again.")
        answers = request.data.get("answers")
        if isinstance(answers, str):
            try:
                answers = json.loads(answers)
            except ValueError:
                answers = {}
        signing.sign(
            token, data, name, answers if isinstance(answers, dict) else {}, client_address(request) or None, request.headers.get("User-Agent", "")
        )
        return Response({"message": "Signed. Thank you."})

    def delete(self, request, token):
        self.signer(token)
        signing.decline(token, request.query_params.get("reason") or "", client_address(request) or None, request.headers.get("User-Agent", ""))
        return Response({"message": "You declined to sign. The sender can see this."})


class PublicSignFileView(PublicSignBase):
    def get(self, request, token):
        signer = self.signer(token)
        row = signer.request
        # Until everyone has signed, a signer sees what they were sent.
        field = row.current if row.status == SignRequest.COMPLETED and row.current else row.original
        return send(field.path, row.file_name if row.file_name.lower().endswith(".pdf") else f"{row.file_name}.pdf")
