"""A plan's size: how many running students and employed staff a school on it
may have. Checked when people are ADDED -- never by taking anyone away: a
school over its limit (moved to a smaller plan, say) keeps everyone and can
add nobody until it is back under."""

from django.db.models import Count
from rest_framework import status
from rest_framework.response import Response

from main.models.Staff import Staff
from main.models.Student import Student

from .licence import licence_of, limits_of

STUDENT_RUNNING = 1
STAFF_EMPLOYED = 1

KINDS = {"students": "student", "staff": "member of staff"}


def usage_of(school_ids):
    """{school_id: {"students": n, "staff": n}} for each of `school_ids`."""
    school_ids = list(school_ids)
    usage = {sid: {"students": 0, "staff": 0} for sid in school_ids}
    students = (
        Student.objects.filter(class_info__school_id__in=school_ids, is_active=True, status=STUDENT_RUNNING)
        .values("class_info__school_id")
        .annotate(n=Count("id"))
    )
    for row in students:
        usage[row["class_info__school_id"]]["students"] = row["n"]
    staff = (
        Staff.objects.filter(school_id__in=school_ids, is_active=True, status=STAFF_EMPLOYED)
        .values("school_id")
        .annotate(n=Count("id"))
    )
    for row in staff:
        usage[row["school_id"]]["staff"] = row["n"]
    return usage


def room_message(school_id, kind, adding):
    """None when the school may add `adding` more of `kind` ("students" or
    "staff"); otherwise what to tell the person."""
    licence = licence_of(school_id)
    limit = limits_of(licence)[kind]
    if limit is None or adding <= 0:
        return None
    have = usage_of([school_id])[school_id][kind]
    if have + adding <= limit:
        return None
    plan = licence.plan.name if licence.plan else "Your plan"
    room = max(limit - have, 0)
    noun = "students" if kind == "students" else "staff"
    return (
        f"{plan} allows {limit:,} {noun}; the school has {have:,}"
        + (f", so {room:,} more can be added, not {adding:,}." if room else ", so no more can be added.")
        + " Ask your provider for a larger plan (Plan & billing)."
    )


def refuse_over_limit(school_ids, kind, adding):
    """The Response a view returns when adding would pass the plan's limit."""
    for school_id in school_ids or ():
        message = room_message(school_id, kind, adding)
        if message:
            return Response(
                {"message": message, "code": "plan_limit", "limit": kind},
                status=status.HTTP_403_FORBIDDEN,
            )
    return None
