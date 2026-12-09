"""A plan's size: how many running students and employed staff a school on it
may have. Checked when people are ADDED -- never by taking anyone away: a
school over its limit (moved to a smaller plan, say) keeps everyone and can
add nobody until it is back under."""

from django.db.models import Count
from rest_framework import status
from rest_framework.exceptions import APIException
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


class PlanLimitReached(APIException):
    """The same 403 as refuse_over_limit, raised from deep inside an update."""

    status_code = status.HTTP_403_FORBIDDEN
    default_code = "plan_limit"

    def __init__(self, message, kind):
        # the body as it is, like refuse_over_limit's
        self.detail = {"message": message, "code": "plan_limit", "limit": kind}


def counts(record, changes=None):
    """Does this Student or Staff row count towards the plan, once `changes`
    ({field: new value}, a serializer's validated data) are made?"""
    changes = changes or {}
    in_post = STUDENT_RUNNING if isinstance(record, Student) else STAFF_EMPLOYED
    active = changes.get("is_active", record.is_active)
    state = changes.get("status", record.status)
    try:
        state = int(state)
    except (TypeError, ValueError):
        return False
    return bool(active) and state == in_post


def refuse_rejoining(record, changes, school_id):
    """
    Raise PlanLimitReached when an update would bring someone back into the
    count -- a dropped-out student set running again, departed staff employed
    again, a record switched back on -- and the plan has no room for them.

    Only adding was checked, so a school at its limit could switch people off,
    add new ones, then switch the first ones back on and end up over it.
    Someone already counted, or staying out of the count, is never refused.
    """
    if counts(record) or not counts(record, changes):
        return
    kind = "students" if isinstance(record, Student) else "staff"
    message = room_message(school_id, kind, 1)
    if message:
        raise PlanLimitReached(message, kind)
