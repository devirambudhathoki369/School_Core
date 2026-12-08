"""How long a school's licence has left, counted in the BS calendar.

`renew_date` is a BS date ("2084-01-15"). The browser used to hand it to
JavaScript's `new Date()`, which reads it as an AD date some 57 years away, so
the expiry warning and the expired-licence page never came. The server knows
the calendar; it says the number of days and the browser only compares it.
"""
import re

from nepali_datetime import date as ndate

from .nepaliDatetime import ndt_today

_BS_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


def renew_days_left(renew_date, today=None):
    """Days from today (Nepal's day) to `renew_date`: 0 on the day itself,
    negative once it has passed. None for a missing or unreadable date -- a
    licence is never treated as lapsed on a guess."""
    match = _BS_DATE.match(str(renew_date or "").strip())
    if not match:
        return None
    try:
        renew = ndate(*(int(part) for part in match.groups()))
        now = today if today is not None else ndt_today(as_string=False)
        return (renew - now).days
    except (ValueError, OverflowError):
        return None


def with_licence(profile, school_id=None):
    """Tell a sign-in profile where its school's licence stands.

    With the school: `licence` -- state, plan, days left, trial, limits
    (licensing/services/licence.py) -- and, for a school on subscriptions,
    `renew_date` / `renew_days_left` from it, which a browser of the previous
    release still reads. Without one, as before: `renew_days_left` from the
    profile's own `renew_date`."""
    if not isinstance(profile, dict):
        return profile
    if school_id:
        from licensing.services.licence import licence_of, licence_payload

        licence = licence_of(school_id)
        payload = licence_payload(licence)
        profile["licence"] = payload
        if licence.source == "subscription":
            profile["renew_date"] = payload["ends_on"]
            profile["renew_days_left"] = licence.days_left
            return profile
    if "renew_date" in profile:
        profile["renew_days_left"] = renew_days_left(profile.get("renew_date"))
    return profile


def school_of_profile(role, profile):
    """The school a sign-in profile belongs to: an admin's profile IS the
    school; staff, students and canteen users name theirs."""
    if not isinstance(profile, dict):
        return None
    if role == "admin":
        return profile.get("id")
    return profile.get("school_id") or profile.get("school")
