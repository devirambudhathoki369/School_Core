"""People who have left their school lose the portal (auth/standing.py), and
the other holes the security review of 2026-12-08 found in the portal API."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, StaffAuthToken, StudentAuthToken
from account.auth.context import users_context
from account.auth.standing import NOT_AT_SCHOOL
from account.models import StaffAccount, StudentAccount
from main import test_digital_id as fixtures
from main.models.ClassPeriod import ClassPeriod
from main.models.FiscalYears import EconomicYear
from main.models.Staff import Staff, StaffRole
from main.models.Subject import Subject
from main.views.BaseViews import caller_school_ids

PASSWORD = "Standing@2083"
EMPLOYED, DEPARTED, RETIRED, ON_LEAVE = 1, 2, 3, 4
RUNNING, PASSED_OUT, DROPPED_OUT = 1, 2, 3


def client_for(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"IGNITE {token.key}")
    return client


def school_for(account):
    """An admin account signs in only as the admin of a school
    (account/auth/standing.py): give the test's account one."""
    from main.models.FiscalYears import EconomicYear
    from main.models.SchoolAdmin import SchoolAdmin

    year, _ = EconomicYear.objects.get_or_create(
        name="2083/84", defaults={"start_date": "2083-04-01", "end_date": "2084-03-31"}
    )
    return SchoolAdmin.objects.create(
        name=f"School of {account.username}", address="Test address", estd_date="2080-01-01",
        renew_date="2090-01-01", pan_no="123", email=f"{account.username}@example.com",
        account=account, economic_year=year,
    )


@override_settings(ENFORCE_SCHOOL_SCOPE=True, ENFORCE_STAFF_PERMISSIONS=True)
class StandingCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        year = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-30")
        cls.school = fixtures.DigitalIdTests.school("stand-one", year)
        cls.other = fixtures.DigitalIdTests.school("stand-two", year)
        cls.role = StaffRole.objects.create(role="Teacher")

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.addCleanup(users_context.set, None)

    def staff(self, username, school=None, status=EMPLOYED, permissions=()):
        account = StaffAccount.objects.create(username=username, verified=True)
        account.set_password(PASSWORD)
        account.save()
        person = Staff.objects.create(
            account=account, school=school or self.school, role=self.role, status=status,
            first_name=username.title(), last_name="Staff", primary_contact="9800000000",
            location="Test", permissions=list(permissions),
        )
        return account, person

    def student(self, username, status=RUNNING):
        account = StudentAccount.objects.create(username=username, verified=True)
        account.set_password(PASSWORD)
        account.save()
        person = fixtures.DigitalIdTests.student(self.school, username.title(), account)
        person.status = status
        person.save()
        return account, person

    def sign_in(self, path, username):
        return APIClient().post(path, {"username": username, "password": PASSWORD}, format="json")


class StaffStandingTests(StandingCase):
    def test_employed_staff_keep_the_portal(self):
        account, _ = self.staff("stay")
        client = client_for(StaffAuthToken.issue(account))
        self.assertEqual(client.get("/api/classes/periods", {"class_info": self.school.klass.id}).status_code, 404)
        self.assertEqual(self.sign_in("/auth/staff/signin", "stay").status_code, 200)

    def test_departed_staff_lose_their_session_and_cannot_sign_in(self):
        for status, name in ((DEPARTED, "gone"), (RETIRED, "retired"), (ON_LEAVE, "leave")):
            with self.subTest(status=status):
                account, person = self.staff(name)
                token = StaffAuthToken.issue(account)
                other_device = StaffAuthToken.issue(account)
                client = client_for(token)
                Staff.objects.filter(pk=person.pk).update(status=status)
                response = client.get("/api/classes/periods", {"class_info": self.school.klass.id})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["detail"], NOT_AT_SCHOOL)
                # the session is gone, not just refused once
                self.assertFalse(StaffAuthToken.objects.filter(pk__in=[token.pk, other_device.pk]).exists())
                Staff.objects.filter(pk=person.pk).update(status=EMPLOYED)
                self.assertEqual(client.get("/api/classes/periods").status_code, 401)
                Staff.objects.filter(pk=person.pk).update(status=status)
                # a fresh sign-in, with the right password, is told why
                refused = self.sign_in("/auth/staff/signin", name)
                self.assertEqual(refused.status_code, 403)
                self.assertEqual(refused.json()["message"], NOT_AT_SCHOOL)
                self.assertFalse(StaffAuthToken.objects.filter(user=account).exists())
                # and the wrong password still says nothing about the account
                wrong = APIClient().post("/auth/staff/signin", {"username": name, "password": "x"}, format="json")
                self.assertEqual(wrong.status_code, 401)

    def test_a_switched_off_record_or_school_counts_as_gone(self):
        account, person = self.staff("off")
        Staff.objects.filter(pk=person.pk).update(is_active=False)
        self.assertEqual(self.sign_in("/auth/staff/signin", "off").status_code, 403)
        Staff.objects.filter(pk=person.pk).update(is_active=True)
        self.assertEqual(self.sign_in("/auth/staff/signin", "off").status_code, 200)
        type(self.school).objects.filter(pk=self.school.pk).update(is_active=False)
        self.assertEqual(self.sign_in("/auth/staff/signin", "off").status_code, 403)

    def test_restoring_a_session_answers_signed_out(self):
        account, person = self.staff("restore")
        token = StaffAuthToken.issue(account)
        client = APIClient()
        client.cookies["schoolcore"] = token.key
        self.assertEqual(client.get("/auth/staff/obtain").json()["user"]["username"], "restore")
        Staff.objects.filter(pk=person.pk).update(status=DEPARTED)
        self.assertEqual(client.get("/auth/staff/obtain").json(), {"message": "User not found!"})

    def test_scope_helpers_see_only_schools_still_held(self):
        account, person = self.staff("helper", permissions=(505,))
        request = type("Request", (), {})()
        request.auth = StaffAuthToken.issue(account)
        request.user = account
        self.assertEqual(caller_school_ids(request), {self.school.id})
        Staff.objects.filter(pk=person.pk).update(status=DEPARTED)
        del request._caller_school_ids
        self.assertEqual(caller_school_ids(request), set())


