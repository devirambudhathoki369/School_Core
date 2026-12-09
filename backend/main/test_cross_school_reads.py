"""No read shows one school another school's records, whatever ids it sends.

Two full demo schools sit side by side. Every text a person could recognise in
the second one (its people's names, subjects, books, ledgers, rooms, items,
notices) carries a marker. The first school's admin, and a member of its staff
holding every permission, then call every GET endpoint the way its screens do,
with each record id the endpoint reads swapped, one at a time, for one of the
second school's. The marker must never come back.

test_endpoint_security covers the `school` a request names; this covers the
ids, where a handler that looks a row up by id alone would answer for any
school. Library guest schools are left out on purpose: a library lends to the
schools it names (library.methods.guestSchools), and none is named here.
"""

import inspect
import re
import socket
from io import StringIO
from unittest import mock

from django.apps import apps
from django.core.cache import cache
from django.core.management import call_command
from django.db.models import CharField, TextField
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, StaffAuthToken
from account.auth.context import users_context
from account.models import StaffAccount
from main.models.SchoolAdmin import SchoolAdmin
from main.models.Staff import Staff
from main.test_demo_school_reads import PASSWORD, every_permission
from main.test_endpoint_security import protected_routes

MARKER = "Zzleak"

# (model, its text fields to mark, how its school is reached)
MARKED = [
    ("main.Student", ("first_name", "last_name"), "class_info__school"),
    ("main.StudentGuardianInfo", ("father_name", "mother_name"), "student__class_info__school"),
    ("main.Staff", ("first_name", "last_name"), "school"),
    ("main.Subject", ("subject",), "school"),
    ("main.Exam", ("name",), "school"),
    ("main.FeeTitle", ("title",), "school"),
    ("main.Notice", ("title",), "school"),
    ("main.CalendarEvent", ("description",), "school"),
    ("main.Homework", ("title",), "school"),
    ("main.BusStation", ("station",), "school"),
    ("main.InventoryCategory", ("name",), "school"),
    ("main.InventoryItem", ("name",), "school"),
    ("hostel.Hostel", ("name",), "school"),
    ("hostel.HostelBlock", ("name",), "hostel__school"),
    ("hostel.HostelRoomType", ("name",), "hostel__school"),
    ("hostel.HostelRoom", ("room_no",), "hostel__school"),
    ("library.Library", ("name",), "school"),
    ("library.Book", ("title",), "school"),
    ("canteen.CanteenCategory", ("name",), "school"),
    ("canteen.CanteenItem", ("name",), "school"),
    ("accounting.AccountingLedger", ("name",), "school"),
]

# The record a request key names, for the keys whose meaning is fixed.
KEY_MODELS = {
    "class_info": ["main.ClassInfo"], "class": ["main.ClassInfo"], "class_id": ["main.ClassInfo"],
    "student": ["main.Student"], "student_id": ["main.Student"],
    "staff": ["main.Staff"], "staff_id": ["main.Staff"], "teacher": ["main.Staff"],
    "subject": ["main.Subject"], "exam": ["main.Exam"], "title": ["main.FeeTitle"],
    "academic_year": ["main.AcademicYear"], "section": ["main.Section"],
    "notice": ["main.Notice"], "homework": ["main.Homework"],
    "bus_station": ["main.BusStation"], "station": ["main.BusStation"],
    "category": ["main.InventoryCategory", "canteen.CanteenCategory"],
    "item": ["main.InventoryItem", "canteen.CanteenItem"],
    "hostel": ["hostel.Hostel"], "block": ["hostel.HostelBlock"], "room_type": ["hostel.HostelRoomType"],
    "room": ["hostel.HostelRoom"], "bed": ["hostel.HostelBed"],
    "library": ["library.Library"], "book": ["library.Book"],
    "ledger": ["accounting.AccountingLedger"],
    "accounting_economic_year": ["accounting.AccountingEconomicYear"],
}
# A bare id could be any record: each marked kind is tried.
GENERIC_KEYS = ("id", "pk", "ids", "ids[]")
READS = re.compile(r"""(?:query_params|GET|params)\.(?:get|getlist)\(\s*["']([A-Za-z_\[\]]+)["']""")


def keys_read_by(view):
    try:
        source = inspect.getsource(view)
    except (OSError, TypeError):
        return set()
    return set(READS.findall(source))


