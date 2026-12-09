import logging

from django.db import transaction
from rest_framework.response import Response
from rest_framework import status

#
from account.auth.Authentication import (
    SuperAdminTokenAuthentication,
    UserTokenAuthentication,
)
from account.views import ADMIN_PROFILE_RETURN_FIELDS

#
from main.constants.school_modules import CODE_OF_FLAG
from main.methods.schoolModules import (
    flags_of,
    granted_modules,
    module_flags,
    school_has_module,
    set_school_modules,
)
from main.models.SchoolAdmin import SchoolAdmin
from main.models.FiscalYears import EconomicYear
from main.methods.payrollClose import closePayrollAfterYearSwitch
from main.serializers.SchoolAdminSerializer import SchoolAdminSerializer
from main.views.BaseViews import SecuredAPIView
from accounting.methods.ensureAccountingYear import ensure_accounting_year


logger = logging.getLogger(__name__)


def licence_summaries(schools):
    """{school_id: {"managed", "plan_name", "licence_state", "trial",
    "licence_ends", "licence_locks"}} for the school list and form: on a
    subscription or not, which plan, where it stands, and (BS) the last day it
    covers and the last day the school still works. The provider's dashboard
    counts renewals from these, so a trial's no-grace lock and a renewal
    already booked are told the same way the school itself is told."""
    from collections import defaultdict

    from licensing.models import Subscription
    from licensing.services import dates
    from licensing.services.licence import licence_of

    ids = [school["id"] for school in schools]
    subs = defaultdict(list)
    for sub in Subscription.objects.filter(school_id__in=ids, is_active=True).select_related("plan").order_by("starts_on"):
        subs[sub.school_id].append(sub)
    out = {}
    for school in schools:
        mine = subs[school["id"]]
        licence = licence_of(school["id"], subscriptions=mine, renew_date=school.get("renew_date"))
        out[school["id"]] = {
            "managed": bool(mine),
            "plan_name": (licence.plan.name if licence.plan else "Custom") if mine else None,
            "licence_state": licence.state,
            "trial": licence.trial,
            "licence_ends": dates.to_bs(licence.ends_on) if licence.ends_on else None,
            "licence_locks": dates.to_bs(licence.locks_on) if licence.locks_on else None,
        }
    return out


