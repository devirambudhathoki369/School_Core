"""Every change to plans, subscriptions, payments and requests goes through
here, so each one is checked the same way whichever screen made it, and the
school's facilities and renew date follow (entitlements.refresh_school)."""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from main.constants.school_modules import LABEL, MODULE_CODES
from main.models.SchoolAdmin import SchoolAdmin

from ..constants import PAYMENT_METHODS, TERM_LABEL, TERMS, TRIAL_MAX_DAYS
from ..models import (
    AddonPrice,
    Plan,
    PlanModule,
    PlanPrice,
    PlanRequest,
    Subscription,
    SubscriptionAddon,
    SubscriptionPayment,
)
from . import dates
from .entitlements import refresh_school

RUPEE = Decimal("1")
PAISA = Decimal("0.01")
MAX_MONEY = Decimal("9999999999.99")


class LicensingError(Exception):
    """A request the rules refuse; `message` is said to the person as it is."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# --------------------------------------------------------------------------
# reading the values a person typed


def money(value, label, allow_zero=True):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise LicensingError(f"{label} must be an amount in rupees.")
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise LicensingError(f"{label} must be an amount in rupees.")
    if not amount.is_finite():
        raise LicensingError(f"{label} must be an amount in rupees.")
    amount = amount.quantize(PAISA, rounding=ROUND_HALF_UP)
    if amount < 0 or (amount == 0 and not allow_zero):
        raise LicensingError(f"{label} must be more than nothing." if not allow_zero else f"{label} cannot be negative.")
    if amount > MAX_MONEY:
        raise LicensingError(f"{label} is too large.")
    return amount


def whole(value, label, low=None, high=None, optional=True):
    if value is None or value == "":
        if optional:
            return None
        raise LicensingError(f"{label} is required.")
    if isinstance(value, bool):
        raise LicensingError(f"{label} must be a whole number.")
    try:
        number = int(str(value).strip())
    except ValueError:
        raise LicensingError(f"{label} must be a whole number.")
    if (low is not None and number < low) or (high is not None and number > high):
        raise LicensingError(f"{label} must be between {low} and {high}.")
    return number


def bs_day(value, label, optional=False):
    if value is None or value == "":
        if optional:
            return None
        raise LicensingError(f"{label} is required.")
    try:
        return dates.to_ad(value)
    except dates.BadDate as error:
        raise LicensingError(f"{label}: {error}")


def term(value, label="Term"):
    months = whole(value, label)
    if months is not None and months not in TERMS:
        raise LicensingError(f"{label} must be one of {', '.join(TERM_LABEL[t] for t in TERMS)}.")
    return months


def text(value, limit=2000):
    return str(value or "").strip()[:limit]


# --------------------------------------------------------------------------
# prices


def plan_price(plan, months):
    if plan is None or months is None:
        return None
    return PlanPrice.objects.filter(plan=plan, months=months).values_list("amount", flat=True).first()


def addon_price(code, months, days):
    """A facility's price for the term: its yearly price pro rata, to the rupee."""
    offer = AddonPrice.objects.filter(module_id=code).first()
    if offer is None:
        return Decimal("0.00")
    share = Decimal(months) / 12 if months else Decimal(days) / 365
    return (offer.yearly_amount * share).quantize(RUPEE, rounding=ROUND_HALF_UP).quantize(PAISA)


# --------------------------------------------------------------------------
# what a subscription is to be


@dataclass
class Terms:
    plan: Plan | None
    starts_on: date
    ends_on: date
    months: int | None
    trial: bool
    plan_amount: Decimal
    discount: Decimal
    addons: dict = field(default_factory=dict)  # code -> amount
    note: str = ""

    @property
    def addons_amount(self):
        return sum(self.addons.values(), Decimal("0.00"))

    @property
    def total(self):
        return self.plan_amount + self.addons_amount - self.discount

    @property
    def days(self):
        return (self.ends_on - self.starts_on).days + 1

    def as_quote(self):
        plan_codes = plan_codes_of(self.plan)
        return {
            "plan": self.plan.id if self.plan else None,
            "plan_name": self.plan.name if self.plan else "Custom",
            "starts_on": dates.to_bs(self.starts_on),
            "ends_on": dates.to_bs(self.ends_on),
            "days": self.days,
            "months": self.months,
            "trial": self.trial,
            "plan_amount": str(self.plan_amount),
            "addons": [
                {"module": code, "name": LABEL.get(code, code), "amount": str(amount)}
                for code, amount in sorted(self.addons.items())
            ],
            "addons_amount": str(self.addons_amount),
            "discount": str(self.discount),
            "total": str(self.total),
            "modules": sorted(plan_codes | set(self.addons)),
        }


