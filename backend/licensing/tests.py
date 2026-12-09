"""Plans, subscriptions, free trials, payments, requests -- and that a school
gets exactly what its subscription gives, no more, and no longer than it runs."""

from datetime import timedelta
from decimal import Decimal
from importlib import import_module

from django.apps import apps as django_apps
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from nepali_datetime import date as ndate
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, StaffAuthToken, SuperAdminAuthToken
from account.auth.context import users_context
from accounting.models.AccountingEconomicYear import AccountingEconomicYear
from main.constants.school_modules import CODE_OF_FLAG
from account.models import AdminAccount, StaffAccount, SuperAdminAccount
from main.methods.licence import with_licence
from main.methods.schoolModules import granted_modules, set_school_modules
from main.models.ClassInfo import ClassInfo
from main.models.FiscalYears import AcademicYear, EconomicYear
from main.models.SchoolAdmin import SchoolAdmin
from main.models.Staff import Staff, StaffRole
from main.models.Student import Student, StudentGuardianInfo

from .constants import GRACE_DAYS, NEAR_DAYS
from .models import (
    AddonPrice,
    Plan,
    PlanModule,
    PlanPrice,
    PlanRequest,
    Subscription,
    SubscriptionAddon,
    SubscriptionPayment,
)
from .services import dates
from .services.entitlements import refresh_school, refresh_school_daily
from .services.licence import licence_of, licence_payload
from .services.limits import room_message
from .services.subscriptions import LicensingError, build_terms, create_subscription

TODAY = dates.today()


def bs(day):
    return dates.to_bs(day)


def client_for(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"IGNITE {token.key}")
    return client


class LicensingCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ey = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-31")
        # the default catalog (migration 0002) is in every test database
        cls.starter = Plan.objects.get(code="starter")
        cls.standard = Plan.objects.get(code="standard")
        cls.premium = Plan.objects.get(code="premium")
        cls.enterprise = Plan.objects.get(code="enterprise")

    def setUp(self):
        self.addCleanup(users_context.set, None)
        cache.clear()

    def school(self, tag, renew_date="2090-01-01", **modules):
        school = SchoolAdmin.objects.create(
            name=f"Licence School {tag}", address="Test address", estd_date="2080-01-01",
            renew_date=renew_date, pan_no="123", email=f"{tag}@example.com",
            account=AdminAccount.objects.create(username=f"lic-{tag}"), economic_year=self.ey,
        )
        if modules:
            set_school_modules(school, modules)
        return school

    @staticmethod
    def unreadable_renew_date(school):
        """What an old row can hold: the field refuses to write one now."""
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("UPDATE main_schooladmin SET renew_date = '2083-99-99' WHERE id = %s", [school.id])

    def subscribe(self, school, plan=None, start=None, end=None, **extra):
        data = {"plan": plan.id if plan else None, "starts_on": bs(start or TODAY - timedelta(days=10))}
        if end is not None:
            data["ends_on"] = bs(end)
            if plan is not None and not extra.get("trial"):
                data["plan_amount"] = 1000  # a custom length has no list price
        elif not extra.get("trial"):
            data["months"] = 12
        data.update(extra)
        return create_subscription(school.id, build_terms(data))

    def provider(self):
        account = SuperAdminAccount.objects.create(username=f"lic-sa-{SuperAdminAccount.objects.count()}")
        return client_for(SuperAdminAuthToken.objects.create(user=account))

    def admin(self, school):
        return client_for(AdminAuthToken.objects.create(user=school.account))


class DatesTests(TestCase):
    def test_a_term_ends_the_day_before_the_same_day_months_on(self):
        from main.methods.nepaliDatetime import days_in_bs_month

        start = ndate(2083, 1, 1).to_datetime_date()
        self.assertEqual(bs(dates.term_end(start, 12)), f"2083-12-{days_in_bs_month(2083, 12):02d}")
        self.assertEqual(bs(dates.term_end(start, 1)), f"2083-01-{days_in_bs_month(2083, 1):02d}")
        self.assertEqual(bs(dates.term_end(ndate(2083, 4, 15).to_datetime_date(), 3)), "2083-07-14")

    def test_a_day_the_last_month_lacks_ends_on_its_last_day(self):
        # Jestha 2083 has 32 days, Asar 2083 fewer: a month from Jestha 32 ends on Asar's last
        from main.methods.nepaliDatetime import days_in_bs_month

        if days_in_bs_month(2083, 2) == 32 and days_in_bs_month(2083, 3) < 32:
            start = ndate(2083, 2, 32).to_datetime_date()
            self.assertEqual(bs(dates.term_end(start, 1)), f"2083-03-{days_in_bs_month(2083, 3):02d}")

    def test_bs_in_and_out(self):
        self.assertEqual(bs(dates.to_ad("2083-08-22")), "2083-08-22")
        for bad in ("", None, "2083/08/22", "2083-13-01", "2083-01-40", "nonsense"):
            with self.assertRaises(dates.BadDate):
                dates.to_ad(bad)


