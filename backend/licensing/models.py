"""
Plans, subscriptions and payments: what a school has bought, for which days,
and what it has paid. docs/LICENSING.md has the whole design.

    Plan 1 ──── 1..* PlanPrice              (a price per term: 1, 3, 6, 12 months)
    Plan 0..* ── 0..* Module                 (PlanModule: the facilities in a plan)
    Module 1 ── 0..1 AddonPrice              (a facility's price bought on its own)

    SchoolAdmin 1 ──── 0..* Subscription ──── 0..1 Plan
                              │                         (no plan = a custom
                              │                          arrangement: its
                              │                          add-ons are all it has)
                              ├── 0..* SubscriptionAddon ──── 1 Module
                              └── 0..* SubscriptionPayment

    SchoolAdmin 1 ──── 0..* PlanRequest ──── 1 Plan
                              └── 0..1 Subscription  (the one made from it)

The database holds the rules a mistake must never break, whatever writes the
row -- the API, a shell, a restore:

  · a school's subscriptions in force never overlap (an exclusion constraint
    over the school and the days; plain range types, so no extension is
    needed -- the migration role may not create one);
  · a subscription ends on or after it starts; amounts are never negative and
    a payment is more than nothing;
  · a free trial is of a plan, and free; a school has one trial in force;
  · a school has one open request at a time, and a request is answered exactly
    when its status says so.

What a school HAS -- its facilities -- is still main.SchoolModule: the gates
read only that. A subscription is WHY: licensing.services.entitlements writes
the grants from the subscription in effect (its plan's modules and its add-ons).

Prices are copied onto the subscription when it is made, so a later change of
a plan's price never rewrites what a school agreed to pay.
"""

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import BigIntegerRangeField, DateRangeField, RangeOperators
from django.db.models import (
    CASCADE,
    PROTECT,
    BooleanField,
    CharField,
    CheckConstraint,
    DateField,
    DateTimeField,
    DecimalField,
    F,
    ForeignKey,
    Func,
    Index,
    ManyToManyField,
    Model,
    OneToOneField,
    PositiveIntegerField,
    PositiveSmallIntegerField,
    Q,
    SlugField,
    TextField,
    UniqueConstraint,
    Value,
)

from main.models.BaseModel import BaseModel
from main.models.SchoolAdmin import SchoolAdmin
from main.models.SchoolModule import Module

from .constants import PAYMENT_METHODS, TERMS, TRIAL_MAX_DAYS

MONEY = {"max_digits": 12, "decimal_places": 2}


class Int8Range(Func):
    """int8range(a, b, '[]'): one school as a range, so the exclusion
    constraint compares it with && on GiST's own range operators."""

    function = "int8range"
    output_field = BigIntegerRangeField()


class DateRange(Func):
    function = "daterange"
    output_field = DateRangeField()


class Plan(BaseModel):
    """
    One plan the provider sells: what it includes and how large a school it is
    for. `is_active` False retires it -- it can no longer be chosen, while the
    schools already on it keep it until their subscription ends.
    """

    code = SlugField(max_length=24, unique=True)
    name = CharField(max_length=60, unique=True)
    description = TextField(blank=True, default="")
    # None: no limit. Counted as running students / employed staff.
    max_students = PositiveIntegerField(null=True, blank=True)
    max_staff = PositiveIntegerField(null=True, blank=True)
    # The free trial this plan offers by default, in days; 0 offers none (the
    # superadmin can still give one of any length on a school's page).
    trial_days = PositiveSmallIntegerField(default=0)
    # Shown to schools on their Plan & billing page, to compare and ask for.
    is_public = BooleanField(default=True)
    sort_order = PositiveSmallIntegerField(default=0)
    modules = ManyToManyField(Module, through="PlanModule", related_name="plans")

    class Meta:
        ordering = ("sort_order", "name")
        constraints = [
            CheckConstraint(
                condition=Q(max_students__isnull=True) | Q(max_students__gt=0),
                name="licensing_plan_students_positive",
            ),
            CheckConstraint(
                condition=Q(max_staff__isnull=True) | Q(max_staff__gt=0),
                name="licensing_plan_staff_positive",
            ),
            CheckConstraint(
                condition=Q(trial_days__lte=TRIAL_MAX_DAYS), name="licensing_plan_trial_days"
            ),
        ]

    def __str__(self):
        return self.name


