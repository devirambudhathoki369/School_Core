"""Sending a PDF to be signed, and taking the signatures."""

import hashlib
import logging
import secrets
import shutil
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from ..engine.errors import ToolError
from ..models import SignField, SignRequest, SignSigner
from .jobs import run_now

logger = logging.getLogger(__name__)
# The schools' own clock: the server keeps UTC, and a date taken from it is
# yesterday's until a quarter to six in the morning.
NEPAL = ZoneInfo("Asia/Kathmandu")
MOST_SIGNERS = 10
MOST_FIELDS = 30
KINDS = {"signature": SignField.SIGNATURE, "name": SignField.NAME, "date": SignField.DATE, "text": SignField.TEXT}
KIND_NAMES = {v: k for k, v in KINDS.items()}


def hashed(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def new_token():
    token = secrets.token_urlsafe(32)
    return token, hashed(token)


def line(value, most):
    return " ".join(str(value or "").split())[:most]


def read_signers(raw, pages):
    """The people to sign and where, checked. `pages`: how many pages the file has."""
    if not isinstance(raw, list) or not raw:
        raise ToolError("Add at least one person to sign.")
    if len(raw) > MOST_SIGNERS:
        raise ToolError(f"At most {MOST_SIGNERS} people can be asked to sign.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise ToolError("The people to sign could not be read.")
        name, email = line(item.get("name"), 80), line(item.get("email"), 254).lower()
        if len(name) < 2:
            raise ToolError("Each person needs a name.")
        if email:
            try:
                validate_email(email)
            except ValidationError:
                raise ToolError(f"{email} is not an email address.")
        fields = []
        for field in item.get("fields") or []:
            try:
                kind, page = KINDS[field["kind"]], int(field["page"])
                x, y, w, h = (round(float(field[k]), 5) for k in ("x", "y", "w", "h"))
            except (KeyError, TypeError, ValueError):
                raise ToolError("A place to sign could not be read.")
            if not (0 <= page < pages and 0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
                raise ToolError("A place to sign is off the page.")
            fields.append({"kind": kind, "page": page, "x": x, "y": y, "w": w, "h": h})
        if len(fields) > MOST_FIELDS:
            raise ToolError(f"{name} has too many places to fill.")
        if not any(f["kind"] == SignField.SIGNATURE for f in fields):
            raise ToolError(f"Place a signature box for {name}.")
        out.append({"name": name, "email": email, "fields": fields})
    return out


@transaction.atomic
def create(school_id, owner, sent_by, title, message, upload_name, data, signers, days):
    request = SignRequest(
        school_id=school_id, owner=owner, created_by=sent_by, title=title, message=message, file_name=upload_name[:120],
        original_sha256=hashlib.sha256(data).hexdigest(), expires_at=timezone.now() + timezone.timedelta(days=days),
    )
    request.original.save("document.pdf", ContentFile(data), save=False)
    request.save()
    links = []
    for n, person in enumerate(signers, 1):
        token, token_hash = new_token()
        signer = SignSigner.objects.create(request=request, position=n, name=person["name"], email=person["email"], token_hash=token_hash)
        SignField.objects.bulk_create(SignField(signer=signer, **f) for f in person["fields"])
        links.append((signer, token))
    return request, links


def email_link(request, signer, link):
    """True when an email was sent. Without an email account the sender passes the link on."""
    if not signer.email or not settings.EMAIL_HOST or not link:
        return False
    body = (
        f"Hello {signer.name},\n\n{sender(request)} asks you to sign “{request.title}”.\n\n"
        + (f"{request.message}\n\n" if request.message else "")
        + f"Read and sign it here:\n{link}\n\nThe link is yours alone: anyone who has it can sign as you. "
        f"It works until {request.expires_at:%d %B %Y}.\n"
    )
    try:
        send_mail(f"Please sign: {request.title}", body, settings.DEFAULT_FROM_EMAIL, [signer.email], fail_silently=False)
        return True
    except Exception:
        logger.exception("signing email failed")
        return False


def find(token, lock=False):
    """The signer a link belongs to, while it can still be used."""
    rows = SignSigner.objects.select_related("request__school").filter(token_hash=hashed(token), request__is_active=True)
    if lock:
        rows = rows.select_for_update(of=("self",))
    signer = rows.first()
    if signer is None:
        raise FileNotFoundError
    return signer


def is_open(request):
    return request.status == SignRequest.WAITING and request.expires_at > timezone.now()


def label(request):
    """A request's state in a word."""
    if request.status == SignRequest.WAITING and not is_open(request):
        return "expired"
    return dict(SignRequest.STATUS)[request.status]


def current_file(request):
    return request.current if request.current else request.original


def read(field):
    with field.open("rb") as handle:
        return handle.read()


class Upload:
    """Bytes as the job service takes files."""

    def __init__(self, name, data):
        self.name, self.data, self.size = name, data, len(data)

    def chunks(self):
        yield self.data


def sign(token, picture, signed_name, answers, ip, device):
    """
    Put this signer's marks on the document. The request's row is locked
    throughout, so two people signing together cannot lose each other's.
    """
    with transaction.atomic():
        signer = find(token)
        request = SignRequest.objects.select_for_update().select_related("school").get(pk=signer.request_id)
        signer = SignSigner.objects.select_for_update().get(pk=signer.pk)
        if not is_open(request):
            raise ToolError("This document is no longer waiting to be signed.")
        if signer.status in (SignSigner.SIGNED, SignSigner.DECLINED):
            raise ToolError("You have already answered.")
        now = timezone.now()
        elements = []
        for n, field in enumerate(signer.fields.order_by("pk")):
            place = {"page": field.page, "x": field.x, "y": field.y, "w": field.w, "h": field.h}
            if field.kind == SignField.SIGNATURE:
                elements.append({**place, "type": "image", "asset": 0})
                continue
            text = {SignField.NAME: signed_name, SignField.DATE: timezone.localtime(now, NEPAL).strftime("%Y-%m-%d")}.get(field.kind)
            if text is None:
                text = line(answers.get(str(field.pk)), 200)
            elements.append({**place, "type": "text", "text": text, "size": 11})
        signer.status, signer.answered_at, signer.signed_name, signer.ip, signer.device = SignSigner.SIGNED, now, signed_name, ip, device[:300]
        signer.seen_at = signer.seen_at or now
        signer.save()
        left = request.signers.exclude(status=SignSigner.SIGNED).exists()
        certificate = None if left else record(request, now)
        folder, status = run_now(
            "sign_apply", {"elements": elements, "certificate": certificate},
            [Upload("document.pdf", read(current_file(request)))], [Upload("signature.png", picture)],
        )
        try:
            data = (folder / "out" / status["files"][0]["name"]).read_bytes()
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        request.current.save("document.pdf", ContentFile(data), save=False)
        request.current_sha256 = hashlib.sha256(data).hexdigest()
        if not left:
            request.status, request.completed_at = SignRequest.COMPLETED, now
        request.save()
    return request


def when(value):
    return timezone.localtime(value, NEPAL).strftime("%Y-%m-%d %H:%M") + " Nepal time" if value else "not recorded"


def sender(request):
    """Who sent it, and from where: an office that signs in as the school is named once."""
    school = request.school.name
    return school if request.created_by in (school, "admin") else f"{request.created_by}, {school}"


def record(request, now):
    return {
        "title": request.title, "sender": sender(request), "sent_at": str(request.created_at),
        "completed_at": when(now), "sha256": request.original_sha256,
        "signers": [
            {"name": s.name, "email": s.email, "seen_at": when(s.seen_at), "signed_at": when(s.answered_at),
             "signed_name": s.signed_name, "ip": s.ip or "an address not recorded", "device": s.device}
            for s in request.signers.all()
        ],
    }


@transaction.atomic
def decline(token, reason, ip, device):
    signer = find(token)
    request = SignRequest.objects.select_for_update().get(pk=signer.request_id)
    signer = SignSigner.objects.select_for_update().get(pk=signer.pk)
    if not is_open(request) or signer.status in (SignSigner.SIGNED, SignSigner.DECLINED):
        raise ToolError("This document is no longer waiting for you.")
    signer.status, signer.answered_at, signer.reason = SignSigner.DECLINED, timezone.now(), line(reason, 300)
    signer.ip, signer.device = ip, device[:300]
    signer.save()
    request.status = SignRequest.DECLINED
    request.save(update_fields=["status", "updated_at"])
