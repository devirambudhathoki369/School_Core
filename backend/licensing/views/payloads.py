"""The shapes the licensing screens read. Dates in BS, money as strings with
two decimals (the browser formats them)."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Sum

from main.constants.school_modules import LABEL, MODULES
from main.methods.nepaliDatetime import toNepaliDate

from ..constants import CORE_FEATURES, GRACE_DAYS, PAYMENT_METHODS, TERM_LABEL, TERMS, TRIAL_MAX_DAYS
from ..models import AddonPrice, Plan, PlanModule, PlanPrice, PlanRequest, Subscription, SubscriptionAddon, SubscriptionPayment
from ..services import dates

ZERO = Decimal("0.00")
METHOD_LABEL = dict(PAYMENT_METHODS)


def plans_payload(plans, with_counts=False):
    plans = list(plans)
    ids = [plan.id for plan in plans]
    prices = defaultdict(dict)
    for row in PlanPrice.objects.filter(plan_id__in=ids):
        prices[row.plan_id][str(row.months)] = str(row.amount)
    modules = defaultdict(list)
    for plan_id, code in PlanModule.objects.filter(plan_id__in=ids).values_list("plan_id", "module_id"):
        modules[plan_id].append(code)
    counts = {}
    if with_counts:
        counts = dict(
            Subscription.objects.filter(plan_id__in=ids, is_active=True)
            .values("plan_id")
            .annotate(n=Count("school_id", distinct=True))
            .values_list("plan_id", "n")
        )
    order = [code for code, *_ in MODULES]
    return [
        {
            "id": plan.id,
            "code": plan.code,
            "name": plan.name,
            "description": plan.description,
            "max_students": plan.max_students,
            "max_staff": plan.max_staff,
            "trial_days": plan.trial_days,
            "is_public": plan.is_public,
            "is_active": plan.is_active,
            "sort_order": plan.sort_order,
            "prices": prices[plan.id],
            "modules": sorted(modules[plan.id], key=order.index),
            **({"schools": counts.get(plan.id, 0)} if with_counts else {}),
        }
        for plan in plans
    ]


def catalog_payload(plans, offered_only=False):
    """Everything a screen needs to show or choose plans and add-ons."""
    offers = {row.module_id: row for row in AddonPrice.objects.all()}
    modules = []
    for code, flag, label, _ in MODULES:
        offer = offers.get(code)
        if offered_only and (offer is None or not offer.is_offered):
            continue
        modules.append({
            "code": code,
            "flag": flag,
            "name": label,
            "yearly_amount": str(offer.yearly_amount) if offer else None,
            "is_offered": bool(offer and offer.is_offered),
        })
    return {
        "plans": plans,
        "modules": modules,
        "terms": [{"months": t, "label": TERM_LABEL[t]} for t in TERMS],
        "core_features": list(CORE_FEATURES),
        "payment_methods": [{"value": v, "name": n} for v, n in PAYMENT_METHODS],
        "grace_days": GRACE_DAYS,
        "trial_max_days": TRIAL_MAX_DAYS,
    }


def subscriptions_payload(subs, today=None, with_payments=True):
    """Each subscription with its add-ons, total, what is paid and its place
    in time (current / upcoming / past / cancelled)."""
    subs = list(subs)
    today = today or dates.today()
    ids = [s.id for s in subs]
    addons = defaultdict(list)
    for row in SubscriptionAddon.objects.filter(subscription_id__in=ids).order_by("module_id"):
        addons[row.subscription_id].append(
            {"module": row.module_id, "name": LABEL.get(row.module_id, row.module_id), "amount": str(row.amount)}
        )
    plan_modules = defaultdict(set)
    for plan_id, code in PlanModule.objects.filter(
        plan_id__in={s.plan_id for s in subs if s.plan_id}
    ).values_list("plan_id", "module_id"):
        plan_modules[plan_id].add(code)
    payments = defaultdict(list)
    if ids:
        for row in SubscriptionPayment.objects.filter(subscription_id__in=ids).order_by("paid_on", "id"):
            payments[row.subscription_id].append(row)
    order = [code for code, *_ in MODULES]
    out = []
    for sub in subs:
        addon_total = sum((Decimal(a["amount"]) for a in addons[sub.id]), ZERO)
        total = sub.plan_amount + addon_total - sub.discount
        paid = sum((p.amount for p in payments[sub.id] if p.is_active), ZERO)
        if not sub.is_active:
            when = "cancelled"
        elif sub.ends_on < today:
            when = "past"
        elif sub.starts_on > today:
            when = "upcoming"
        else:
            when = "current"
        codes = plan_modules[sub.plan_id] | {a["module"] for a in addons[sub.id]}
        out.append({
            "id": sub.id,
            "school": sub.school_id,
            "plan": {"id": sub.plan.id, "code": sub.plan.code, "name": sub.plan.name} if sub.plan_id else None,
            "plan_name": sub.plan.name if sub.plan_id else "Custom",
            "starts_on": dates.to_bs(sub.starts_on),
            "ends_on": dates.to_bs(sub.ends_on),
            "days": (sub.ends_on - sub.starts_on).days + 1,
            "months": sub.months,
            "term": TERM_LABEL.get(sub.months) if sub.months else None,
            "trial": sub.is_trial,
            "plan_amount": str(sub.plan_amount),
            "discount": str(sub.discount),
            "addons": addons[sub.id],
            "total": str(total),
            "paid": str(paid),
            "balance": str(total - paid if sub.is_active else ZERO),
            "note": sub.note,
            "active": sub.is_active,
            "cancel_reason": sub.cancel_reason,
            "created_on": toNepaliDate(sub.created_at) if sub.created_at else None,
            "when": when,
            "modules": sorted(codes, key=lambda c: order.index(c) if c in order else 99),
            **({"payments": [payment_payload(p) for p in payments[sub.id]]} if with_payments else {}),
        })
    return out


def payment_payload(payment):
    return {
        "id": payment.id,
        "subscription": payment.subscription_id,
        "amount": str(payment.amount),
        "paid_on": dates.to_bs(payment.paid_on),
        "method": payment.method,
        "method_label": METHOD_LABEL.get(payment.method, payment.method),
        "reference": payment.reference,
        "note": payment.note,
        "active": payment.is_active,
        "void_reason": payment.void_reason,
    }


def request_payload(req):
    return {
        "id": req.id,
        "school": req.school_id,
        "school_name": req.school.name if hasattr(req, "school") and req.school_id else None,
        "plan": {"id": req.plan.id, "name": req.plan.name, "code": req.plan.code},
        "months": req.months,
        "term": TERM_LABEL.get(req.months),
        "message": req.message,
        "status": req.status,
        "status_label": dict(PlanRequest.STATUS_CHOICES)[req.status],
        "answer": req.answer,
        "asked_on": toNepaliDate(req.created_at) if req.created_at else None,
        "answered_on": toNepaliDate(req.answered_at.date()) if req.answered_at else None,
        "subscription": req.subscription_id,
    }


def money_totals(subs_payload):
    billed = sum((Decimal(s["total"]) for s in subs_payload if s["active"]), ZERO)
    paid = sum((Decimal(s["paid"]) for s in subs_payload if s["active"]), ZERO)
    return {"billed": str(billed), "paid": str(paid), "balance": str(billed - paid)}


def billed_by_school(school_ids):
    """{school_id: (billed, paid)} over every subscription in force."""
    billed = defaultdict(lambda: ZERO)
    paid = defaultdict(lambda: ZERO)
    subs = Subscription.objects.filter(school_id__in=school_ids, is_active=True)
    for school_id, plan_amount, discount in subs.values_list("school_id", "plan_amount", "discount"):
        billed[school_id] += plan_amount - discount
    for school_id, total in (
        SubscriptionAddon.objects.filter(subscription__in=subs)
        .values("subscription__school_id")
        .annotate(total=Sum("amount"))
        .values_list("subscription__school_id", "total")
    ):
        billed[school_id] += total or ZERO
    for school_id, total in (
        SubscriptionPayment.objects.filter(subscription__in=subs, is_active=True)
        .values("subscription__school_id")
        .annotate(total=Sum("amount"))
        .values_list("subscription__school_id", "total")
    ):
        paid[school_id] += total or ZERO
    return {sid: (billed[sid], paid[sid]) for sid in school_ids}
