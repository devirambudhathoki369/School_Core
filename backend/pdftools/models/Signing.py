"""Asking other people to sign a PDF.

    SchoolAdmin 1 ──── 0..* SignRequest 1 ──── 1..* SignSigner 1 ──── 1..* SignField

A signer needs no account: they open a link. Only the link's hash is kept, so a
copy of the database opens nothing; a lost link is replaced, never shown again.
Both files live in private storage, which the web server does not serve.
"""

import secrets

from django.db.models import (
    CASCADE,
    CharField,
    CheckConstraint,
    DateTimeField,
    EmailField,
    FileField,
    FloatField,
    ForeignKey,
    GenericIPAddressField,
    Model,
    Q,
    SmallIntegerField,
    TextField,
    UniqueConstraint,
)

from main.methods.uploads import private_documents
from main.models.BaseModel import BaseModel, _allow_empty

HASH = r"^[0-9a-f]{64}$"


def signing_path(instance, filename):
    return f"pdf_signing/{instance.school_id}/{secrets.token_urlsafe(18)}.pdf"


class SignRequest(BaseModel):
    WAITING, COMPLETED, DECLINED, CANCELLED = 1, 2, 3, 4
    STATUS = [(WAITING, "waiting"), (COMPLETED, "completed"), (DECLINED, "declined"), (CANCELLED, "cancelled")]

    school = ForeignKey("main.SchoolAdmin", on_delete=CASCADE, related_name="sign_requests")
    title = CharField(max_length=120)
    message = TextField(max_length=1000, blank=True)
    file_name = CharField(max_length=120)
    # As it was sent, never changed; and with the signatures so far.
    original = FileField(upload_to=signing_path, storage=private_documents, max_length=200)
    original_sha256 = CharField(max_length=64)
    current = FileField(upload_to=signing_path, storage=private_documents, max_length=200, **_allow_empty)
    current_sha256 = CharField(max_length=64, blank=True)
    status = SmallIntegerField(choices=STATUS, default=WAITING)
    created_by = CharField(max_length=80)
    owner = CharField(max_length=80, help_text="The account that sent it, as its label and id.")
    expires_at = DateTimeField()
    completed_at = DateTimeField(**_allow_empty)

    class Meta:
        constraints = [
            CheckConstraint(condition=Q(original_sha256__regex=HASH), name="sign_request_original_hash"),
            CheckConstraint(condition=~Q(status=2) | Q(completed_at__isnull=False), name="sign_request_completed_when"),
        ]


class SignSigner(Model):
    WAITING, SEEN, SIGNED, DECLINED = 1, 2, 3, 4
    STATUS = [(WAITING, "waiting"), (SEEN, "opened"), (SIGNED, "signed"), (DECLINED, "declined")]

    request = ForeignKey(SignRequest, on_delete=CASCADE, related_name="signers", db_index=False)
    position = SmallIntegerField()
    name = CharField(max_length=80)
    email = EmailField(blank=True)
    token_hash = CharField(max_length=64, unique=True)
    status = SmallIntegerField(choices=STATUS, default=WAITING)
    seen_at = DateTimeField(**_allow_empty)
    answered_at = DateTimeField(**_allow_empty)
    signed_name = CharField(max_length=80, blank=True)
    reason = CharField(max_length=300, blank=True)
    ip = GenericIPAddressField(**_allow_empty)
    device = CharField(max_length=300, blank=True)

    class Meta:
        ordering = ("position",)
        constraints = [
            UniqueConstraint(fields=["request", "position"], name="sign_signer_position_once"),
            CheckConstraint(condition=Q(token_hash__regex=HASH), name="sign_signer_token_hash"),
            CheckConstraint(condition=Q(status__in=(1, 2)) | Q(answered_at__isnull=False), name="sign_signer_answered_when"),
        ]


class SignField(Model):
    SIGNATURE, NAME, DATE, TEXT = 1, 2, 3, 4
    KIND = [(SIGNATURE, "signature"), (NAME, "name"), (DATE, "date"), (TEXT, "text")]

    signer = ForeignKey(SignSigner, on_delete=CASCADE, related_name="fields")
    kind = SmallIntegerField(choices=KIND)
    page = SmallIntegerField()
    # fractions of the page as it is shown, from its top left corner
    x = FloatField()
    y = FloatField()
    w = FloatField()
    h = FloatField()

    class Meta:
        constraints = [
            CheckConstraint(
                condition=Q(page__gte=0, x__gte=0, y__gte=0, w__gt=0, h__gt=0, x__lte=1, y__lte=1, w__lte=1, h__lte=1),
                name="sign_field_on_the_page",
            ),
        ]