class StudentAndAdminStandingTests(StandingCase):
    def test_students_who_left_lose_the_portal(self):
        for status, name in ((PASSED_OUT, "passed"), (DROPPED_OUT, "dropped")):
            with self.subTest(status=status):
                account, person = self.student(name)
                client = client_for(StudentAuthToken.issue(account))
                type(person).objects.filter(pk=person.pk).update(status=status)
                self.assertEqual(client.get("/api/classes/periods", {"class_info": self.school.klass.id}).status_code, 401)
                self.assertEqual(self.sign_in("/auth/student/signin", name).status_code, 403)

    def test_a_running_student_signs_in(self):
        self.student("running")
        self.assertEqual(self.sign_in("/auth/student/signin", "running").status_code, 200)

    def test_the_admin_of_a_switched_off_school_is_refused(self):
        client = client_for(AdminAuthToken.issue(self.other.account))
        self.assertEqual(client.get("/api/courses", {"school": self.other.id}).status_code, 200)
        type(self.other).objects.filter(pk=self.other.pk).update(is_active=False)
        self.assertEqual(client.get("/api/courses", {"school": self.other.id}).status_code, 401)


class TimetableTests(StandingCase):
    def setUp(self):
        super().setUp()
        self.admin = client_for(AdminAuthToken.issue(self.school.account))
        self.mine = Subject.objects.create(school=self.school, class_info=self.school.klass, subject="Maths", credit_hours=4)
        self.theirs = Subject.objects.create(school=self.other, class_info=self.other.klass, subject="Secret", credit_hours=4)
        _, self.teacher = self.staff("teacher")
        _, self.stranger = self.staff("stranger", school=self.other)

    def save(self, teachers, subjects=None, **extra):
        return self.admin.post("/api/classes/periods", {
            "class_info": self.school.klass.id, "academic_year": self.school.year.id, "period_count": 1,
            "subjects": subjects or {"1": self.mine.id}, "teachers": teachers, **extra,
        }, format="json")

    def test_a_timetable_takes_only_the_schools_own_teachers_and_subjects(self):
        refused = self.save({"1": self.stranger.id})
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Period 1", refused.json()["message"])
        self.assertEqual(self.save({"1": self.teacher.id}, {"1": self.theirs.id}).status_code, 400)
        self.assertEqual(self.save({"1": 10 ** 9}).status_code, 400)
        self.assertEqual(self.save({"x": self.teacher.id}).status_code, 400)
        self.assertEqual(self.save({"1": self.teacher.id}, academic_year=self.other.year.id).status_code, 403)
        self.assertFalse(ClassPeriod.objects.exists())
        self.assertEqual(self.save({"1": self.teacher.id}).status_code, 200)

    def test_an_update_is_checked_the_same_way(self):
        self.save({"1": self.teacher.id})
        period = ClassPeriod.objects.get()
        put = lambda body: self.admin.put("/api/classes/periods", {"id": period.id, "class_info": self.school.klass.id, **body}, format="json")
        self.assertEqual(put({"teachers": {"1": self.stranger.id}}).status_code, 400)
        self.assertEqual(put({"id": 10 ** 9}).status_code, 404)
        self.assertEqual(put({"teachers": {"1": self.teacher.id, "2": self.teacher.id}, "period_count": 2}).status_code, 200)

    def test_an_old_timetable_never_reads_back_another_schools_names(self):
        ClassPeriod.objects.create(
            class_info=self.school.klass, academic_year=self.school.year, period_count=2,
            subjects={"1": self.mine.id, "2": self.theirs.id},
            teachers={"1": self.teacher.id, "2": self.stranger.id},
        )
        query = {"class_info": self.school.klass.id, "detailed": 1}
        teachers = self.admin.get("/api/classes/periods", {**query, "teachers": 1}).json()["data"]
        self.assertEqual([t["id"] for t in teachers], [self.teacher.id])
        subjects = self.admin.get("/api/classes/periods", {**query, "subjects": 1}).json()["data"]
        self.assertEqual([s["id"] for s in subjects], [self.mine.id])


class StaffLoginFieldsTests(StandingCase):
    def test_staff_cannot_create_a_login_through_dotted_form_keys(self):
        account, _ = self.staff("clerk", permissions=(201, 204))
        clerk = client_for(StaffAuthToken.issue(account))
        for key in ("account.username", "account[username]", "account"):
            with self.subTest(key=key):
                response = clerk.post("/api/staffs", {
                    "school": self.school.id, "first_name": "New", "last_name": "Hire", "gender": 1,
                    "primary_contact": "9800000001", "location": "Test", "role": self.role.id,
                    key: "sneaky", "account.password": PASSWORD,
                }, format="multipart")
                self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(StaffAccount.objects.filter(username="sneaky").exists())