@override_settings(ENFORCE_SCHOOL_SCOPE=True, ENFORCE_ORIGIN_CHECK=True, ENFORCE_STAFF_PERMISSIONS=True)
class CrossSchoolReadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_school", password=PASSWORD, stdout=StringIO())
        call_command(
            "seed_demo_school", password=PASSWORD, beside_existing=True, login_prefix="other-",
            school_name="Other Secondary School", admin_username="otherschool", seed=2084, stdout=StringIO(),
        )
        cls.mine = SchoolAdmin.objects.get(account__username="demoschool")
        cls.theirs = SchoolAdmin.objects.get(account__username="otherschool")
        for label, fields, path in MARKED:
            model = apps.get_model(label)
            for row in model.objects.filter(**{path: cls.theirs}):
                for name in fields:
                    field = model._meta.get_field(name)
                    if isinstance(field, (CharField, TextField)):
                        setattr(row, name, f"{MARKER}{row.pk}"[: field.max_length or 255])
                row.save(update_fields=list(fields))
        everything = Staff.objects.filter(school=cls.mine, account__isnull=True).first()
        everything.account = StaffAccount.objects.create_user(username="all-permissions", password=PASSWORD)
        everything.permissions = every_permission()
        everything.save(update_fields=["account", "permissions"])
        cls.tokens = {
            "admin": ("AdminTokenAuthentication", AdminAuthToken.issue(cls.mine.account).key),
            "staff with every permission": ("StaffTokenAuthentication", StaffAuthToken.issue(everything.account).key),
        }
        cls.their_ids = {}
        for labels in KEY_MODELS.values():
            for label in labels:
                cls.their_ids.setdefault(label, cls.first_of_theirs(label))

    @classmethod
    def first_of_theirs(cls, label):
        model = apps.get_model(label)
        path = next((p for m, _f, p in MARKED if m == label), None) or {
            "main.ClassInfo": "school", "main.AcademicYear": "school", "main.Section": "school",
            "hostel.HostelBed": "room__hostel__school",
            "accounting.AccountingEconomicYear": "school",
        }[label]
        return model.objects.filter(**{path: cls.theirs}).order_by("pk").values_list("pk", flat=True).first()

    def setUp(self):
        self.addCleanup(users_context.set, None)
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

    def probes(self, view):
        """(key, their id) pairs for every record id this view reads."""
        pairs = []
        for key in sorted(keys_read_by(view)):
            if key in GENERIC_KEYS:
                labels = sorted({label for label, *_ in MARKED})
            else:
                labels = KEY_MODELS.get(key, ())
            for label in labels:
                their_id = self.their_ids.get(label) or self.first_of_theirs(label)
                if their_id:
                    pairs.append((key, their_id))
        return pairs

    def test_the_marker_shows_where_it_should(self):
        """The control: the other school reads its own staff and sees it, so a
        leak would show too."""
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"IGNITE {AdminAuthToken.issue(self.theirs.account).key}")
        response = client.get("/api/staffs", {"school": self.theirs.pk})
        self.assertEqual(response.status_code, 200)
        self.assertIn(MARKER, response.content.decode())

    def test_no_read_answers_with_another_schools_records(self):
        self.assertTrue(apps.get_model("main.Student").objects.filter(first_name__startswith=MARKER).exists())
        leaks, calls = [], 0
        for path, method, view in protected_routes():
            if method != "get" or "<" in path:
                continue
            accepted = {auth.__name__ for auth in view.authentication_classes}
            probes = self.probes(view)
            for role, (auth, key) in self.tokens.items():
                if auth not in accepted:
                    continue
                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION=f"IGNITE {key}")
                for name, their_id in probes:
                    cache.clear()
                    params = {"school": self.mine.pk, name: their_id}
                    try:
                        response = client.get(path, params)
                    except Exception:  # noqa: BLE001 -- a crash is test_demo_school_reads' to report
                        continue
                    calls += 1
                    body = response.content.decode("utf-8", "replace")
                    if MARKER in body:
                        leaks.append(f"{response.status_code} GET {path} as {role} with {name}={their_id}")
        print(f"\nCross-school reads: {calls} calls")
        self.assertGreater(calls, 100)
        self.assertEqual(leaks, [], "\n" + "\n".join(leaks))