class LicenceStateTests(LicensingCase):
    def test_current_near_grace_expired(self):
        school = self.school("states")
        sub = self.subscribe(school, self.standard, start=TODAY - timedelta(days=100), end=TODAY + timedelta(days=NEAR_DAYS + 5))
        self.assertEqual(licence_of(school.id).state, "current")
        for days, state in ((NEAR_DAYS, "near"), (0, "near"), (-1, "grace"), (-GRACE_DAYS, "grace"), (-GRACE_DAYS - 1, "expired")):
            Subscription.objects.filter(pk=sub.pk).update(ends_on=TODAY + timedelta(days=days))
            licence = licence_of(school.id)
            self.assertEqual(licence.state, state, days)
            self.assertEqual(licence.days_left, days)
        self.assertTrue(licence.blocked)

    def test_a_renewal_booked_back_to_back_counts(self):
        school = self.school("chain")
        first = self.subscribe(school, self.standard, start=TODAY - timedelta(days=300), end=TODAY + timedelta(days=5))
        self.subscribe(school, self.premium, start=first.ends_on + timedelta(days=1), months=12)
        licence = licence_of(school.id)
        self.assertEqual(licence.state, "current")
        self.assertEqual(licence.subscription, first)  # today is still Standard's
        self.assertGreater(licence.days_left, 300)

    def test_a_gap_is_not_a_renewal(self):
        school = self.school("gap")
        first = self.subscribe(school, self.standard, start=TODAY - timedelta(days=300), end=TODAY + timedelta(days=5))
        self.subscribe(school, self.premium, start=first.ends_on + timedelta(days=3), months=1)
        self.assertEqual(licence_of(school.id).days_left, 5)

    def test_a_trial_has_no_grace(self):
        school = self.school("trial-ends")
        self.subscribe(school, self.premium, start=TODAY - timedelta(days=14), trial=True, trial_days=14)
        licence = licence_of(school.id)
        self.assertEqual((licence.state, licence.trial, licence.days_left), ("expired", True, -1))
        self.assertEqual(licence_payload(licence)["grace_days"], 0)

    def test_a_trial_in_its_days(self):
        school = self.school("trial-on")
        self.subscribe(school, self.premium, start=TODAY, trial=True, trial_days=30)
        payload = licence_payload(licence_of(school.id))
        self.assertEqual((payload["state"], payload["trial"], payload["days_left"]), ("near", True, 29))
        self.assertEqual(payload["plan"]["code"], "premium")
        self.assertEqual(payload["trial_ends_on"], bs(TODAY + timedelta(days=29)))

    def test_only_later_subscriptions_means_not_started(self):
        school = self.school("later")
        self.subscribe(school, self.standard, start=TODAY + timedelta(days=3))
        licence = licence_of(school.id)
        self.assertEqual(licence.state, "not_started")
        self.assertTrue(licence.blocked)

    def test_no_subscription_is_judged_by_the_renew_date(self):
        lapsed = self.school("legacy-lapsed", renew_date=bs(TODAY - timedelta(days=GRACE_DAYS + 1)))
        self.assertEqual(licence_of(lapsed.id).state, "expired")
        self.assertEqual(licence_of(lapsed.id).source, "renew_date")
        unreadable = self.school("legacy-bad")
        self.unreadable_renew_date(unreadable)
        self.assertEqual(licence_of(unreadable.id).state, "unknown")
        self.assertFalse(licence_of(unreadable.id).blocked)

    def test_a_cancelled_subscription_does_not_count(self):
        school = self.school("cancelled")
        sub = self.subscribe(school, self.standard)
        Subscription.objects.filter(pk=sub.pk).update(is_active=False)
        self.assertEqual(licence_of(school.id).source, "renew_date")

    def test_the_profile_carries_the_licence(self):
        school = self.school("profile")
        self.subscribe(school, self.standard, end=TODAY + timedelta(days=40))
        profile = with_licence({"id": school.id, "renew_date": "2000-01-01"}, school.id)
        self.assertEqual(profile["licence"]["state"], "current")
        self.assertEqual(profile["renew_date"], bs(TODAY + timedelta(days=40)))
        self.assertEqual(profile["renew_days_left"], 40)


