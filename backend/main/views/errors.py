"""
What the API answers when a view raises.

Most exceptions a view raises come from what it was sent: a word where an id
belongs, a key left out. Those are the caller's to fix, so they are a 400 and not
the server's 500. A write the database refuses is a 409. Each is still logged as
an error with its traceback, so a real bug does not hide behind the 400.
"""

import logging

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import DataError, IntegrityError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from customs.NepaliDateField import NOT_A_DATE

logger = logging.getLogger("django.request")

REFUSED_BY_THE_DATABASE = (
    "This could not be saved, because it would duplicate a record or link to another school's. "
    "Refresh the page and try again."
)
NOT_A_CHOICE = "A value sent is not one of the choices this record accepts."
CHECK_VIOLATION = "23514"
FROM_THE_REQUEST = (ValueError, KeyError, TypeError, AttributeError, ObjectDoesNotExist, ValidationError, DataError)


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is not None:
        return response
    view = type(context.get("view")).__name__
    if isinstance(exc, IntegrityError):
        logger.error("Refused by the database in %s", view, exc_info=exc)
        # a coded column's check (main/migrations/0124): a value outside its
        # choices is the caller's to fix, not a clash with another record
        if getattr(exc.__cause__, "pgcode", None) == CHECK_VIOLATION:
            return Response({"message": NOT_A_CHOICE}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"message": REFUSED_BY_THE_DATABASE}, status=status.HTTP_409_CONFLICT)
    if isinstance(exc, FROM_THE_REQUEST):
        logger.error("Bad request reached %s", view, exc_info=exc)
        return Response({"message": not_a_date(exc) or "Invalid request!"}, status=status.HTTP_400_BAD_REQUEST)
    return None


def not_a_date(exc):
    """The date field's own words when `exc` is a date that does not exist.

    Only that error's message is passed on: other validation errors raised
    while saving can name internals, and keep the plain answer.
    """
    if not isinstance(exc, ValidationError) or hasattr(exc, "error_dict"):
        return None
    for error in exc.error_list:
        if error.code == NOT_A_DATE:
            return error.messages[0]
    return None