def plan_codes_of(plan):
    if plan is None:
        return set()
    return set(PlanModule.objects.filter(plan=plan).values_list("module_id", flat=True))


def build_terms(data, existing=None):
    """Read a subscription's terms from what was sent, filling what was left
    out from the plan's prices. `existing`: the subscription being edited."""
    plan_id = data.get("plan")
    plan = None
    if plan_id not in (None, "", "custom"):
        plan = Plan.objects.filter(pk=whole(plan_id, "Plan")).first()
        if plan is None:
            raise LicensingError("That plan does not exist.")
        same_plan = existing is not None and existing.plan_id == plan.id
        if not plan.is_active and not same_plan:
            raise LicensingError(f"{plan.name} is retired and cannot be chosen.")

    trial = bool(data.get("trial"))
    if data.get("trial") not in (None, True, False):
        raise LicensingError("Say true or false for a free trial.")
    starts_on = bs_day(data.get("starts_on"), "Start date", optional=True) or dates.today()
    explicit_end = bs_day(data.get("ends_on"), "End date", optional=True)
    note = text(data.get("note"))

    months = None
    if trial:
        if plan is None:
            raise LicensingError("A free trial is of a plan: choose one.")
        days = whole(data.get("trial_days"), "Trial length", 1, TRIAL_MAX_DAYS)
        if days is None and explicit_end is None:
            days = plan.trial_days or None
            if days is None:
                raise LicensingError(f"{plan.name} has no trial length set: give the number of days.")
        ends_on = explicit_end or dates.trial_end(starts_on, days)
        if (ends_on - starts_on).days + 1 > TRIAL_MAX_DAYS:
            raise LicensingError(f"A free trial is at most {TRIAL_MAX_DAYS} days.")
    else:
        months = term(data.get("months"))
        if explicit_end is not None:
            ends_on = explicit_end
        elif months is not None:
            try:
                ends_on = dates.term_end(starts_on, months)
            except dates.BadDate as error:
                raise LicensingError(str(error))
        else:
            raise LicensingError("Choose a term, or give the end date.")
    if ends_on < starts_on:
        raise LicensingError("The end date is before the start date.")

    # facilities on top of the plan
    plan_codes = plan_codes_of(plan)
    addons = {}
    for item in data.get("addons") or []:
        if isinstance(item, str):
            code, amount = item, None
        elif isinstance(item, dict):
            code, amount = item.get("module"), item.get("amount")
        else:
            raise LicensingError("Add-ons are a list of facilities.")
        if code not in MODULE_CODES:
            raise LicensingError(f"There is no facility {code!r}.")
        if code in plan_codes:
            raise LicensingError(f"{LABEL[code]} is already in {plan.name}.")
        if code in addons:
            raise LicensingError(f"{LABEL[code]} is listed twice.")
        days = (ends_on - starts_on).days + 1
        if trial:
            addons[code] = Decimal("0.00")
        else:
            given = money(amount, f"{LABEL[code]}'s price")
            addons[code] = given if given is not None else addon_price(code, months, days)

    if trial:
        plan_amount = discount = Decimal("0.00")
    else:
        plan_amount = money(data.get("plan_amount"), "The plan's price")
        if plan_amount is None:
            price = plan_price(plan, months)
            if plan is not None and price is None:
                if months is None:
                    raise LicensingError("A custom length has no list price: give the plan's price.")
                raise LicensingError(f"{plan.name} has no price for {TERM_LABEL[months]}: give one.")
            plan_amount = price if price is not None else Decimal("0.00")
        discount = money(data.get("discount"), "The discount") or Decimal("0.00")

    terms = Terms(
        plan=plan, starts_on=starts_on, ends_on=ends_on, months=months, trial=trial,
        plan_amount=plan_amount, discount=discount, addons=addons, note=note,
    )
    if terms.discount > terms.plan_amount + terms.addons_amount:
        raise LicensingError("The discount is more than the price.")
    return terms


# --------------------------------------------------------------------------
# subscriptions