class DatabaseRulesTests(LicensingCase):
    def sub(self, school, start, end, **extra):
        return Subscription.objects.create(school=school, starts_on=start, ends_on=end, **extra)

    def test_subscriptions_in_force_never_overlap(self):
        school = self.school("overlap")
        self.sub(school, TODAY, TODAY + timedelta(days=30))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.sub(school, TODAY + timedelta(days=30), TODAY + timedelta(days=60))
        # the day after is fine; a cancelled one does not count; another school is another school
        self.sub(school, TODAY + timedelta(days=31), TODAY + timedelta(days=60))
        self.sub(school, TODAY, TODAY + timedelta(days=5), is_active=False)
        self.sub(self.school("overlap-2"), TODAY, TODAY + timedelta(days=30))

    def test_dates_amounts_and_trials(self):
        school = self.school("rules")
        for bad in (
            {"starts_on": TODAY, "ends_on": TODAY - timedelta(days=1)},
            {"starts_on": TODAY, "ends_on": TODAY, "plan_amount": Decimal("-1")},
            {"starts_on": TODAY, "ends_on": TODAY, "is_trial": True},  # a trial of no plan
            {"starts_on": TODAY, "ends_on": TODAY, "is_trial": True, "plan": self.starter, "plan_amount": 5},
            {"starts_on": TODAY, "ends_on": TODAY, "months": 5},
        ):
            with self.assertRaises(IntegrityError, msg=bad), transaction.atomic():
                Subscription.objects.create(school=school, **bad)

    def test_one_trial_one_open_request(self):
        school = self.school("once")
        self.sub(school, TODAY, TODAY + timedelta(days=5), is_trial=True, plan=self.starter)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.sub(school, TODAY + timedelta(days=10), TODAY + timedelta(days=15), is_trial=True, plan=self.starter)
        PlanRequest.objects.create(school=school, plan=self.standard, months=12)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlanRequest.objects.create(school=school, plan=self.premium, months=12)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlanRequest.objects.create(school=self.school("req-2"), plan=self.premium, months=12, status=PlanRequest.DECLINED)

    def test_payments_and_prices(self):
        school = self.school("money")
        sub = self.sub(school, TODAY, TODAY)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SubscriptionPayment.objects.create(subscription=sub, amount=0, paid_on=TODAY, method="cash")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SubscriptionPayment.objects.create(subscription=sub, amount=10, paid_on=TODAY, method="gold")
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlanPrice.objects.create(plan=self.starter, months=12, amount=1)  # once per term


class TermsTests(LicensingCase):
    def test_prices_come_from_the_plan_and_the_addons_pro_rata(self):
        terms = build_terms({"plan": self.standard.id, "months": 6, "starts_on": bs(TODAY), "addons": ["hostel"]})
        self.assertEqual(terms.plan_amount, PlanPrice.objects.get(plan=self.standard, months=6).amount)
        hostel = AddonPrice.objects.get(module_id="hostel").yearly_amount
        self.assertEqual(terms.addons["hostel"], (hostel / 2).quantize(Decimal("1")))
        self.assertEqual(terms.total, terms.plan_amount + terms.addons["hostel"])

    def test_what_is_refused(self):
        cases = {
            "already in": {"plan": self.standard.id, "months": 12, "addons": ["payroll"]},
            "discount": {"plan": self.starter.id, "months": 12, "discount": 999999},
            "no term": {"plan": self.starter.id},
            "bad term": {"plan": self.starter.id, "months": 5},
            "custom without price": {"plan": self.starter.id, "ends_on": bs(TODAY + timedelta(days=40))},
            "unknown module": {"plan": None, "ends_on": bs(TODAY), "addons": ["teleport"]},
            "trial of nothing": {"plan": None, "trial": True},
            "end before start": {"plan": None, "starts_on": bs(TODAY), "ends_on": bs(TODAY - timedelta(days=1))},
        }
        for name, data in cases.items():
            with self.assertRaises(LicensingError, msg=name):
                build_terms(data)

    def test_a_retired_plan_cannot_be_chosen(self):
        retired = Plan.objects.create(code="old", name="Old", is_active=False)
        PlanPrice.objects.create(plan=retired, months=12, amount=1)
        with self.assertRaises(LicensingError):
            build_terms({"plan": retired.id, "months": 12})

    def test_a_trial_is_free_and_as_long_as_given(self):
        terms = build_terms({"plan": self.premium.id, "trial": True, "trial_days": 10, "starts_on": bs(TODAY),
                             "plan_amount": 5000, "addons": [{"module": "hostel", "amount": 900}]})
        self.assertEqual((terms.total, terms.plan_amount, terms.addons["hostel"]), (0, 0, 0))
        self.assertEqual(terms.ends_on, TODAY + timedelta(days=9))
        # the plan's own length when none is given
        self.assertEqual(build_terms({"plan": self.premium.id, "trial": True, "starts_on": bs(TODAY)}).days,
                         self.premium.trial_days)
        Plan.objects.filter(pk=self.starter.pk).update(trial_days=0)
        with self.assertRaises(LicensingError):
            build_terms({"plan": self.starter.id, "trial": True})