class PlanPrice(Model):
    """What a plan costs for one term. A plan without a price for a term is
    not sold for that term."""

    # no index of its own: the unique (plan, months) index leads with plan
    plan = ForeignKey(Plan, on_delete=CASCADE, related_name="prices", db_index=False)
    months = PositiveSmallIntegerField()
    amount = DecimalField(**MONEY)

    class Meta:
        ordering = ("plan", "months")
        constraints = [
            UniqueConstraint(fields=["plan", "months"], name="licensing_plan_price_once"),
            CheckConstraint(condition=Q(months__in=TERMS), name="licensing_plan_price_term"),
            CheckConstraint(condition=Q(amount__gte=0), name="licensing_plan_price_amount"),
        ]

    def __str__(self):
        return f"{self.plan_id}:{self.months}m"


class PlanModule(Model):
    """A facility a plan includes."""

    plan = ForeignKey(Plan, on_delete=CASCADE, related_name="features", db_index=False)
    # a module in any plan cannot leave the catalog
    module = ForeignKey(Module, on_delete=PROTECT, related_name="in_plans", db_index=False)

    class Meta:
        constraints = [
            UniqueConstraint(fields=["plan", "module"], name="licensing_plan_module_once"),
        ]

    def __str__(self):
        return f"{self.plan_id}:{self.module_id}"


class AddonPrice(Model):
    """What a facility costs a year bought outside a plan. A term's add-on is
    priced pro rata (months / 12). `is_offered` False: not sold on its own."""

    module = OneToOneField(Module, on_delete=PROTECT, primary_key=True, related_name="addon_price")
    yearly_amount = DecimalField(**MONEY)
    is_offered = BooleanField(default=True)

    class Meta:
        constraints = [
            CheckConstraint(condition=Q(yearly_amount__gte=0), name="licensing_addon_price_amount"),
        ]

    def __str__(self):
        return self.module_id


class Subscription(BaseModel):
    """
    One stretch of days a school is licensed for, on one plan (or a custom
    arrangement), at the price agreed. Renewing is a new row that starts the
    day after; the history is the rows. `is_active` False: cancelled -- kept,
    with its reason, never deleted.

    Days are AD dates (the database compares and constrains them); the API
    speaks BS (licensing.services.dates).
    """

    school = ForeignKey(SchoolAdmin, on_delete=CASCADE, related_name="subscriptions", db_index=False)
    # None: a custom arrangement -- the school has its add-ons and nothing else
    plan = ForeignKey(Plan, on_delete=PROTECT, null=True, blank=True, related_name="subscriptions")
    starts_on = DateField()
    ends_on = DateField()  # the last day covered
    # The term it was priced for; None for a trial or a custom length.
    months = PositiveSmallIntegerField(null=True, blank=True)
    is_trial = BooleanField(default=False)
    plan_amount = DecimalField(**MONEY, default=0)
    discount = DecimalField(**MONEY, default=0)
    note = TextField(blank=True, default="")
    cancel_reason = TextField(blank=True, default="")
    modules = ManyToManyField(Module, through="SubscriptionAddon", related_name="+")

    class Meta:
        ordering = ("school", "starts_on")
        indexes = [
            # every licence check: a school's subscriptions, latest first
            Index(fields=["school", "-ends_on"], name="licensing_sub_school_end"),
        ]
        constraints = [
            CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="licensing_sub_dates"),
            CheckConstraint(condition=Q(plan_amount__gte=0), name="licensing_sub_plan_amount"),
            CheckConstraint(condition=Q(discount__gte=0), name="licensing_sub_discount"),
            CheckConstraint(
                condition=Q(months__isnull=True) | Q(months__in=TERMS), name="licensing_sub_term"
            ),
            # a free trial is of a plan, and costs nothing
            CheckConstraint(
                condition=Q(is_trial=False)
                | Q(plan__isnull=False, plan_amount=0, discount=0),
                name="licensing_sub_trial_free",
            ),
            UniqueConstraint(
                fields=["school"],
                condition=Q(is_trial=True, is_active=True),
                name="licensing_sub_one_trial",
            ),
            ExclusionConstraint(
                name="licensing_sub_no_overlap",
                expressions=[
                    (Int8Range(F("school_id"), F("school_id"), Value("[]")), RangeOperators.OVERLAPS),
                    (DateRange(F("starts_on"), F("ends_on"), Value("[]")), RangeOperators.OVERLAPS),
                ],
                condition=Q(is_active=True),
            ),
        ]

    def __str__(self):
        return f"{self.school_id}:{self.plan_id or 'custom'}:{self.starts_on}..{self.ends_on}"


