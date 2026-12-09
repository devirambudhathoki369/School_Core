"""Card readers: who may register one, and who sees a reader's key.

The reader setup screen is the superadmin's (frontend views/rfid/devices/setup).
A school's admin and staff list their own school's readers, but registering
one names its school and its key, so only the superadmin does that. A reader's
key is a secret: anyone holding it, with the serial, can post punches as that
reader, so it is never sent to a school's admin or staff.
"""

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, SuperAdminAuthToken
from account.auth.context import users_context
from account.models import SuperAdminAccount
from main import test_digital_id as fixtures
from main.models.FiscalYears import EconomicYear
from rfid.models.Device import Device

KEY = "reader-secret-2083"


def client_for(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"IGNITE {token.key}")
    return client


@override_settings(ENFORCE_SCHOOL_SCOPE=True, ENFORCE_STAFF_PERMISSIONS=True)
class ReaderRegistrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        year = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-30")
        cls.school = fixtures.DigitalIdTests.school("readers-one", year)
        cls.other = fixtures.DigitalIdTests.school("readers-two", year)
        cls.reader = Device.objects.create(school=cls.school, serial_number="GATE0001", push_comm_key=KEY)

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.addCleanup(users_context.set, None)
        self.admin = client_for(AdminAuthToken.objects.create(user=self.school.account))
        superadmin = SuperAdminAccount.objects.create(username="readers-sa")
        self.superadmin = client_for(SuperAdminAuthToken.objects.create(user=superadmin))

    def test_a_school_admin_lists_its_readers_without_their_keys(self):
        response = self.admin.get("/rfid/devices", {"school": self.school.id})
        self.assertEqual(response.status_code, 200, response.data)
        [row] = response.data
        self.assertEqual(row["serial_number"], "GATE0001")
        self.assertNotIn("push_comm_key", row)
        self.assertNotIn(KEY, str(response.data))

    def test_a_school_admin_cannot_list_another_schools_readers(self):
        response = self.admin.get("/rfid/devices", {"school": self.other.id})
        self.assertIn(response.status_code, (401, 403, 404), response.data)

    def test_a_school_admin_cannot_register_a_reader(self):
        for school in (self.school, self.other):
            with self.subTest(school=school.id):
                response = self.admin.post(
                    "/rfid/devices",
                    {"school": school.id, "serial_number": f"NEW{school.id}", "push_comm_key": "mine"},
                    format="json",
                )
                self.assertIn(response.status_code, (401, 403), response.data)
                self.assertFalse(Device.objects.filter(serial_number=f"NEW{school.id}").exists())

    def test_a_school_admin_cannot_rename_a_reader(self):
        response = self.admin.put("/rfid/devices", {"id": self.reader.id, "alias": "Mine now"}, format="json")
        self.assertIn(response.status_code, (401, 403), response.data)
        self.reader.refresh_from_db()
        self.assertEqual(self.reader.alias, "")

    def test_the_superadmin_registers_and_renames_readers(self):
        response = self.superadmin.post(
            "/rfid/devices", {"school": self.other.id, "serial_number": "GATE0002", "push_comm_key": "k2"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Device.objects.get(serial_number="GATE0002").school_id, self.other.id)
        response = self.superadmin.put("/rfid/devices", {"id": self.reader.id, "alias": "Main gate"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.reader.refresh_from_db()
        self.assertEqual(self.reader.alias, "Main gate")
        # and sees the key it set, to type into the reader
        response = self.superadmin.get("/rfid/devices", {"school": self.school.id})
        self.assertEqual(response.data[0]["push_comm_key"], KEY)


class WrongPushKeyTests(TestCase):
    """Wrong /iclock keys are counted per address and serial."""

    @classmethod
    def setUpTestData(cls):
        year = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-30")
        school = fixtures.DigitalIdTests.school("iclock-keys", year)
        cls.gate = Device.objects.create(school=school, serial_number="GATE0101", push_comm_key="4821")
        cls.side = Device.objects.create(school=school, serial_number="GATE0102", push_comm_key="7730")

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def ping(self, device, key):
        return APIClient().get("/iclock/ping", {"SN": device.serial_number, "pushcommkey": key})

    def test_thirty_wrong_keys_shut_out_that_serial_only(self):
        self.assertEqual(self.ping(self.gate, "4821").status_code, 200)
        for guess in range(30):
            self.assertEqual(self.ping(self.gate, str(guess)).status_code, 403)
        # the right key is refused too while the block lasts: no oracle
        self.assertEqual(self.ping(self.gate, "4821").status_code, 429)
        # a neighbour behind the same address goes on working
        self.assertEqual(self.ping(self.side, "7730").status_code, 200)