class EntitlementTests(LicensingCase):
    def test_the_school_has_exactly_its_plan_and_addons(self):
        school = self.school("ent", canteen=True, hostel=True)
        self.subscribe(school, self.standard, addons=[{"module": "pdf_tools", "amount": 0}])
        self.assertEqual(granted_modules([school.id])[school.id],
                         {"exams", "payroll", "accounting", "library", "pdf_tools"})
        school.refresh_from_db()
        self.assertFalse(school.uses_hostel)  # the mirror follows
        self.assertEqual(school.renew_date, bs(dates.term_end(TODAY - timedelta(days=10), 12)))

    def test_the_mobile_app_and_its_old_column(self):
        school = self.school("app")
        self.subscribe(school, self.premium)
        school.refresh_from_db()
        self.assertIn("mobile_app", granted_modules([school.id])[school.id])
        self.assertTrue(school.uses_mobile_app)

    def test_a_plan_change_reaches_every_school_on_it(self):
        one, two = self.school("plan-a"), self.school("plan-b")
        self.subscribe(one, self.starter)
        self.subscribe(two, self.starter)
        PlanModule.objects.create(plan=self.starter, module_id="library")
        from .services.subscriptions import save_plan

        save_plan(self.starter.id, {
            "name": "Starter", "code": "starter", "prices": {"12": "30000"}, "modules": ["exams", "library"],
        })
        for school in (one, two):
            self.assertEqual(granted_modules([school.id])[school.id], {"exams", "library"})

    def test_the_next_plan_takes_over_on_its_first_day(self):
        school = self.school("switch")
        first = self.subscribe(school, self.enterprise, start=TODAY - timedelta(days=40), end=TODAY - timedelta(days=1))
        Subscription.objects.create(school=school, plan=self.starter, starts_on=TODAY, ends_on=TODAY + timedelta(days=30),
                                    months=1, plan_amount=1)
        self.assertIn("hostel", granted_modules([school.id])[school.id])  # written when Enterprise was made
        refresh_school_daily(school.id)
        self.assertEqual(granted_modules([school.id])[school.id], {"exams"})
        self.assertIsNotNone(first)

    def test_a_school_with_no_subscription_is_left_alone(self):
        school = self.school("alone", hostel=True)
        before = granted_modules([school.id])[school.id]
        refresh_school(school.id)
        self.assertEqual(granted_modules([school.id])[school.id], before)