def _lock_school(school_id):
    """One change to a school's subscriptions at a time."""
    school = SchoolAdmin.objects.select_for_update().filter(pk=school_id).first()
    if school is None:
        raise LicensingError("That school does not exist.", status=404)
    return school


def _check_fits(school_id, terms, exclude_id=None):
    others = Subscription.objects.filter(school_id=school_id, is_active=True)
    if exclude_id:
        others = others.exclude(pk=exclude_id)
    clash = (
        others.filter(starts_on__lte=terms.ends_on, ends_on__gte=terms.starts_on)
        .select_related("plan")
        .first()
    )
    if clash:
        raise LicensingError(
            f"These days overlap {clash.plan.name if clash.plan else 'a custom subscription'} "
            f"({dates.to_bs(clash.starts_on)} to {dates.to_bs(clash.ends_on)}). "
            "Start the new one the day after it ends, or change that one first.",
            status=409,
        )
    if terms.trial:
        had = others.filter(is_trial=True).select_related("plan").first()
        if had:
            raise LicensingError(
                f"This school has had its free trial ({had.plan.name if had.plan else ''}, "
                f"{dates.to_bs(had.starts_on)} to {dates.to_bs(had.ends_on)}). "
                "Edit that trial to lengthen it, or give a paid or custom subscription.",
                status=409,
            )


def _write_addons(subscription, addons):
    SubscriptionAddon.objects.filter(subscription=subscription).exclude(module_id__in=list(addons)).delete()
    for code, amount in addons.items():
        SubscriptionAddon.objects.update_or_create(
            subscription=subscription, module_id=code, defaults={"amount": amount}
        )


def _saved(save):
    """Run a write; a rule the database caught (a race past the checks above)
    comes back as the same kind of refusal."""
    try:
        return save()
    except IntegrityError as error:
        text_ = str(error)
        if "licensing_sub_no_overlap" in text_:
            raise LicensingError("These days overlap another subscription of this school.", status=409)
        if "licensing_sub_one_trial" in text_:
            raise LicensingError("This school has had its free trial.", status=409)
        if "licensing_request_one_open" in text_:
            raise LicensingError("There is already a request waiting.", status=409)
        raise


@transaction.atomic
def create_subscription(school_id, terms, request=None):
    _lock_school(school_id)
    _check_fits(school_id, terms)
    if request is not None:
        request = PlanRequest.objects.select_for_update().get(pk=request.pk)
        if request.school_id != int(school_id) or request.status != PlanRequest.PENDING:
            raise LicensingError("That request is no longer waiting.", status=409)

    def save():
        with transaction.atomic():
            sub = Subscription.objects.create(
                school_id=school_id, plan=terms.plan, starts_on=terms.starts_on, ends_on=terms.ends_on,
                months=terms.months, is_trial=terms.trial, plan_amount=terms.plan_amount,
                discount=terms.discount, note=terms.note,
            )
            _write_addons(sub, terms.addons)
            return sub

    sub = _saved(save)
    if request is not None:
        request.status = PlanRequest.DONE
        request.subscription = sub
        request.answered_at = timezone.now()
        request.save(update_fields=["status", "subscription", "answered_at", "updated_at"])
    refresh_school(school_id)
    return sub


@transaction.atomic
def update_subscription(subscription_id, terms):
    sub = Subscription.objects.filter(pk=subscription_id).first()
    if sub is None:
        raise LicensingError("That subscription does not exist.", status=404)
    _lock_school(sub.school_id)
    sub = Subscription.objects.select_for_update().get(pk=subscription_id)
    if not sub.is_active:
        raise LicensingError("A cancelled subscription cannot be changed.", status=409)
    if terms.trial and paid_of(sub) > 0:
        raise LicensingError("It has payments, so it cannot become a free trial.", status=409)
    if terms.total < paid_of(sub):
        raise LicensingError("Its price would be less than what has been paid. Void a payment first.", status=409)
    _check_fits(sub.school_id, terms, exclude_id=sub.pk)

    def save():
        with transaction.atomic():
            sub.plan = terms.plan
            sub.starts_on, sub.ends_on, sub.months = terms.starts_on, terms.ends_on, terms.months
            sub.is_trial = terms.trial
            sub.plan_amount, sub.discount, sub.note = terms.plan_amount, terms.discount, terms.note
            sub.save()
            _write_addons(sub, terms.addons)
            return sub

    _saved(save)
    refresh_school(sub.school_id)
    return sub


