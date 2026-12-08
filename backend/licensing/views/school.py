"""The school's side: its plan, what it includes, how full it is, what it has
paid, the plans it could move to, and asking for one. School admins only.

Open while the licence is lapsed (`licence_exempt`): that is when a school most
needs to see what it owes and ask to renew.
"""

from rest_framework.response import Response

from account.auth.Authentication import AdminTokenAuthentication
from main.constants.school_modules import LABEL
from main.methods.schoolModules import granted_modules
from main.models.SchoolAdmin import SchoolAdmin
from main.views.BaseViews import SecuredAPIView, caller_school_ids

from ..models import Plan, PlanRequest, Subscription
from ..services.licence import licence_of, licence_payload, limits_of
from ..services.limits import usage_of
from ..services.subscriptions import LicensingError, close_request, open_request
from .payloads import catalog_payload, money_totals, plans_payload, request_payload, subscriptions_payload


class SchoolLicensingView(SecuredAPIView):
    authentication_classes = (AdminTokenAuthentication,)
    swagger_schema = None
    licence_exempt = True

    def handle_exception(self, exc):
        if isinstance(exc, LicensingError):
            return Response({"message": exc.message}, status=exc.status)
        return super().handle_exception(exc)

    def school_id(self, request):
        schools = caller_school_ids(request) or set()
        return next(iter(sorted(schools)), None)


class MyPlanView(SchoolLicensingView):
    def get(self, request):
        school_id = self.school_id(request)
        if school_id is None:
            return self.RESPONSE__NOT_FOUND
        licence = licence_of(school_id)
        subs = subscriptions_payload(
            Subscription.objects.filter(school_id=school_id, is_active=True)
            .select_related("plan")
            .order_by("-starts_on")
        )
        current = next((s for s in subs if s["id"] == getattr(licence.subscription, "id", None)), None)
        granted = granted_modules([school_id])[school_id]
        plans = Plan.objects.filter(is_active=True, is_public=True)
        requests = PlanRequest.objects.filter(school_id=school_id).select_related("plan")[:10]
        return Response({
            "school": SchoolAdmin.objects.filter(pk=school_id).values("id", "name").first(),
            "licence": licence_payload(licence),
            "current": current,
            "upcoming": [s for s in subs if s["when"] == "upcoming"],
            "history": subs,
            "usage": usage_of([school_id])[school_id],
            "limits": limits_of(licence),
            # what the school has now ("modules" is the catalog's: every
            # facility it could add)
            "granted": [{"code": code, "name": LABEL.get(code, code)} for code in sorted(granted)],
            "requests": [request_payload(r) for r in requests],
            "open_request": next((request_payload(r) for r in requests if r.status == PlanRequest.PENDING), None),
            **money_totals(subs),
            **catalog_payload(plans_payload(plans), offered_only=True),
        })


class MyRequestsView(SchoolLicensingView):
    def post(self, request):
        school_id = self.school_id(request)
        if school_id is None:
            return self.RESPONSE__NOT_FOUND
        data = request.data if isinstance(request.data, dict) else {}
        req = open_request(school_id, data)
        return Response({
            "message": f"Your request for {req.plan.name} has been sent. Your provider will be in touch.",
            "request": request_payload(req),
        })


class WithdrawRequestView(SchoolLicensingView):
    def post(self, request):
        school_id = self.school_id(request)
        if school_id is None:
            return self.RESPONSE__NOT_FOUND
        data = request.data if isinstance(request.data, dict) else {}
        request_id = data.get("id")
        if isinstance(request_id, bool) or not str(request_id or "").isdigit():
            return self.RESPONSE__INVALID_REQUEST
        close_request(int(request_id), PlanRequest.WITHDRAWN, school_id=school_id)
        return Response({"message": "Your request has been withdrawn."})
