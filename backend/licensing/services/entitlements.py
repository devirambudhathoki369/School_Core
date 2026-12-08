"""The facilities a school's subscription gives it, written into
main.SchoolModule -- the one table every gate reads.

A subscription is the reason; the grant is the switch. They are brought into
line:

  · at once, whenever a subscription, its add-ons or its plan changes;
  · once a day per school, on its first request of the day (so a renewal into
    another plan takes effect the morning it starts, cron or no cron);
  · by `manage.py sync_licences`, for every school, from the scheduler.

A school with no subscription keeps whatever grants it has: nothing here
touches it.
"""

import logging

from django.core.cache import cache

from main.constants.school_modules import LABEL, MODULE_CODES
from main.methods.schoolModules import granted_modules, set_school_modules
from main.models.SchoolAdmin import SchoolAdmin

from ..models import PlanModule, SubscriptionAddon
from . import dates
from .licence import licence_of, subscriptions_of

logger = logging.getLogger(__name__)


def codes_of(subscription):
    """The module codes a subscription gives: its plan's and its add-ons'."""
    if subscription is None:
        return set()
    codes = set(
        SubscriptionAddon.objects.filter(subscription=subscription).values_list("module_id", flat=True)
    )
    if subscription.plan_id:
        codes |= set(
            PlanModule.objects.filter(plan_id=subscription.plan_id).values_list("module_id", flat=True)
        )
    return codes


def entitled_codes(school_id, licence=None):
    """What the school should have today, or None when no subscription says."""
    licence = licence or licence_of(school_id)
    if licence.source != "subscription":
        return None
    return codes_of(licence.subscription)


def sync_school(school_id, licence=None):
    """Bring the school's grants in line with its subscription. Returns
    {"on": [...], "off": [...]} of what changed (empty when nothing did)."""
    wanted = entitled_codes(school_id, licence)
    if wanted is None:
        return {"on": [], "off": []}
    have = granted_modules([school_id])[school_id]
    on = sorted(set(wanted) - have)
    off = sorted((have - set(wanted)) & set(MODULE_CODES))
    if on or off:
        school = SchoolAdmin.objects.get(pk=school_id)
        set_school_modules(school, {**{c: True for c in on}, **{c: False for c in off}})
        if "accounting" in on:
            # what the school form does when it switches accounting on
            from accounting.methods.ensureAccountingYear import ensure_accounting_year

            ensure_accounting_year(school)
        logger.info("licence sync, school %s: on %s, off %s", school_id, on, off)
    return {"on": on, "off": off}


def mirror_renew_date(school_id, licence=None):
    """SchoolAdmin.renew_date follows the licence's last day: the screens and
    the code of the previous release still read it."""
    licence = licence or licence_of(school_id)
    if licence.source != "subscription" or licence.ends_on is None:
        return
    renew = dates.to_bs(licence.ends_on)
    SchoolAdmin.objects.filter(pk=school_id).exclude(renew_date=renew).update(renew_date=renew)


def refresh_school(school_id):
    """After any change to a school's subscriptions: grants and renew date."""
    subs = subscriptions_of(school_id)
    licence = licence_of(school_id, subscriptions=subs)
    changes = sync_school(school_id, licence)
    mirror_renew_date(school_id, licence)
    return changes


def refresh_school_daily(school_id):
    """refresh_school at most once a day per school (a cache key per day).
    Never lets a failure reach the request that asked."""
    key = f"licensing:synced:{school_id}:{dates.today().isoformat()}"
    try:
        if not cache.add(key, 1, timeout=60 * 60 * 26):
            return
    except Exception:  # no cache: the scheduler's run still keeps them in line
        return
    try:
        refresh_school(school_id)
    except Exception:
        cache.delete(key)
        logger.exception("licence sync failed for school %s", school_id)


def describe(codes):
    return [LABEL.get(code, code) for code in sorted(codes)]
