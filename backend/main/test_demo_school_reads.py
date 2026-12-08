"""Every read endpoint, on a whole school's worth of real-shaped data, for every role.

The other route tests (test_endpoint_security, test_input_validation) call each
endpoint on an empty school, so a handler's own work -- its joins, sums and
report shapes -- mostly never runs there. Here the demo seed (a full year of
fees, receipts, attendance, results, hostel, library, canteen and inventory)
is in place, and each GET is called the way the screens call it: by the
school admin, by a member of staff holding every permission, by a teacher, by
the accountant, by a student and by the provider. Any answer of 500 or above
is a fault, and all of them are reported together.
"""

import socket
from io import StringIO
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, StaffAuthToken, StudentAuthToken, SuperAdminAuthToken
from account.auth.context import users_context
from account.models import StaffAccount, StudentAccount, SuperAdminAccount
from accounting.models.AccountingEconomicYear import AccountingEconomicYear
from main.constants.staff_permissions import STAFF_PERMISSIONS
from main.models.ClassInfo import ClassInfo
from main.models.exams.Exam import Exam
from main.models.SchoolAdmin import SchoolAdmin
from main.models.Staff import Staff
from main.models.Student import Student
from main.models.Subject import Subject
from main.test_endpoint_security import protected_routes

PASSWORD = "Demo-reads-2083"


def every_permission():
    ids = set()
    for methods in STAFF_PERMISSIONS.values():
        for needed in methods.values():
            if isinstance(needed, tuple):
                ids.update(needed)
    return sorted(ids)


@override_settings(ENFORCE_SCHOOL_SCOPE=True, ENFORCE_ORIGIN_CHECK=True, ENFORCE_STAFF_PERMISSIONS=True)
class DemoSchoolReadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_school", password=PASSWORD, stdout=StringIO())
        cls.school = SchoolAdmin.objects.get()
        cls.student = Student.objects.get(account__username="student")
        cls.class_info = cls.student.class_info
        cls.teacher = Staff.objects.get(account__username="teacher")
        cls.accountant = Staff.objects.get(account__username="accountant")
        everything = Staff.objects.filter(school=cls.school).exclude(pk__in=[cls.teacher.pk, cls.accountant.pk]).first()
        everything.account = StaffAccount.objects.create_user(username="all-permissions", password=PASSWORD)
        everything.permissions = every_permission()
        everything.save(update_fields=["account", "permissions"])
        cls.everything = everything
        provider = SuperAdminAccount.objects.get()
        cls.tokens = {
            "admin": ("AdminTokenAuthentication", AdminAuthToken.issue(cls.school.account).key),
            "staff with every permission": ("StaffTokenAuthentication", StaffAuthToken.issue(everything.account).key),
            "teacher": ("StaffTokenAuthentication", StaffAuthToken.issue(cls.teacher.account).key),
            "accountant": ("StaffTokenAuthentication", StaffAuthToken.issue(cls.accountant.account).key),
            "student": ("StudentTokenAuthentication", StudentAuthToken.issue(cls.student.account).key),
            "provider": ("SuperAdminTokenAuthentication", SuperAdminAuthToken.objects.create(user=provider).key),
        }
        exam = Exam.objects.filter(school=cls.school).order_by("id").first()
        subject = Subject.objects.filter(class_info=cls.class_info).order_by("id").first()
        cls.named = {
            "class_info": cls.class_info.pk,
            "academic_year": cls.class_info.academic_year_id,
            "economic_year": cls.school.economic_year_id,
            "accounting_economic_year": AccountingEconomicYear.objects.filter(school=cls.school).first().pk,
            "exam": exam.pk if exam else "",
            "subject": subject.pk if subject else "",
            "staff": cls.teacher.pk,
            "student": cls.student.pk,
        }

    def setUp(self):
        self.addCleanup(users_context.set, None)
        # Nothing here may reach the outside world: not the GPS provider whose
        # login sits in creds/ on a developer's machine, nor SMS or push.
        no_config = mock.patch.dict("os.environ", {"BUS_TRACKING_CONFIG_FILE": "/nonexistent/bus_tracking.json"})
        no_config.start()
        self.addCleanup(no_config.stop)
        connect = socket.socket.connect

        def local_only(sock, address):
            host = address[0] if isinstance(address, tuple) else address
            if isinstance(host, str) and host not in ("127.0.0.1", "::1", "localhost") and not host.startswith("/"):
                raise OSError(f"no network in tests: {host}")
            return connect(sock, address)

        guard = mock.patch("socket.socket.connect", local_only)
        guard.start()
        self.addCleanup(guard.stop)

    def params_for(self, role):
        """What a screen of this role sends: its school, then the records it works on."""
        base = {"school": self.school.pk}
        if role == "provider":
            return [{}, base]
        named = dict(base, **self.named)
        if role == "student":
            named.pop("staff")
        if role == "teacher":
            # a teacher reaches only the classes on their timetable
            named.pop("class_info")
            named.pop("subject")
        return [base, named, dict(named, as_options="true", page=1)]

    def test_every_read_answers_without_a_server_error(self):
        faults, calls = [], 0
        for path, method, view in protected_routes():
            if method != "get" or "<" in path:
                continue
            accepted = {auth.__name__ for auth in view.authentication_classes}
            for role, (auth, key) in self.tokens.items():
                if auth not in accepted:
                    continue
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION=f"IGNITE {key}")
                for params in self.params_for(role):
                    cache.clear()  # no call spends another's throttle quota
                    try:
                        response = client.get(path, params)
                        status = response.status_code
                    except Exception as error:  # noqa: BLE001 -- every fault is listed below
                        status, response = repr(error)[:200], None
                    calls += 1
                    if not isinstance(status, int) or status >= 500:
                        faults.append(f"{status} GET {path} as {role} with {sorted(params)}")
        print(f"\nDemo school reads: {calls} calls")
        self.assertEqual(faults, [], "\n" + "\n".join(faults))
