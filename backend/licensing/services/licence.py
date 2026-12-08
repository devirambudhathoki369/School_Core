"""Where a school's licence stands today: the one answer every screen, the
API gate and the mobile app use.

    current      in a subscription, more than NEAR_DAYS left
    near         in a subscription, NEAR_DAYS or fewer left
    grace        the last day has passed, within its grace days
    expired      past the grace days: the school's people are refused
    not_started  its only subscriptions start later: refused until then
    unknown      no subscription and no readable renew date: never refused

"Left" runs to the end of the paid-up stretch: a renewal already booked to
start the day after the current one ends counts, so a school that has paid for
next year is not told to renew.

A school with no subscription at all (one added before subscriptions, or by a
test or a script) is judged by SchoolAdmin.renew_date as it always was.
"""

from dataclasses import dataclass
from datetime import timedelta

from main.methods.nepaliDatetime import ndt_today_npt
from main.models.SchoolAdmin import SchoolAdmin

from ..constants import (
    BLOCKING,
    CURRENT,
    EXPIRED,
    GRACE,
    GRACE_DAYS,
    NEAR,
    NEAR_DAYS,
    NOT_STARTED,
    TRIAL_GRACE_DAYS,
    UNKNOWN,
)
from ..models import Subscription
from . import dates


@dataclass(frozen=True)
class Licence:
    state: str
    # days from today to the last day covered: 0 on it, negative after
    days_left: int | None = None
    ends_on: object = None  # AD date: the last day covered
    starts_on: object = None  # AD date: for not_started, the day it begins
    grace_days: int = GRACE_DAYS
    # the subscription whose facilities and limits apply now: the current one,
    # else the one that lapsed last, else (not started) the first to come
    subscription: Subscription | None = None
    trial: bool = False
    source: str = "subscription"  # or "renew_date"

    @property
    def blocked(self):
        return self.state in BLOCKING

    @property
    def plan(self):
        return self.subscription.plan if self.subscription else None

    @property
    def locks_on(self):
        """The last day the school still works on a lapsing licence."""
        if self.ends_on is None:
            return None
        return self.ends_on + timedelta(days=self.grace_days)


def _state_from_days(days, grace_days):
    if days is None:
        return UNKNOWN
    if days < -grace_days:
        return EXPIRED
    if days < 0:
        return GRACE
    if days <= NEAR_DAYS:
        return NEAR
    return CURRENT


def subscriptions_of(school_id):
    return list(
        Subscription.objects.filter(school_id=school_id, is_active=True)
        .select_related("plan")
        .order_by("starts_on")
    )


_UNREAD = object()


def licence_of(school_id, today=None, subscriptions=None, renew_date=_UNREAD):
    """The school's Licence on `today` (Nepal's day by default).
    `subscriptions` (its in-force ones, by start) and `renew_date` may be
    handed in by a caller that read them for many schools at once."""
    today = today or dates.today()
    subs = subscriptions if subscriptions is not None else subscriptions_of(school_id)
    if not subs:
        if renew_date is _UNREAD:
            renew_date = (
                SchoolAdmin.objects.filter(pk=school_id).values_list("renew_date", flat=True).first()
            )
        return _legacy_licence(renew_date, today)

    current = next((s for s in subs if s.starts_on <= today <= s.ends_on), None)
    if current is not None:
        # through every renewal booked back to back
        end, last = current.ends_on, current
        for each in subs:
            if each.starts_on == end + timedelta(days=1):
                end, last = each.ends_on, each
        grace = TRIAL_GRACE_DAYS if last.is_trial else GRACE_DAYS
        days = (end - today).days
        return Licence(
            state=_state_from_days(days, grace), days_left=days, ends_on=end,
            grace_days=grace, subscription=current, trial=current.is_trial,
        )

    past = [s for s in subs if s.ends_on < today]
    if past:
        last = max(past, key=lambda s: s.ends_on)
        grace = TRIAL_GRACE_DAYS if last.is_trial else GRACE_DAYS
        days = (last.ends_on - today).days
        return Licence(
            state=_state_from_days(days, grace), days_left=days, ends_on=last.ends_on,
            grace_days=grace, subscription=last, trial=last.is_trial,
        )

    first = subs[0]  # every one of them is still to come
    return Licence(
        state=NOT_STARTED, starts_on=first.starts_on, ends_on=first.ends_on,
        grace_days=0, subscription=first, trial=first.is_trial,
    )


def _legacy_licence(renew_date, today):
    try:
        ends_on = dates.to_ad(renew_date)
    except dates.BadDate:
        return Licence(state=UNKNOWN, source="renew_date")
    days = (ends_on - today).days
    return Licence(
        state=_state_from_days(days, GRACE_DAYS), days_left=days, ends_on=ends_on,
        source="renew_date",
    )


def licence_blocks(school_id):
    """Is this school's licence past its grace days (or not begun)?"""
    return licence_of(school_id).blocked


def limits_of(licence):
    """{"students": n|None, "staff": n|None}: the plan's limits; None is none."""
    plan = licence.plan
    return {
        "students": plan.max_students if plan else None,
        "staff": plan.max_staff if plan else None,
    }


def renew_from(licence, today=None):
    """Where a renewal starts by default: the day after the paid-up stretch
    ends while the school is still running on it (current, near or in grace),
    else today. The superadmin can choose another day."""
    today = today or dates.today()
    if licence.source == "subscription" and licence.ends_on and licence.state in (CURRENT, NEAR, GRACE):
        return licence.ends_on + timedelta(days=1)
    return today


def licence_payload(licence):
    """The licence as the profile and the API send it (dates in BS)."""
    sub, plan = licence.subscription, licence.plan
    return {
        "state": licence.state,
        "blocked": licence.blocked,
        "days_left": licence.days_left,
        "ends_on": dates.to_bs(licence.ends_on),
        "starts_on": dates.to_bs(licence.starts_on),
        "grace_days": licence.grace_days,
        "locks_on": dates.to_bs(licence.locks_on) if licence.ends_on and licence.state != "not_started" else None,
        "trial": licence.trial,
        "trial_ends_on": dates.to_bs(sub.ends_on) if sub is not None and sub.is_trial else None,
        "plan": {"id": plan.id, "code": plan.code, "name": plan.name} if plan else None,
        "custom": bool(sub is not None and plan is None),
        "source": licence.source,
        "limits": limits_of(licence),
        "renew_from": dates.to_bs(renew_from(licence)),
        "today": ndt_today_npt(),
    }