class EnforcementTests(LicensingCase):
    def test_a_lapsed_school_is_refused_but_its_plan_page_is_not(self):
        school = self.school("locked")
        self.subscribe(school, self.standard, start=TODAY - timedelta(days=60), end=TODAY - timedelta(days=GRACE_DAYS + 1))
        admin = self.admin(school)
        response = admin.get("/api/courses")
        self.assertEqual(response.status_code, 402)
        self.assertEqual(response.json()["code"], "licence_expired")
        self.assertEqual(response.json()["licence"]["state"], "expired")
        self.assertIsInstance(response.json()["licence"]["blocked"], bool)
        self.assertEqual(admin.get("/licensing/mine").status_code, 200)
        # in its grace days it works
        Subscription.objects.filter(school=school).update(ends_on=TODAY - timedelta(days=1))
        self.assertNotEqual(admin.get("/api/courses").status_code, 402)

    def test_staff_are_refused_too_and_the_provider_never_is(self):
        school = self.school("locked-staff")
        self.subscribe(school, self.standard, start=TODAY - timedelta(days=60), end=TODAY - timedelta(days=30))
        account = StaffAccount.objects.create(username="lic-staff")
        Staff.objects.create(account=account, school=school, role=StaffRole.objects.create(role="Teacher"),
                             first_name="Lic", last_name="Staff", primary_contact="9800000000", location="Test")
        staff = client_for(StaffAuthToken.objects.create(user=account))
        self.assertEqual(staff.get("/api/courses").status_code, 402)
        self.assertEqual(self.provider().get("/licensing/schools").status_code, 200)

    def test_the_plan_limits_who_can_be_added(self):
        school = self.school("full")
        year = AcademicYear.objects.create(school=school, name="2083", start_date="2083-01-01", end_date="2083-12-30")
        klass = ClassInfo.objects.create(school=school, academic_year=year, education_level=2, grade=4)
        small = Plan.objects.create(code="tiny", name="Tiny", max_students=2, max_staff=1)
        PlanPrice.objects.create(plan=small, months=12, amount=100)
        self.subscribe(school, small)
        Student.objects.create(
            first_name="Asha", last_name="Pun", birth_date="2070-01-01", gender=2, location="Dang",
            class_info=klass, academic_year=year,
            guardian_info=StudentGuardianInfo.objects.create(father_name="F", mother_name="M", guardian_contact="9800000000"),
        )
        self.assertIsNone(room_message(school.id, "students", 1))
        self.assertIn("1 more can be added, not 2", room_message(school.id, "students", 2))
        admin = self.admin(school)
        refused = admin.post("/api/students", {"class_info": klass.id, "students": [{}, {}]}, format="json")
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["code"], "plan_limit")
        # one fits: refused for its fields, not for the plan
        allowed = admin.post("/api/students", {"class_info": klass.id, "students": [{}]}, format="json")
        self.assertNotEqual(allowed.status_code, 403)

    def test_switching_people_back_on_is_held_to_the_plan(self):
        """Off, add others, back on: the way past the limit the review found."""
        school = self.school("rejoin")
        year = AcademicYear.objects.create(school=school, name="2083", start_date="2083-01-01", end_date="2083-12-30")
        klass = ClassInfo.objects.create(school=school, academic_year=year, education_level=2, grade=4)
        small = Plan.objects.create(code="tiny2", name="Tiny", max_students=1, max_staff=1)
        PlanPrice.objects.create(plan=small, months=12, amount=100)
        self.subscribe(school, small)

        def student(name, status):
            return Student.objects.create(
                first_name=name, last_name="Pun", birth_date="2070-01-01", gender=2, location="Dang",
                class_info=klass, academic_year=year, status=status,
                guardian_info=StudentGuardianInfo.objects.create(father_name="F", mother_name="M", guardian_contact="9800000000"),
            )

        Student.objects.filter(class_info=klass).delete()
        student("Kept", 1)
        dropped = student("Dropped", 3)
        admin = self.admin(school)
        # running again: refused while the one place is taken
        refused = admin.put("/api/students", {"id": dropped.id, "school": school.id, "status": 1}, format="json")
        self.assertEqual(refused.status_code, 403, refused.content)
        self.assertEqual(refused.json()["code"], "plan_limit")
        dropped.refresh_from_db()
        self.assertEqual(dropped.status, 3)
        # other edits to someone outside the count are not refused
        self.assertEqual(
            admin.put("/api/students", {"id": dropped.id, "school": school.id, "location": "Rolpa"}, format="json").status_code,
            200,
        )
        # promoting dropped-out students back to running is the same thing
        promoted = admin.put("/api/students", {
            "school": school.id, "students": [dropped.id], "from": klass.id, "to": klass.id,
            "from_status": 3, "to_status": 1,
        }, format="json")
        self.assertEqual(promoted.status_code, 403, promoted.content)
        dropped.refresh_from_db()
        self.assertEqual(dropped.status, 3)
        # with room again it goes through
        Plan.objects.filter(pk=small.pk).update(max_students=2)
        cache.clear()
        allowed = admin.put("/api/students", {"id": dropped.id, "school": school.id, "status": 1}, format="json")
        self.assertEqual(allowed.status_code, 200, allowed.content)

        # staff: departed, then employed again
        role = StaffRole.objects.create(role="Teacher")
        Staff.objects.create(school=school, role=role, first_name="On", last_name="Duty",
                             primary_contact="9800000000", location="Test")
        gone = Staff.objects.create(school=school, role=role, first_name="Gone", last_name="Away", status=2,
                                    primary_contact="9800000000", location="Test")
        back = admin.put("/api/staffs", {"id": gone.id, "school": school.id, "status": 1}, format="json")
        self.assertEqual(back.status_code, 403, back.content)
        self.assertEqual(back.json()["limit"], "staff")
        gone.refresh_from_db()
        self.assertEqual(gone.status, 2)

    def test_the_mobile_app_follows_the_grant_and_the_licence(self):
        from mobileapi.auth import school_takes_app
        from mobileapi.errors import MobileError
        from mobileapi.views.base import school_for_code

        school = self.school("mobile")
        school.app_code = "LIC1"
        school.save()
        self.assertFalse(school_takes_app(school))
        self.subscribe(school, self.premium)
        self.assertTrue(school_takes_app(school))
        self.assertEqual(school_for_code("LIC1"), school)
        Subscription.objects.filter(school=school).update(
            starts_on=TODAY - timedelta(days=90), ends_on=TODAY - timedelta(days=GRACE_DAYS + 1)
        )
        with self.assertRaises(MobileError) as raised:
            school_for_code("LIC1")
        self.assertEqual(raised.exception.error_code, "school_lapsed")

    def test_a_signed_in_phone_is_told_why_and_keeps_its_session(self):
        from mobileapi.models import AppSession
        from mobileapi.tests.helpers import session_token

        school = self.school("phone")
        school.app_code = "LIC2"
        school.save()
        self.subscribe(school, self.premium)
        token = session_token(AppSession.ADMIN, school.account, school)
        phone = APIClient()
        phone.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(phone.get("/api/mobile/v1/me").status_code, 200)
        Subscription.objects.filter(school=school).update(
            starts_on=TODAY - timedelta(days=90), ends_on=TODAY - timedelta(days=GRACE_DAYS + 1)
        )
        refused = phone.get("/api/mobile/v1/me")
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["error"]["code"], "school_lapsed")
        self.assertTrue(AppSession.objects.filter(school=school, revoked_at__isnull=True).exists())