# FOR SUPERADMINS;
class SchoolAdminView(SecuredAPIView):
    authentication_classes = (
        SuperAdminTokenAuthentication,
        UserTokenAuthentication,
    )
    swagger_schema = None
    """ For ListCreateAPIView;
    serializer_class=SchoolAdminSerializer
    queryset=SchoolAdmin.objects.all()
    """

    def get(self, request):
        admins = list(
            SchoolAdmin.objects.values(
                # uses_sms is the console's, not the sign-in profile's: it is
                # read here so the superadmin dashboard can count SMS schools.
                "account__id", "account__username", "uses_sms", *ADMIN_PROFILE_RETURN_FIELDS
            ).order_by("id")
        )
        # each school's facilities, from one query for all of them
        granted = granted_modules([admin["id"] for admin in admins])
        licences = licence_summaries(admins)
        for admin in admins:
            admin.update(flags_of(granted[admin["id"]]))
            admin.update(licences[admin["id"]])
        s = SchoolAdminSerializer(admins, many=True)
        return Response(s.data)

    def module_choices(self, data):
        """Take the facility flags (`uses_exams`, `uses_hostel`, ...) out of
        `data`: {module code: bool} for those it names, or None when one is not
        a true/false -- a flag is never guessed from "yes", 1 or ""."""
        chosen = {}
        for flag, code in CODE_OF_FLAG.items():
            if flag in data:
                value = data.pop(flag)
                if not isinstance(value, bool):
                    return None
                chosen[code] = value
        return chosen

    def licence_terms(self, licence, data, chosen):
        """The first subscription of a school being added (licensing/).

        `licence` names a plan -- paid for a term, or a free trial -- and the
        school's facilities are that plan's; its renew date is the plan's last
        day. Without a plan the school starts on a CUSTOM subscription: the
        facilities ticked, free, up to the renew date typed. Either way every
        new school is on a subscription from its first day."""
        from licensing.services import dates
        from licensing.services.subscriptions import build_terms

        licence = licence if isinstance(licence, dict) else {}
        if licence.get("plan") not in (None, "", "custom"):
            terms = build_terms({**licence, "addons": licence.get("addons") or []})
            data["renew_date"] = dates.to_bs(terms.ends_on)
            return terms
        try:
            ends_on = dates.to_ad(data.get("renew_date"))
        except dates.BadDate:
            return None  # the serializer says what is wrong with it
        starts_on = min(dates.to_ad(licence["starts_on"]) if licence.get("starts_on") else dates.today(), ends_on)
        return build_terms({
            "plan": None,
            "starts_on": dates.to_bs(starts_on),
            "ends_on": dates.to_bs(ends_on),
            "plan_amount": 0,
            "addons": [{"module": code, "amount": 0} for code, on in chosen.items() if on],
            "note": licence.get("note") or "Set up with the school: the facilities ticked, up to the renew date.",
        })

    def post(self, request):
        from licensing.services.subscriptions import LicensingError, create_subscription

        data = request.data.copy()
        licence = data.pop("licence", None)
        chosen = self.module_choices(data)
        if chosen is None:
            return self.RESPONSE__INVALID_REQUEST
        try:
            terms = self.licence_terms(licence, data, chosen)
        except LicensingError as error:
            return Response({"message": error.message}, status=status.HTTP_400_BAD_REQUEST)
        s = SchoolAdminSerializer(data=data)
        if s.is_valid():
            try:
                with transaction.atomic():
                    ins = s.save()
                    # A new school starts with the default modules (SchoolModule's
                    # post_save); this makes them exactly what was ticked...
                    set_school_modules(ins, chosen)
                    # ...and its subscription then makes them what it gives
                    if terms is not None:
                        create_subscription(ins.id, terms)
                    # its first books period, whichever of the two gave it
                    # accounting (a default grant included)
                    if school_has_module(ins.id, "accounting"):
                        ensure_accounting_year(ins)
            except LicensingError as error:
                return Response({"message": error.message}, status=status.HTTP_400_BAD_REQUEST)
            return Response(self.prepResponse(ins, "added"))
        else:
            if "account" in s.errors and "username" in s.errors["account"]:
                return Response(
                    {"message": "Username already exists!"},
                    status=status.HTTP_409_CONFLICT,
                )
            # print(s.errors)
        return self.RESPONSE__INVALID_REQUEST

    def put(self, request):
        id = request.data.pop("id", None)
        economic_year = request.data.pop("economic_year", None)
        apply = request.data.pop("apply", False)
        chosen = self.module_choices(request.data)
        if chosen is None:
            return self.RESPONSE__INVALID_REQUEST
        if id:
            ins = SchoolAdmin.objects.get(id=id)
            if ins:
                if ins.subscriptions.filter(is_active=True).exists():
                    # A school on a subscription has the facilities and the
                    # renew date its subscription gives (Schools > Subscriptions).
                    # The form shows them read-only; what it sends is not used.
                    chosen = {}
                    request.data.pop("renew_date", None)
                s = SchoolAdminSerializer(ins, data=request.data, partial=True)
                if s.is_valid():
                    with transaction.atomic():
                        ins = s.save()
                        set_school_modules(ins, chosen)
                        if chosen.get("accounting"):
                            ensure_accounting_year(ins)
                    return Response(self.prepResponse(ins, "updated"))
                # else:
                #     print(s.errors)
        if economic_year and apply:
            with transaction.atomic():
                try:
                    previous = dict(SchoolAdmin.objects.values_list("id", "economic_year"))
                    SchoolAdmin.objects.all().update(economic_year=economic_year)
                    self.closePayrollLeftBehind(previous, economic_year)
                    return Response({"message": "Economic year has been applied!"})
                except Exception as e:
                    # print(e)
                    pass
        return self.RESPONSE__INVALID_REQUEST

    def closePayrollLeftBehind(self, previous, economic_year):
        """Close the payroll of the year the schools have just left.

        Only for a school that had already closed its books for that year: its
        payroll could not close then, because the year it was working in has
        nowhere to carry to. Kept in its own savepoint and never allowed to
        fail the switch itself -- every school in the system is waiting on
        that -- so a problem here is logged and the year still moves on.
        """
        try:
            with transaction.atomic():
                new_year = EconomicYear.objects.filter(id=economic_year).first()
                if new_year:
                    closePayrollAfterYearSwitch(previous, new_year)
        except Exception:
            logger.exception("payroll close after the economic year switch failed")

    def prepResponse(self, ins, action):
        flags = module_flags(ins.id)
        ins.refresh_from_db(fields=["renew_date"])  # its subscription may have set it
        return {
            "message": f"School has been succesfully {action}!",
            "school": {
                "id": ins.id,
                "account__username": ins.account.username,
                "name": ins.name,
                "address": ins.address,
                "contact": ins.contact,
                "telephone": ins.telephone,
                "estd_date": ins.estd_date,
                "pan_no": ins.pan_no,
                "email": ins.email,
                "renew_date": ins.renew_date,
                "slogan": ins.slogan,
                "about_us": ins.about_us,
                "test_account": ins.test_account,
                "uses_sms": ins.uses_sms,
                "test_account_str": ("yes" if ins.test_account == True else "no"),
                "uses_sms_str": ("yes" if ins.uses_sms == True else "no"),
                "uses_mobile_app_str": ("yes" if flags["uses_mobile_app"] else "no"),
                # the facilities, as saved
                **flags,
                **licence_summaries([{"id": ins.id, "renew_date": ins.renew_date}])[ins.id],
                **(
                    {
                        "economic_year": ins.economic_year.id,
                        "economic_year__name": ins.economic_year.name,
                    }
                    if ins.economic_year
                    else {}
                ),
            },
        }