@transaction.atomic
def cancel_subscription(subscription_id, reason):
    reason = text(reason)
    if not reason:
        raise LicensingError("Say why it is cancelled.")
    sub = Subscription.objects.filter(pk=subscription_id).first()
    if sub is None:
        raise LicensingError("That subscription does not exist.", status=404)
    _lock_school(sub.school_id)
    sub = Subscription.objects.select_for_update().get(pk=subscription_id)
    if not sub.is_active:
        raise LicensingError("It is already cancelled.", status=409)
    if paid_of(sub) > 0:
        raise LicensingError("It has payments. Void them first, or change its dates instead.", status=409)
    sub.is_active = False
    sub.cancel_reason = reason
    sub.save(update_fields=["is_active", "cancel_reason", "updated_at"])
    refresh_school(sub.school_id)
    return sub


# --------------------------------------------------------------------------
# money


def paid_of(subscription):
    return SubscriptionPayment.objects.filter(subscription=subscription, is_active=True).aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0.00")


def total_of(subscription):
    addons = SubscriptionAddon.objects.filter(subscription=subscription).aggregate(total=Sum("amount"))["total"]
    return subscription.plan_amount + (addons or Decimal("0.00")) - subscription.discount


@transaction.atomic
def record_payment(subscription_id, data):
    sub = Subscription.objects.select_for_update().filter(pk=subscription_id).first()
    if sub is None:
        raise LicensingError("That subscription does not exist.", status=404)
    if not sub.is_active:
        raise LicensingError("It is cancelled: a payment cannot go to it.", status=409)
    if sub.is_trial:
        raise LicensingError("A free trial has nothing to pay.", status=409)
    amount = money(data.get("amount"), "The amount", allow_zero=False)
    if amount is None:
        raise LicensingError("The amount is required.")
    balance = total_of(sub) - paid_of(sub)
    if amount > balance:
        raise LicensingError(f"That is more than the Rs. {balance:,.2f} still to pay on it.", status=409)
    method = data.get("method") or "cash"
    if method not in dict(PAYMENT_METHODS):
        raise LicensingError("Choose how it was paid.")
    paid_on = bs_day(data.get("paid_on"), "Payment date", optional=True) or dates.today()
    if paid_on > dates.today():
        raise LicensingError("The payment date is in the future.")
    return SubscriptionPayment.objects.create(
        subscription=sub, amount=amount, paid_on=paid_on, method=method,
        reference=text(data.get("reference"), 60), note=text(data.get("note")),
    )


@transaction.atomic
def void_payment(payment_id, reason):
    reason = text(reason)
    if not reason:
        raise LicensingError("Say why the payment is voided.")
    payment = SubscriptionPayment.objects.select_for_update().filter(pk=payment_id).first()
    if payment is None:
        raise LicensingError("That payment does not exist.", status=404)
    if not payment.is_active:
        raise LicensingError("It is already voided.", status=409)
    payment.is_active = False
    payment.void_reason = reason
    payment.save(update_fields=["is_active", "void_reason", "updated_at"])
    return payment


# --------------------------------------------------------------------------
# requests from schools


@transaction.atomic
def open_request(school_id, data):
    plan = Plan.objects.filter(pk=whole(data.get("plan"), "Plan", optional=False)).first()
    if plan is None or not plan.is_active or not plan.is_public:
        raise LicensingError("Choose one of the plans on offer.")
    months = term(data.get("months"))
    if months is None:
        raise LicensingError("Choose a term.")
    if not PlanPrice.objects.filter(plan=plan, months=months).exists():
        raise LicensingError(f"{plan.name} is not sold for {TERM_LABEL[months]}.")
    _lock_school(school_id)
    if PlanRequest.objects.filter(school_id=school_id, status=PlanRequest.PENDING).exists():
        raise LicensingError("You already have a request waiting. Withdraw it to ask for another.", status=409)
    return _saved(lambda: PlanRequest.objects.create(
        school_id=school_id, plan=plan, months=months, message=text(data.get("message"), 1000),
    ))