class ProviderApiTests(LicensingCase):
    def test_plans_are_made_edited_and_retired(self):
        provider = self.provider()
        made = provider.post("/licensing/plans", {
            "name": "Village", "code": "village", "max_students": 150, "trial_days": 14,
            "prices": {"12": "18,000", "1": "2000"}, "modules": ["exams", "library"],
        }, format="json")
        self.assertEqual(made.status_code, 200, made.content)
        plan = made.json()["plan"]
        self.assertEqual(plan["prices"], {"1": "2000.00", "12": "18000.00"})
        self.assertEqual(plan["modules"], ["exams", "library"])
        self.assertEqual(provider.post("/licensing/plans", {"name": "Village", "code": "v2", "prices": {"12": 1}}, format="json").status_code, 409)
        self.assertEqual(provider.post("/licensing/plans", {"name": "No price", "code": "np"}, format="json").status_code, 400)
        self.assertEqual(provider.delete(f"/licensing/plans?id={plan['id']}").json()["outcome"], "deleted")
        self.subscribe(self.school("on-standard"), self.standard)
        self.assertEqual(provider.delete(f"/licensing/plans?id={self.standard.id}").json()["outcome"], "retired")
        self.assertFalse(Plan.objects.get(pk=self.standard.pk).is_active)

    def test_a_school_through_trial_paid_plan_and_payments(self):
        provider = self.provider()
        school = self.school("journey")
        quote = provider.post("/licensing/quote", {"plan": self.premium.id, "trial": True, "trial_days": 14,
                                                   "starts_on": bs(TODAY)}, format="json").json()
        self.assertEqual((quote["total"], quote["ends_on"]), ("0.00", bs(TODAY + timedelta(days=13))))
        trial = provider.post("/licensing/subscriptions", {"school": school.id, "plan": self.premium.id, "trial": True,
                                                           "trial_days": 14, "starts_on": bs(TODAY)}, format="json")
        self.assertEqual(trial.status_code, 200, trial.content)
        self.assertIn("mobile_app", granted_modules([school.id])[school.id])
        again = provider.post("/licensing/subscriptions", {"school": school.id, "plan": self.premium.id, "trial": True,
                                                           "starts_on": bs(TODAY + timedelta(days=20))}, format="json")
        self.assertEqual(again.status_code, 409)
        # the paid plan from the day after the trial
        paid = provider.post("/licensing/subscriptions", {
            "school": school.id, "plan": self.standard.id, "months": 12, "discount": "5000",
            "starts_on": bs(TODAY + timedelta(days=14)),
        }, format="json")
        self.assertEqual(paid.status_code, 200, paid.content)
        sub = paid.json()["subscription"]
        self.assertEqual(sub["total"], "55000.00")
        overlap = provider.post("/licensing/subscriptions", {"school": school.id, "plan": self.starter.id, "months": 1,
                                                             "starts_on": bs(TODAY + timedelta(days=30))}, format="json")
        self.assertEqual(overlap.status_code, 409)
        # payments
        pay = "/licensing/payments"
        self.assertEqual(provider.post(pay, {"subscription": sub["id"], "amount": "60000"}, format="json").status_code, 409)  # more than owed
        self.assertEqual(provider.post(pay, {"subscription": trial.json()["subscription"]["id"], "amount": "1"},
                                       format="json").status_code, 409)  # a trial owes nothing
        payment = provider.post(pay, {"subscription": sub["id"], "amount": "25000", "method": "bank", "reference": "TX-1"}, format="json")
        self.assertEqual(payment.status_code, 200, payment.content)
        detail = provider.get(f"/licensing/schools?school={school.id}").json()
        self.assertEqual((detail["billed"], detail["paid"], detail["balance"]), ("55000.00", "25000.00", "30000.00"))
        # a subscription with payments is not cancelled under them
        cancel = "/licensing/subscriptions/cancel"
        self.assertEqual(provider.post(cancel, {"id": sub["id"], "reason": "x"}, format="json").status_code, 409)
        payment_id = payment.json()["payment"]["id"]
        self.assertEqual(provider.post("/licensing/payments/void", {"id": payment_id}, format="json").status_code, 400)
        provider.post("/licensing/payments/void", {"id": payment_id, "reason": "bounced"}, format="json")
        self.assertEqual(provider.post(cancel, {"id": sub["id"], "reason": "school closed"}, format="json").status_code, 200)

    def test_the_list_says_where_each_school_stands(self):
        school = self.school("listed")
        self.subscribe(school, self.starter, end=TODAY + timedelta(days=3))
        self.school("legacy-listed")
        rows = {row["school"]["name"]: row for row in self.provider().get("/licensing/schools").json()}
        mine = rows["Licence School listed"]
        self.assertEqual((mine["licence"]["state"], mine["licence"]["plan"]["code"], mine["managed"]), ("near", "starter", True))
        self.assertFalse(rows["Licence School legacy-listed"]["managed"])

    def test_only_the_provider_reaches_it(self):
        school = self.school("not-provider")
        admin = self.admin(school)
        for path in ("/licensing/catalog", "/licensing/schools", "/licensing/requests"):
            self.assertIn(admin.get(path).status_code, (401, 403), path)
        self.assertIn(APIClient().get("/licensing/mine").status_code, (401, 403))