class SubscriptionAddon(Model):
    """A facility bought with a subscription, outside its plan."""

    subscription = ForeignKey(Subscription, on_delete=CASCADE, related_name="addons", db_index=False)
    module = ForeignKey(Module, on_delete=PROTECT, related_name="+", db_index=False)
    amount = DecimalField(**MONEY, default=0)

    class Meta:
        constraints = [
            UniqueConstraint(fields=["subscription", "module"], name="licensing_addon_once"),
            CheckConstraint(condition=Q(amount__gte=0), name="licensing_addon_amount"),
        ]

    def __str__(self):
        return f"{self.subscription_id}:{self.module_id}"


class SubscriptionPayment(BaseModel):
    """Money the school paid the provider towards one subscription.
    `is_active` False: voided (a typo, a bounced cheque), with its reason."""

    # a subscription with payments is never removed under them
    subscription = ForeignKey(Subscription, on_delete=PROTECT, related_name="payments")
    amount = DecimalField(**MONEY)
    paid_on = DateField()
    method = CharField(max_length=16, choices=PAYMENT_METHODS)
    reference = CharField(max_length=60, blank=True, default="")
    note = TextField(blank=True, default="")
    void_reason = TextField(blank=True, default="")

    class Meta:
        ordering = ("subscription", "paid_on", "id")
        constraints = [
            CheckConstraint(condition=Q(amount__gt=0), name="licensing_payment_amount"),
            CheckConstraint(
                condition=Q(method__in=[code for code, _ in PAYMENT_METHODS]),
                name="licensing_payment_method",
            ),
        ]

    def __str__(self):
        return f"{self.subscription_id}:{self.amount}"


class PlanRequest(BaseModel):
    """
    A school asking for a plan: to renew, to move up or down, or to turn a
    free trial into a paid plan. The superadmin answers it by making the
    subscription (DONE, linked to it) or by declining with a reason; the
    school can withdraw it while it is open.
    """

    PENDING, DONE, DECLINED, WITHDRAWN = 1, 2, 3, 4
    STATUS_CHOICES = (
        (PENDING, "Waiting"),
        (DONE, "Done"),
        (DECLINED, "Declined"),
        (WITHDRAWN, "Withdrawn"),
    )

    # no index of its own: the one-open-request index leads with school, and
    # a school's whole list is a handful of rows
    school = ForeignKey(SchoolAdmin, on_delete=CASCADE, related_name="plan_requests", db_index=False)
    plan = ForeignKey(Plan, on_delete=PROTECT, related_name="requests")
    months = PositiveSmallIntegerField()
    message = TextField(blank=True, default="")
    status = PositiveSmallIntegerField(choices=STATUS_CHOICES, default=PENDING)
    answer = TextField(blank=True, default="")
    answered_at = DateTimeField(null=True, blank=True)
    subscription = ForeignKey(
        Subscription, on_delete=PROTECT, null=True, blank=True, related_name="requests"
    )

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            UniqueConstraint(
                fields=["school"], condition=Q(status=1), name="licensing_request_one_open"
            ),
            CheckConstraint(condition=Q(status__in=[1, 2, 3, 4]), name="licensing_request_status"),
            CheckConstraint(condition=Q(months__in=TERMS), name="licensing_request_term"),
            # answered exactly when it is no longer waiting
            CheckConstraint(
                condition=Q(status=1, answered_at__isnull=True)
                | (~Q(status=1) & Q(answered_at__isnull=False)),
                name="licensing_request_answered",
            ),
            # done means a subscription was made from it
            CheckConstraint(
                condition=~Q(status=2) | Q(subscription__isnull=False),
                name="licensing_request_done_has_subscription",
            ),
        ]

    def __str__(self):
        return f"{self.school_id}:{self.plan_id}:{self.status}"
