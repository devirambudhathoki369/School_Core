"""The hostel module's access gate, and the small helpers every hostel view uses.

WHY A GATE AT ALL
-----------------
The hostel module is sold per school. Hiding the menu is not access control —
`configs/views/admin.jsx` hands every school admin the whole view map, so a page
that is merely un-listed is still reachable by typing its hash, and every one of
these endpoints would then answer normally. The refusal has to live where the
data is, which is here.

Two independent things are checked, in this order:

  1. THE TENANT BOUNDARY — does this account belong to the school it is asking
     about?  Already enforced for us by
     `account.auth.Authentication.belongs_to_school`, which runs during
     authentication for every admin/staff token that carries a `?school=`. We
     do not repeat it; we rely on it, and on passing the school id in the place
     that authenticator looks (`school` / `school_id`, query param or body).

  2. THE MODULE GATE — has the superadmin switched the hostel on for that
     school?  Its `hostel` row in main.SchoolModule.

A superadmin token skips (2), because the superadmin is who grants it and has to
be able to see what they granted.

The answer for a school without the module is 403 with a plain message. Not 404:
pretending the module does not exist would make "we bought hostel and it doesn't
work" indistinguishable from a broken deployment, and the school is allowed to
know the feature is off.
"""

from rest_framework import status
from rest_framework.response import Response

from account.auth.Authentication import (
    AdminTokenAuthentication,
    StaffTokenAuthentication,
    SuperAdminTokenAuthentication,
)
from account.auth.UserRole import UserRoles
from main.methods.schoolModules import school_has_module
from main.views.BaseViews import SecuredAPIView

HOSTEL_AUTH = (
    AdminTokenAuthentication,
    StaffTokenAuthentication,
    SuperAdminTokenAuthentication,
)

def school_has_hostel(school_id):
    # One lookup on SchoolModule's unique index -- no cache, so a switch by the
    # superadmin applies on the very next request (main/methods/schoolModules.py).
    return school_has_module(school_id, "hostel", active_school=True)


class HostelBaseView(SecuredAPIView):
    """Every hostel endpoint inherits this. Nothing here is optional."""

    authentication_classes = HOSTEL_AUTH

    @property
    def scoped_fields(self):
        # Every hostel record a request names must be the caller's school's,
        # checked once for every handler (SecuredAPIView.enforce_named_records_
        # scope). Several handlers wrote a client's room, bed, block, room type
        # or hostel id as it came: a room could take another school's room
        # type, and clearing a meal deleted another school's menu.
        from main.models.FiscalYears import AcademicYear
        from ..models.Hostel import Hostel, HostelBed, HostelBlock, HostelRoom, HostelRoomType

        return {
            "hostel": (Hostel, "school"),
            "room": (HostelRoom, "hostel__school"),
            "bed": (HostelBed, "room__hostel__school"),
            "block": (HostelBlock, "hostel__school"),
            "room_type": (HostelRoomType, "hostel__school"),
            "academic_year": (AcademicYear, "school"),
        }

    RESPONSE__MODULE_OFF = Response(
        {
            "message": "The hostel module is not enabled for this school. "
            "Ask your provider to switch it on."
        },
        status=status.HTTP_403_FORBIDDEN,
    )

    def school_id(self, request):
        """The school this request is about.

        Read from the SAME places the authenticator's `get_school` reads, so the
        id the tenant boundary validated is the id we then filter on. Reading it
        from anywhere else would re-open the hole that check exists to close.
        """
        params = request.query_params
        data = request.data if isinstance(request.data, dict) else {}
        return (
            params.get("school")
            or params.get("school_id")
            or data.get("school")
            or data.get("school_id")
        )

    # --- the gate ------------------------------------------------------------

    def gate(self, request):
        """Call FIRST in every handler:

            denied = self.gate(request)
            if denied:
                return denied

        Returns a response to send back, or None to carry on. Written as an
        explicit call rather than a `dispatch` override so that every handler
        shows, on its own first line, that it is gated — a decorator or a
        middleware is exactly the kind of protection someone later adds an
        endpoint without.
        """
        if getattr(request, "user_role", None) == UserRoles.ROLE_SUPERADMIN:
            return None
        school_id = self.school_id(request)
        if not school_id:
            # No school on the request means the tenant boundary in the
            # authenticator never ran either — refuse rather than guess one.
            return self.RESPONSE__INVALID_REQUEST
        if not school_has_hostel(school_id):
            return self.RESPONSE__MODULE_OFF
        return None

    # --- small shared helpers ------------------------------------------------

    def int_or_none(self, value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def refuse(self, message):
        return Response({"message": message}, status=status.HTTP_400_BAD_REQUEST)

    def bed_outside(self, bed_id, room):
        """True when a bed is named and is not one of this room's live beds."""
        from ..models.Hostel import HostelBed

        return bool(bed_id) and not HostelBed.objects.filter(id=bed_id, room=room, is_active=True).exists()

    def decimal_or_zero(self, value):
        from decimal import Decimal, InvalidOperation

        try:
            return Decimal(str(value or 0))
        except (InvalidOperation, TypeError, ValueError):
            return Decimal(0)