@transaction.atomic
def close_request(request_id, status, answer="", school_id=None):
    """Decline (the superadmin) or withdraw (the school, `school_id` its own)."""
    rows = PlanRequest.objects.select_for_update().filter(pk=request_id)
    if school_id is not None:
        rows = rows.filter(school_id=school_id)
    req = rows.first()
    if req is None:
        raise LicensingError("That request does not exist.", status=404)
    if req.status != PlanRequest.PENDING:
        raise LicensingError("That request has already been answered.", status=409)
    answer = text(answer, 1000)
    if status == PlanRequest.DECLINED and not answer:
        raise LicensingError("Say why it is declined: the school reads it.")
    req.status, req.answer, req.answered_at = status, answer, timezone.now()
    req.save(update_fields=["status", "answer", "answered_at", "updated_at"])
    return req


# --------------------------------------------------------------------------
# plans


@transaction.atomic
def save_plan(plan_id, data):
    plan = None
    if plan_id:
        plan = Plan.objects.select_for_update().filter(pk=plan_id).first()
        if plan is None:
            raise LicensingError("That plan does not exist.", status=404)
    name = text(data.get("name"), 60)
    code = text(data.get("code"), 24).lower()
    if not name:
        raise LicensingError("The plan needs a name.")
    if not code or not all(ch.isalnum() or ch in "-_" for ch in code):
        raise LicensingError("The code is letters, digits, - and _ only.")
    clash = Plan.objects.filter(Q(name__iexact=name) | Q(code=code))
    if plan is not None:
        clash = clash.exclude(pk=plan.pk)
    if clash.exists():
        raise LicensingError("Another plan has that name or code.", status=409)

    fields = {
        "name": name,
        "code": code,
        "description": text(data.get("description"), 1000),
        "max_students": whole(data.get("max_students"), "Student limit", 1, 1_000_000),
        "max_staff": whole(data.get("max_staff"), "Staff limit", 1, 100_000),
        "trial_days": whole(data.get("trial_days"), "Trial length", 0, TRIAL_MAX_DAYS) or 0,
        "is_public": bool(data.get("is_public", True)),
        "is_active": bool(data.get("is_active", True)),
        "sort_order": whole(data.get("sort_order"), "Order", 0, 999) or 0,
    }
    prices = {}
    for key, value in (data.get("prices") or {}).items():
        months = term(key, "A price's term")
        amount = money(value, f"The price for {TERM_LABEL.get(months, months)}")
        if amount is not None:
            prices[months] = amount
    if not prices:
        raise LicensingError("Give a price for at least one term.")
    modules = data.get("modules") or []
    if not isinstance(modules, list) or any(code_ not in MODULE_CODES for code_ in modules):
        raise LicensingError("The facilities are a list of known ones.")

    if plan is None:
        plan = Plan.objects.create(**fields)
    else:
        for key, value in fields.items():
            setattr(plan, key, value)
        plan.save()
    PlanPrice.objects.filter(plan=plan).exclude(months__in=list(prices)).delete()
    for months, amount in prices.items():
        PlanPrice.objects.update_or_create(plan=plan, months=months, defaults={"amount": amount})
    PlanModule.objects.filter(plan=plan).exclude(module_id__in=modules).delete()
    for code_ in set(modules):
        PlanModule.objects.get_or_create(plan=plan, module_id=code_)
    # every school on it has what it now includes
    for school_id in schools_on(plan):
        refresh_school(school_id)
    return plan


def schools_on(plan):
    return set(
        Subscription.objects.filter(plan=plan, is_active=True).values_list("school_id", flat=True)
    )


@transaction.atomic
def remove_plan(plan_id):
    """Delete a plan nobody ever had; retire one somebody did."""
    plan = Plan.objects.select_for_update().filter(pk=plan_id).first()
    if plan is None:
        raise LicensingError("That plan does not exist.", status=404)
    if Subscription.objects.filter(plan=plan).exists() or PlanRequest.objects.filter(plan=plan).exists():
        plan.is_active = False
        plan.save(update_fields=["is_active", "updated_at"])
        return "retired"
    plan.delete()
    return "deleted"


@transaction.atomic
def save_addon_prices(rows):
    for row in rows or []:
        code_ = row.get("module")
        if code_ not in MODULE_CODES:
            raise LicensingError(f"There is no facility {code_!r}.")
        amount = money(row.get("yearly_amount"), f"{LABEL[code_]}'s yearly price")
        if amount is None:
            AddonPrice.objects.filter(module_id=code_).delete()
            continue
        AddonPrice.objects.update_or_create(
            module_id=code_, defaults={"yearly_amount": amount, "is_offered": bool(row.get("is_offered", True))}
        )
