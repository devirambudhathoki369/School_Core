"""The provider's side: plans and prices, each school's subscriptions, free
trials, payments and the schools' requests. Superadmin (and superuser) only."""

from collections import defaultdict

from rest_framework import status
from rest_framework.response import Response

from account.auth.Authentication import SuperAdminTokenAuthentication, UserTokenAuthentication
from main.methods.schoolModules import granted_modules
from main.models.SchoolAdmin import SchoolAdmin
from main.views.BaseViews import SecuredAPIView

from ..models import Plan, PlanRequest, Subscription
from ..services import dates
from ..services.licence import licence_of, licence_payload, limits_of
from ..services.limits import usage_of
from ..services.subscriptions import (
    LicensingError,
    build_terms,
    cancel_subscription,
    close_request,
    create_subscription,
    record_payment,
    remove_plan,
    save_addon_prices,
    save_plan,
    update_subscription,
    void_payment,
)
from .payloads import (
    billed_by_school,
    catalog_payload,
    money_totals,
    payment_payload,
    plans_payload,
    request_payload,
    subscriptions_payload,
)


class ProviderView(SecuredAPIView):
    authentication_classes = (SuperAdminTokenAuthentication, UserTokenAuthentication)
    swagger_schema = None

    def handle_exception(self, exc):
        if isinstance(exc, LicensingError):
            return Response({"message": exc.message}, status=exc.status)
        return super().handle_exception(exc)

    @staticmethod
    def body(request):
        return request.data if isinstance(request.data, dict) else {}

    @staticmethod
    def id_in(value, label="id"):
        """A record's id from the body or the query string."""
        if isinstance(value, bool) or not str(value or "").strip().isdigit():
            raise LicensingError(f"Which one? Send its {label}.")
        return int(str(value).strip())


class CatalogView(ProviderView):
    """GET: every plan (retired and private too), the facilities with their
    add-on prices, the terms -- what the plan, school and form screens read."""

    def get(self, request):
        return Response(catalog_payload(plans_payload(Plan.objects.all(), with_counts=True)))


class PlansView(ProviderView):
    def post(self, request):
        plan = save_plan(None, self.body(request))
        return Response({"message": f"{plan.name} has been added.", "plan": plans_payload([plan])[0]})

    def put(self, request):
        plan = save_plan(self.id_in(self.body(request).get("id")), self.body(request))
        return Response({"message": f"{plan.name} has been saved.", "plan": plans_payload([plan])[0]})

    def delete(self, request):
        outcome = remove_plan(self.id_in(request.query_params.get("id")))
        return Response({
            "message": "The plan was deleted." if outcome == "deleted"
            else "Schools have had this plan, so it is retired: it stays on their records and cannot be chosen again.",
            "outcome": outcome,
        })


class AddonPricesView(ProviderView):
    def put(self, request):
        save_addon_prices(self.body(request).get("rows"))
        return Response({"message": "Add-on prices saved.", **catalog_payload(plans_payload(Plan.objects.all(), with_counts=True))})


class SchoolsView(ProviderView):
    """GET: one row per school -- where its licence stands, its plan, how full
    it is, what it owes and whether it is waiting on a request."""

    def get(self, request):
        if request.query_params.get("school"):
            return self.one(self.id_in(request.query_params.get("school"), "school"))
        schools = list(SchoolAdmin.objects.order_by("name").values("id", "name", "address", "is_active", "test_account", "renew_date"))
        ids = [s["id"] for s in schools]
        subs = defaultdict(list)
        for sub in (
            Subscription.objects.filter(school_id__in=ids, is_active=True)
            .select_related("plan")
            .order_by("starts_on")
        ):
            subs[sub.school_id].append(sub)
        usage = usage_of(ids)
        money = billed_by_school(ids)
        pending = {
            req.school_id: req
            for req in PlanRequest.objects.filter(status=PlanRequest.PENDING).select_related("plan")
        }
        today = dates.today()
        rows = []
        for school in schools:
            licence = licence_of(school["id"], today=today, subscriptions=subs[school["id"]], renew_date=school["renew_date"])
            billed, paid = money[school["id"]]
            req = pending.get(school["id"])
            rows.append({
                "school": {k: school[k] for k in ("id", "name", "address", "is_active", "test_account")},
                "licence": licence_payload(licence),
                "usage": usage[school["id"]],
                "limits": limits_of(licence),
                "billed": str(billed),
                "paid": str(paid),
                "balance": str(billed - paid),
                "managed": bool(subs[school["id"]]),
                "request": request_payload(req) if req else None,
            })
        return Response(rows)

    def one(self, school_id):
        """One school's licence, every subscription with its payments, and its
        requests."""
        school = SchoolAdmin.objects.filter(pk=school_id).values("id", "name", "address", "is_active", "test_account").first()
        if school is None:
            return self.RESPONSE__NOT_FOUND
        subs = subscriptions_payload(
            Subscription.objects.filter(school_id=school_id).select_related("plan").order_by("-starts_on", "-id")
        )
        licence = licence_of(school_id)
        requests = PlanRequest.objects.filter(school_id=school_id).select_related("plan", "school")[:20]
        return Response({
            "school": school,
            "licence": licence_payload(licence),
            "usage": usage_of([school_id])[school_id],
            "limits": limits_of(licence),
            "modules": sorted(granted_modules([school_id])[school_id]),
            "subscriptions": subs,
            "requests": [request_payload(r) for r in requests],
            **money_totals(subs),
        })