class SchoolSideTests(LicensingCase):
    def test_a_school_sees_its_plan_and_asks_for_another(self):
        school = self.school("asks")
        self.subscribe(school, self.starter, end=TODAY + timedelta(days=10))
        admin = self.admin(school)
        mine = admin.get("/licensing/mine").json()
        self.assertEqual(mine["licence"]["plan"]["code"], "starter")
        self.assertEqual(mine["current"]["plan_name"], "Starter")
        self.assertEqual({p["code"] for p in mine["plans"]}, {"starter", "standard", "premium", "enterprise"})
        self.assertIn("usage", mine)
        # what it has (the plan's) apart from what it could add (the catalog)
        self.assertEqual({m["code"] for m in mine["granted"]}, {"exams"})
        self.assertIn("yearly_amount", mine["modules"][0])

        asked = admin.post("/licensing/mine/requests", {"plan": self.premium.id, "months": 12, "message": "Need the app"}, format="json")
        self.assertEqual(asked.status_code, 200, asked.content)
        self.assertEqual(admin.post("/licensing/mine/requests", {"plan": self.standard.id, "months": 12}, format="json").status_code, 409)
        provider = self.provider()
        waiting = provider.get("/licensing/requests").json()
        self.assertEqual([r["school"] for r in waiting], [school.id])
        # the provider makes it: the request is done, linked to what was made
        made = provider.post("/licensing/subscriptions", {
            "school": school.id, "plan": self.premium.id, "months": 12, "request": waiting[0]["id"],
            "starts_on": bs(TODAY + timedelta(days=11)),
        }, format="json")
        self.assertEqual(made.status_code, 200, made.content)
        req = PlanRequest.objects.get(pk=waiting[0]["id"])
        self.assertEqual((req.status, req.subscription_id), (PlanRequest.DONE, made.json()["subscription"]["id"]))

    def test_declined_and_withdrawn(self):
        school, other = self.school("declined"), self.school("other")
        admin = self.admin(school)
        req = admin.post("/licensing/mine/requests", {"plan": self.premium.id, "months": 12}, format="json").json()["request"]
        provider = self.provider()
        self.assertEqual(provider.post("/licensing/requests/decline", {"id": req["id"]}, format="json").status_code, 400)
        provider.post("/licensing/requests/decline", {"id": req["id"], "answer": "Talk to us first"}, format="json")
        self.assertEqual(admin.get("/licensing/mine").json()["requests"][0]["answer"], "Talk to us first")
        again = admin.post("/licensing/mine/requests", {"plan": self.premium.id, "months": 6}, format="json").json()["request"]
        # another school cannot withdraw it
        withdraw = "/licensing/mine/requests/withdraw"
        self.assertEqual(self.admin(other).post(withdraw, {"id": again["id"]}, format="json").status_code, 404)
        self.assertEqual(admin.post(withdraw, {"id": again["id"]}, format="json").status_code, 200)

    def test_a_private_or_retired_plan_cannot_be_asked_for(self):
        admin = self.admin(self.school("private"))
        Plan.objects.filter(pk=self.premium.pk).update(is_public=False)
        self.assertEqual(admin.post("/licensing/mine/requests", {"plan": self.premium.id, "months": 12}, format="json").status_code, 400)


