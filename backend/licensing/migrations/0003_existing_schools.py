"""Every school already running gets a subscription that says what it has now.

Before subscriptions a school had a renew date and the facilities its
provider ticked. Each one becomes a CUSTOM subscription (no plan): its
facilities as add-ons, at no price -- what it paid is not on record -- and
ending on its renew date. So nothing a school can do changes the day this
runs: the same facilities, the same last day. The superadmin moves each to a
plan when it next renews.

A year long, or from today if its renew date is more than a year away. A
school whose renew date cannot be read gets nothing and is judged by that date
as before (never locked out on a guess).

Reversing removes only the subscriptions this made (custom, no payments).
"""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import migrations

NOTE = "Recorded from the renew date when subscriptions began. What was paid before is not on record."
_BS = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")


def to_ad(value):
    from nepali_datetime import date as ndate

    match = _BS.match(str(value or ""))
    if not match:
        return None
    try:
        return ndate(*(int(part) for part in match.groups())).to_datetime_date()
    except (ValueError, OverflowError, KeyError, IndexError):
        return None


def record(apps, schema_editor):
    SchoolAdmin = apps.get_model("main", "SchoolAdmin")
    SchoolModule = apps.get_model("main", "SchoolModule")
    Subscription = apps.get_model("licensing", "Subscription")
    SubscriptionAddon = apps.get_model("licensing", "SubscriptionAddon")
    today = datetime.now(ZoneInfo("Asia/Kathmandu")).date()
    have = set(Subscription.objects.values_list("school_id", flat=True))
    for school_id, renew_date in SchoolAdmin.objects.values_list("id", "renew_date"):
        if school_id in have:
            continue
        ends_on = to_ad(renew_date)
        if ends_on is None:
            continue
        starts_on = min(ends_on - timedelta(days=364), today)
        sub = Subscription.objects.create(
            school_id=school_id, plan=None, starts_on=starts_on, ends_on=ends_on, months=None,
            is_trial=False, plan_amount=0, discount=0, note=NOTE,
        )
        codes = SchoolModule.objects.filter(school_id=school_id, is_active=True).values_list("module_id", flat=True)
        SubscriptionAddon.objects.bulk_create(
            [SubscriptionAddon(subscription=sub, module_id=code, amount=0) for code in codes]
        )


def unrecord(apps, schema_editor):
    Subscription = apps.get_model("licensing", "Subscription")
    made = Subscription.objects.filter(plan__isnull=True, note=NOTE, payments__isnull=True)
    apps.get_model("licensing", "SubscriptionAddon").objects.filter(subscription__in=made).delete()
    made.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("licensing", "0002_default_catalog"),
        ("main", "0123_mobile_app_module"),
    ]

    operations = [
        migrations.RunPython(record, unrecord),
    ]