class QuoteView(ProviderView):
    """POST the terms of a subscription that is not saved: the dates it would
    cover and what it would cost. The BS calendar stays on the server."""

    def post(self, request):
        data = self.body(request)
        existing = Subscription.objects.filter(pk=data.get("id")).first() if data.get("id") else None
        return Response(build_terms(data, existing=existing).as_quote())


class SubscriptionsView(ProviderView):
    def post(self, request):
        data = self.body(request)
        school_id = data.get("school")
        if not SchoolAdmin.objects.filter(pk=school_id if str(school_id).isdigit() else None).exists():
            return Response({"message": "Choose a school."}, status=status.HTTP_400_BAD_REQUEST)
        plan_request = None
        if data.get("request"):
            plan_request = PlanRequest.objects.filter(pk=data.get("request"), school_id=school_id).first()
            if plan_request is None:
                return Response({"message": "That request is not this school's."}, status=status.HTTP_400_BAD_REQUEST)
        sub = create_subscription(int(school_id), build_terms(data), request=plan_request)
        what = "free trial" if sub.is_trial else "subscription"
        return Response({
            "message": f"The {what} has been added: {dates.to_bs(sub.starts_on)} to {dates.to_bs(sub.ends_on)}.",
            "subscription": subscriptions_payload([sub])[0],
        })


    def put(self, request):
        subscription_id = self.id_in(self.body(request).get("id"))
        existing = Subscription.objects.filter(pk=subscription_id).first()
        if existing is None:
            return self.RESPONSE__NOT_FOUND
        sub = update_subscription(subscription_id, build_terms(self.body(request), existing=existing))
        return Response({"message": "The subscription has been saved.", "subscription": subscriptions_payload([sub])[0]})


class CancelSubscriptionView(ProviderView):
    def post(self, request):
        cancel_subscription(self.id_in(self.body(request).get("id")), self.body(request).get("reason"))
        return Response({"message": "The subscription has been cancelled."})


class PaymentsView(ProviderView):
    def post(self, request):
        data = self.body(request)
        payment = record_payment(self.id_in(data.get("subscription"), "subscription"), data)
        return Response({"message": f"Rs. {payment.amount:,.2f} has been recorded.", "payment": payment_payload(payment)})


class VoidPaymentView(ProviderView):
    def post(self, request):
        void_payment(self.id_in(self.body(request).get("id")), self.body(request).get("reason"))
        return Response({"message": "The payment has been voided."})


class RequestsView(ProviderView):
    """GET the schools' requests: the waiting ones, or ?status=all."""

    def get(self, request):
        rows = PlanRequest.objects.select_related("plan", "school")
        if request.query_params.get("status") != "all":
            rows = rows.filter(status=PlanRequest.PENDING)
        return Response([request_payload(r) for r in rows[:200]])


class DeclineRequestView(ProviderView):
    def post(self, request):
        close_request(self.id_in(self.body(request).get("id")), PlanRequest.DECLINED, self.body(request).get("answer"))
        return Response({"message": "The request has been declined. The school sees why."})