class SchoolFormTests(LicensingCase):
    def form(self, tag, **extra):
        return {
            "name": f"Form School {tag}", "address": "Test address", "estd_date": "2080-01-01",
            "pan_no": "123", "email": f"{tag}@example.com", "economic_year": self.ey.id,
            "account": {"username": f"form-{tag}", "password": "Strong@Pass2083"},
            **extra,
        }

    def test_a_new_school_starts_on_the_plan_chosen(self):
        provider = self.provider()
        added = provider.post("/api/admins", self.form(
            "plan", licence={"plan": self.standard.id, "months": 12, "starts_on": bs(TODAY)},
            uses_hostel=True,  # a tick a plan school does not get
        ), format="json")
        self.assertEqual(added.status_code, 200, added.content)
        school = SchoolAdmin.objects.get(name="Form School plan")
        self.assertEqual(granted_modules([school.id])[school.id], {"exams", "payroll", "accounting", "library"})
        self.assertEqual(school.renew_date, bs(dates.term_end(TODAY, 12)))
        self.assertEqual(added.json()["school"]["plan_name"], "Standard")
        # the plan gives accounting, so the school has its first books period
        self.assertTrue(AccountingEconomicYear.objects.filter(school=school, closed=False).exists())

    def test_every_tick_as_the_form_sends_it(self):
        # the browser sends every facility, accounting ticked: this used to fail
        # on a remark too long for its column
        flags = {flag: True for flag in CODE_OF_FLAG}
        added = self.provider().post("/api/admins", self.form(
            "ticked", renew_date=bs(TODAY + timedelta(days=100)), licence={"plan": "custom"}, **flags,
        ), format="json")
        self.assertEqual(added.status_code, 200, added.content)
        school = SchoolAdmin.objects.get(name="Form School ticked")
        self.assertEqual(granted_modules([school.id])[school.id], set(CODE_OF_FLAG.values()))
        self.assertTrue(AccountingEconomicYear.objects.filter(school=school, closed=False).exists())

    def test_a_new_school_on_a_free_trial(self):
        added = self.provider().post("/api/admins", self.form(
            "trial", licence={"plan": self.premium.id, "trial": True, "trial_days": 21},
        ), format="json")
        self.assertEqual(added.status_code, 200, added.content)
        school = SchoolAdmin.objects.get(name="Form School trial")
        sub = Subscription.objects.get(school=school)
        self.assertTrue(sub.is_trial)
        self.assertEqual(sub.ends_on - sub.starts_on, timedelta(days=20))

    def test_without_a_plan_the_ticks_and_the_renew_date(self):
        added = self.provider().post("/api/admins", self.form(
            "custom", renew_date=bs(TODAY + timedelta(days=100)), uses_exams=True, uses_hostel=True,
            uses_payroll=False, uses_accounting=False, uses_library=False, uses_inventory=False,
        ), format="json")
        self.assertEqual(added.status_code, 200, added.content)
        school = SchoolAdmin.objects.get(name="Form School custom")
        sub = Subscription.objects.get(school=school)
        self.assertIsNone(sub.plan_id)
        self.assertEqual(set(SubscriptionAddon.objects.filter(subscription=sub).values_list("module_id", flat=True)),
                         {"exams", "hostel"})
        self.assertEqual(granted_modules([school.id])[school.id], {"exams", "hostel"})

    def test_editing_a_school_on_a_subscription_leaves_its_facilities(self):
        school = self.school("edit")
        self.subscribe(school, self.starter)
        renew = SchoolAdmin.objects.get(pk=school.pk).renew_date
        response = self.provider().put("/api/admins", {
            "id": school.id, "slogan": "A new slogan here", "uses_hostel": True, "renew_date": "2099-01-01",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        school.refresh_from_db()
        self.assertEqual((school.slogan, school.renew_date), ("A new slogan here", renew))
        self.assertEqual(granted_modules([school.id])[school.id], {"exams"})


class ExistingSchoolsMigrationTests(LicensingCase):
    def test_each_school_keeps_what_it_has_as_a_custom_subscription(self):
        record = import_module("licensing.migrations.0003_existing_schools").record
        kept = self.school("before", renew_date=bs(TODAY + timedelta(days=200)), hostel=True)
        far = self.school("far", renew_date=bs(TODAY + timedelta(days=900)))
        self.unreadable_renew_date(self.school("unreadable"))
        record(django_apps, None)
        sub = Subscription.objects.get(school=kept)
        self.assertIsNone(sub.plan_id)
        self.assertEqual(sub.ends_on, TODAY + timedelta(days=200))
        self.assertEqual(set(SubscriptionAddon.objects.filter(subscription=sub).values_list("module_id", flat=True)),
                         granted_modules([kept.id])[kept.id])
        self.assertEqual(Subscription.objects.get(school=far).starts_on, TODAY)
        self.assertFalse(Subscription.objects.filter(school__name="Licence School unreadable").exists())
        self.assertEqual(licence_of(kept.id).state, "current")
        before = granted_modules([kept.id])[kept.id]
        refresh_school(kept.id)
        self.assertEqual(granted_modules([kept.id])[kept.id], before)
