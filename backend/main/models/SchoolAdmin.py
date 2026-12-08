from django.db.models import (
    Model,
    OneToOneField,
    BooleanField,
    CharField,
    ImageField,
    TextField,
    TimeField,
    JSONField,
    ForeignKey,
    CASCADE,
    CheckConstraint,
    Q,
)

#
from customs.NepaliDateField import NepaliDateField

#
from .BaseModel import BaseModel, CustomCharField, CustomEmailField, _allow_empty
from ..constants.ui_theme import UI_THEME_CHOICES, UI_THEME_CLASSIC

MAX_IMAGE_COUNT = 7


class SchoolAdmin(BaseModel):
    name = CustomCharField(min_length=10, max_length=50)
    address = CustomCharField(min_length=2, max_length=50)
    contact = CustomCharField(min_length=10, max_length=10, **_allow_empty)
    telephone = CustomCharField(min_length=6, max_length=10, **_allow_empty)
    estd_date = NepaliDateField()
    pan_no = CustomCharField(min_length=1, max_length=20)  # TODO: fix this size;
    email = CustomEmailField(min_length=12, max_length=50)
    account = OneToOneField("account.AdminAccount", on_delete=CASCADE)
    renew_date = NepaliDateField()
    economic_year = ForeignKey("main.EconomicYear", on_delete=CASCADE, **_allow_empty)
    slogan = CustomCharField(min_length=5, max_length=100, **_allow_empty)
    about_us = TextField(**_allow_empty)
    # [logos]
    logo = ImageField(upload_to="school_logos", **_allow_empty)
    award_logo = ImageField(upload_to="school_logos", **_allow_empty)
    # [signs]
    sign = ImageField(upload_to="school_signs", **_allow_empty)
    exam_coordinator_sign = ImageField(upload_to="school_signs", **_allow_empty)
    # [settings]
    # Which interface theme this school's screens are drawn in, chosen by the
    # superadmin. Defaults to the look every school already has, so an untouched
    # school never changes appearance because this field exists.
    ui_theme = CharField(
        max_length=24, default=UI_THEME_CLASSIC, choices=UI_THEME_CHOICES, blank=True
    )
    preferences = JSONField(default=dict)
    education_levels = JSONField(default=list)
    test_account = BooleanField(default=False)
    uses_sms = BooleanField(default=False)
    # DEPRECATED like uses_hostel below: the mobile app is the `mobile_app`
    # module (main.SchoolModule), usually given by the school's plan. Written
    # alongside the grant for one release; nothing of this release reads it.
    uses_mobile_app = BooleanField(default=False, editable=False)
    # The public code a parent, student or teacher types into the mobile app
    # to find this school (mobile/SPEC.md §2). Set by the superadmin; never
    # the admin's username, which would hand out half of a login.
    app_code = CharField(max_length=8, null=True, blank=True, unique=True)
    # DEPRECATED -- which modules (facilities) a school has lives in one table,
    # main.SchoolModule, and nothing reads these two columns any more. They are
    # kept for ONE release as a mirror, written alongside the table
    # (main/methods/schoolModules.set_school_modules), so code still running
    # from the previous release -- during a deploy, or after a rollback --
    # reads the right answer. The next release drops them.
    uses_hostel = BooleanField(default=False, editable=False)
    uses_extra_billing = BooleanField(default=False, editable=False)
    # When True, the school admin can set attendance in/out times (App > RFID >
    # Time Set) and the in-time acts as a present cutoff: a first device punch
    # after attendance_in_time is NOT marked present (automatic).
    time_set_required = BooleanField(default=False)
    # Clock times (no date). Used only when time_set_required is True.
    attendance_in_time = TimeField(null=True, blank=True)
    attendance_out_time = TimeField(null=True, blank=True)
    foundation = ForeignKey("main.SchoolFoundation", on_delete=CASCADE, **_allow_empty)

    class Meta:
        constraints = [
            CheckConstraint(
                condition=Q(app_code__isnull=True) | Q(app_code__regex=r"^[A-Z0-9]{4,8}$"),
                name="main_schooladmin_app_code_format",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SchoolImage(Model):
    image = ImageField(upload_to="school_images")
    school = ForeignKey("main.SchoolAdmin", on_delete=CASCADE)
