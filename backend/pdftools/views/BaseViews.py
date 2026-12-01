"""
The PDF tools' own base view.

Like every facility, the school has to have been given it (the `pdf_tools`
grant, refused by SecuredAPIView.enforce_school_modules for every view in this
package), and a member of staff needs the PDF tools permission
(constants/staff_permissions.py). A school admin holds everything.
"""

import json

from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from account.auth.Authentication import AdminTokenAuthentication, StaffTokenAuthentication
from account.auth.UserRole import UserRoles
from account.throttles import AuthenticatedUserThrottle
from main.models.SchoolAdmin import SchoolAdmin
from main.models.Staff import Staff
from main.views.BaseViews import SecuredAPIView, caller_school_ids

from ..engine import registry
from ..engine.errors import ToolError


class JobStartThrottle(SimpleRateThrottle):
    """Starting a job is the costly call; polling one is not counted here."""

    scope, rate = "pdf_job_start", "30/min"

    def get_cache_key(self, request, view):
        if request.method != "POST":
            return None
        user = request.user
        return self.cache_format % {"scope": self.scope, "ident": f"{user._meta.label_lower}:{user.pk}"}


class PdfToolsView(SecuredAPIView):
    authentication_classes = (AdminTokenAuthentication, StaffTokenAuthentication)
    parser_classes = (JSONParser, MultiPartParser)
    throttle_classes = (AuthenticatedUserThrottle,)

    def handle_exception(self, exc):
        if isinstance(exc, ToolError):
            return self.refuse(str(exc))
        if isinstance(exc, FileNotFoundError):
            return Response({"message": "That file is no longer here. Files are kept for one hour."}, status=status.HTTP_404_NOT_FOUND)
        return super().handle_exception(exc)

    def refuse(self, message, code=status.HTTP_400_BAD_REQUEST):
        return Response({"message": message}, status=code)

    def owner(self, request):
        return f"{request.user._meta.label_lower}:{request.user.pk}"

    def school_id(self, request):
        """The caller's own school: the one named, when it is theirs, or their only one."""
        mine = caller_school_ids(request) or set()
        named = self.as_record_id(request.query_params.get("school"))
        if named in mine:
            return named
        return min(mine) if len(mine) == 1 else None

    def entered_by(self, request, school_id):
        if getattr(request, "user_role", None) == UserRoles.ROLE_STAFF:
            row = Staff.objects.filter(account=request.user).values_list("first_name", "middle_name", "last_name").first()
            if row:
                return " ".join(p.strip() for p in row if p and p.strip())[:80]
            return "staff"
        name = SchoolAdmin.objects.filter(pk=school_id).values_list("name", flat=True).first()
        return (name or "admin")[:80]

    def json_part(self, request, name, fallback=None):
        """A value sent as JSON: in a JSON body as it is, in a form as text or as a small file."""
        value = request.data.get(name)
        if value is None:
            return fallback
        if hasattr(value, "read"):
            if value.size > 4 * 1024 * 1024:
                raise ToolError("That is too much at once.")
            value = value.read().decode("utf-8", "replace")
        if isinstance(value, str):
            try:
                return json.loads(value)
            except ValueError:
                raise ToolError("The request could not be read.")
        return value


def check_files(spec, files):
    """The files suit the tool: how many, what kind, how large. Raises ToolError."""
    from django.conf import settings

    if len(files) < spec["min_files"]:
        least = spec["min_files"]
        raise ToolError("Choose a file first." if least == 1 else f"Choose {least} files.")
    if len(files) > spec["max_files"]:
        most = spec["max_files"]
        raise ToolError(f"{spec['title']} takes {'one file' if most == 1 else f'at most {most} files'} at a time.")
    total = 0
    for upload in files:
        name = upload.name or "The file"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in spec["accepts"]:
            kinds = ", ".join(e.upper() for e in spec["accepts"][:6])
            raise ToolError(f"{name} is not a file {spec['title']} takes ({kinds}).")
        if not upload.size:
            raise ToolError(f"{name} is empty.")
        if ext == "pdf" and spec["code"] != "repair":
            upload.seek(0)
            head = upload.read(1024)
            upload.seek(0)
            if b"%PDF-" not in head:
                raise ToolError(f"{name} is not a PDF, whatever its name says. If it is damaged, try Repair PDF.")
        total += upload.size
    if total > settings.PDF_TOOLS_MAX_MB * 1024 * 1024:
        raise ToolError(f"The files are {total / 1024 / 1024:.0f} MB together. The most at once is {settings.PDF_TOOLS_MAX_MB} MB.")


def tool_for_request(code):
    spec = registry.get(code)
    if spec["code"] in registry.INTERNAL:
        raise ToolError("There is no such tool.")
    return spec
