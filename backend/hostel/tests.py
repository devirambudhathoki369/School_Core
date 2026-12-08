"""The hostel: setting it up, who lives where, and the day-to-day registers.

Two rules hold everything else up -- a student lives in one place at a time,
a bed holds one student at a time -- and a third keeps the rows honest: an
allocation's bed is in its room, its room is in its hostel, and its hostel is
the school's own.
"""

import unittest

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, SuperAdminAuthToken
from account.auth.context import users_context
from account.models import AdminAccount, SuperAdminAccount
from main.methods.schoolModules import set_school_modules
from main.models.ClassInfo import ClassInfo
from main.models.FiscalYears import AcademicYear, EconomicYear
from main.models.SchoolAdmin import SchoolAdmin
from main.models.Student import Student, StudentGuardianInfo

from .constants import ALLOC_ACTIVE, ALLOC_TRANSFERRED, ALLOC_VACATED
from .models import (
    Hostel,
    HostelAllocation,
    HostelAttendance,
    HostelBed,
    HostelBlock,
    HostelComplaint,
    HostelMessMenu,
    HostelRoom,
    HostelRoomType,
)


def client_for(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"IGNITE {token.key}")
    return client


class HostelCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ey = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-31")
        cls.school = cls.make_school("one")
        cls.other = cls.make_school("two")
        cls.students = [cls.student(cls.school, f"Boarder{n}") for n in range(5)]
        cls.outsider = cls.student(cls.other, "Outsider")

    @classmethod
    def make_school(cls, tag, hostel=True):
        school = SchoolAdmin.objects.create(
            name=f"Hostel school {tag}", address="Test", estd_date="2080-01-01", renew_date="2090-01-01",
            pan_no="1", email=f"hostel-{tag}@example.com",
            account=AdminAccount.objects.create(username=f"hostel-{tag}"), economic_year=cls.ey,
        )
        school.year = AcademicYear.objects.create(school=school, name="2083", start_date="2083-01-01", end_date="2083-12-30")
        school.klass = ClassInfo.objects.create(school=school, academic_year=school.year, education_level=2, grade=8)
        if hostel:
            set_school_modules(school, {"hostel": True})
        return school

    @classmethod
    def student(cls, school, name):
        return Student.objects.create(
            first_name=name, last_name="Rai", birth_date="2070-01-01", gender=1, location="Ilam",
            class_info=school.klass, academic_year=school.year,
            guardian_info=StudentGuardianInfo.objects.create(father_name="F", mother_name="M", guardian_contact="9800000000"),
        )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.addCleanup(users_context.set, None)
        self.admin = client_for(AdminAuthToken.issue(self.school.account))
        self.hostel = Hostel.objects.create(school=self.school, name="Boys hostel", hostel_type=1)
        self.block = HostelBlock.objects.create(hostel=self.hostel, name="East wing")
        self.double = HostelRoomType.objects.create(hostel=self.hostel, name="Two-seater", bed_count=2,
                                                    monthly_fee=4500, admission_fee=2000, security_deposit=3000)
        self.room = self.room_of(self.hostel, "101", capacity=2)
        self.room2 = self.room_of(self.hostel, "102", capacity=2)
        self.theirs = Hostel.objects.create(school=self.other, name="Their hostel")
        self.their_room = self.room_of(self.theirs, "T1", capacity=2)

    def room_of(self, hostel, number, capacity):
        room = HostelRoom.objects.create(hostel=hostel, room_no=number, capacity=capacity,
                                         room_type=self.double if hostel == self.hostel else None)
        HostelBed.objects.bulk_create([HostelBed(room=room, bed_no=str(n + 1)) for n in range(capacity)])
        return room

    def call(self, method, path, data=None, client=None):
        cache.clear()
        data = dict(data or {})
        if method == "get":
            return (client or self.admin).get(f"/hostel/{path}", data)
        if method == "delete":
            from urllib.parse import urlencode
            return (client or self.admin).delete(f"/hostel/{path}?{urlencode(data)}")
        return getattr(client or self.admin, method)(f"/hostel/{path}", data, format="json")

    def admit(self, students, room=None, **extra):
        return self.call("post", "allocations", {
            "school": self.school.id, "hostel": self.hostel.id, "room": (room or self.room).id,
            "academic_year": self.school.year.id, "students": [s.id for s in students], **extra,
        })


class SetupTests(HostelCase):
    def test_a_hostel_its_room_types_rooms_and_beds_are_set_up_through_the_api(self):
        response = self.call("post", "hostels", {"school": self.school.id, "name": "Girls hostel", "hostel_type": 2})
        self.assertEqual(response.status_code, 200, response.content)
        girls = Hostel.objects.get(school=self.school, name="Girls hostel")
        response = self.call("post", "room-types", {"school": self.school.id, "hostel": girls.id, "name": "Three-seater",
                                                    "bed_count": 3, "monthly_fee": "5000"})
        self.assertEqual(response.status_code, 200, response.content)
        three = HostelRoomType.objects.get(hostel=girls)
        response = self.call("post", "rooms", {"school": self.school.id, "hostel": girls.id, "room_no": "G1",
                                               "room_type": three.id})
        self.assertEqual(response.status_code, 200, response.content)
        room = HostelRoom.objects.get(hostel=girls)
        self.assertEqual(room.capacity, 3)
        self.assertEqual(sorted(HostelBed.objects.filter(room=room).values_list("bed_no", flat=True)), ["1", "2", "3"])
        listed = self.call("get", "rooms", {"school": self.school.id, "hostel": girls.id}).json()
        self.assertIn("G1", repr(listed))

    def test_the_same_room_number_twice_in_one_hostel_is_refused(self):
        response = self.call("post", "rooms", {"school": self.school.id, "hostel": self.hostel.id, "room_no": "101"})
        self.assertEqual(response.status_code, 409)

    def test_a_school_without_the_hostel_facility_is_told_so(self):
        plain = self.make_school("plain", hostel=False)
        response = self.call("get", "hostels", {"school": plain.id}, client=client_for(AdminAuthToken.issue(plain.account)))
        self.assertEqual(response.status_code, 403)

    def test_a_room_cannot_take_another_hostels_room_type_or_block(self):
        their_type = HostelRoomType.objects.create(hostel=self.theirs, name="Theirs", monthly_fee=100)
        their_block = HostelBlock.objects.create(hostel=self.theirs, name="Their wing")
        response = self.call("put", "rooms", {"school": self.school.id, "id": self.room.id, "room_type": their_type.id})
        self.assertIn(response.status_code, (400, 403, 404))
        response = self.call("put", "rooms", {"school": self.school.id, "id": self.room.id, "room_type": self.double.id,
                                              "block": their_block.id})
        self.assertIn(response.status_code, (400, 403, 404))
        response = self.call("post", "rooms", {"school": self.school.id, "hostel": self.hostel.id, "room_no": "103",
                                               "block": their_block.id})
        self.assertIn(response.status_code, (400, 403, 404))
        self.room.refresh_from_db()
        self.assertEqual((self.room.room_type_id, self.room.block_id), (self.double.id, None))
        self.assertFalse(HostelRoom.objects.filter(room_no="103").exists())

    def test_a_room_keeps_its_own_block(self):
        response = self.call("put", "rooms", {"school": self.school.id, "id": self.room.id, "block": self.block.id,
                                              "room_type": self.double.id})
        self.assertEqual(response.status_code, 200, response.content)
        self.room.refresh_from_db()
        self.assertEqual(self.room.block_id, self.block.id)

    def test_a_room_cannot_shrink_below_the_students_in_it(self):
        self.assertEqual(self.admit(self.students[:2]).status_code, 200)
        response = self.call("put", "rooms", {"school": self.school.id, "id": self.room.id, "capacity": 1})
        self.assertEqual(response.status_code, 400)

    def test_a_room_that_was_ever_lived_in_is_not_deleted(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        response = self.call("delete", "rooms", {"school": self.school.id, "id": self.room.id})
        self.assertEqual(response.status_code, 400)
        response = self.call("delete", "rooms", {"school": self.school.id, "id": self.room2.id})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(HostelRoom.objects.get(pk=self.room2.pk).is_active)


class AllocationTests(HostelCase):
    def test_check_in_fills_beds_in_order_at_the_room_types_price(self):
        response = self.admit(self.students[:2])
        self.assertEqual(response.status_code, 200, response.content)
        rows = list(HostelAllocation.objects.filter(room=self.room).order_by("bed__bed_no"))
        self.assertEqual([r.bed.bed_no for r in rows], ["1", "2"])
        self.assertTrue(all(r.monthly_fee == 4500 and r.status == ALLOC_ACTIVE for r in rows))

    def test_a_full_room_admits_no_more_and_says_who_was_left_out(self):
        response = self.admit(self.students[:3])
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(len(body["admitted"]), 2)
        self.assertEqual(body["skipped"][0]["reason"], "room 101 is full")

    def test_a_student_already_housed_is_not_admitted_again(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        response = self.admit(self.students[:1], room=self.room2)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(HostelAllocation.objects.filter(student=self.students[0]).count(), 1)

    def test_another_schools_student_is_never_admitted(self):
        response = self.admit([self.outsider])
        self.assertIn(response.status_code, (400, 403))
        self.assertFalse(HostelAllocation.objects.exists())

    def test_a_bed_named_at_check_in_must_be_in_that_room(self):
        other_bed = HostelBed.objects.filter(room=self.room2).first()
        response = self.admit(self.students[:1], bed=other_bed.id)
        self.assertEqual(response.status_code, 400)
        their_bed = HostelBed.objects.filter(room=self.their_room).first()
        response = self.admit(self.students[:1], bed=their_bed.id)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(HostelAllocation.objects.exists())

    def test_check_in_uses_the_schools_own_academic_year(self):
        response = self.admit(self.students[:1], academic_year=self.other.year.id)
        self.assertIn(response.status_code, (400, 403, 409))
        self.assertFalse(HostelAllocation.objects.exists())

    def test_a_transfer_closes_one_stay_and_opens_the_next_on_the_same_terms(self):
        self.assertEqual(self.admit(self.students[:1], monthly_fee="4000").status_code, 200)
        stay = HostelAllocation.objects.get()
        response = self.call("post", "allocations/transfer", {"school": self.school.id, "allocation": stay.id,
                                                              "room": self.room2.id})
        self.assertEqual(response.status_code, 200, response.content)
        stay.refresh_from_db()
        fresh = HostelAllocation.objects.get(pk=response.json()["id"])
        self.assertEqual(stay.status, ALLOC_TRANSFERRED)
        self.assertEqual((fresh.room_id, fresh.monthly_fee, fresh.admission_fee), (self.room2.id, 4000, 0))

    def test_a_transfer_to_a_bed_outside_the_room_is_refused(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        stay = HostelAllocation.objects.get()
        wrong_bed = HostelBed.objects.filter(room=self.room).exclude(pk=stay.bed_id).first()
        response = self.call("post", "allocations/transfer", {"school": self.school.id, "allocation": stay.id,
                                                              "room": self.room2.id, "bed": wrong_bed.id})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(HostelAllocation.objects.get(pk=stay.pk).status, ALLOC_ACTIVE)

    def test_a_transfer_into_another_schools_room_is_refused(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        stay = HostelAllocation.objects.get()
        response = self.call("post", "allocations/transfer", {"school": self.school.id, "allocation": stay.id,
                                                              "room": self.their_room.id})
        self.assertEqual(response.status_code, 403)

    def test_check_out_closes_the_stay_and_frees_the_bed(self):
        self.assertEqual(self.admit(self.students[:2]).status_code, 200)
        ids = list(HostelAllocation.objects.values_list("id", flat=True))
        response = self.call("post", "allocations/checkout", {"school": self.school.id, "allocations": ids,
                                                              "deposit_refunded": True, "date": "2083-09-01"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(a.status == ALLOC_VACATED and a.deposit_refunded for a in HostelAllocation.objects.all()))
        self.assertEqual(self.admit(self.students[2:4]).status_code, 200)
        again = self.call("post", "allocations/checkout", {"school": self.school.id, "allocations": ids})
        self.assertEqual(again.status_code, 400)

    def test_the_register_lists_residents_and_history_on_request(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        stay = HostelAllocation.objects.get()
        self.call("post", "allocations/checkout", {"school": self.school.id, "allocation": stay.id})
        self.assertEqual(self.call("get", "allocations", {"school": self.school.id}).json(), [])
        history = self.call("get", "allocations", {"school": self.school.id, "status": "all"}).json()
        self.assertEqual([(r["id"], r["status_name"]) for r in history], [(stay.id, "Vacated")])

    def test_candidates_leave_out_those_already_housed(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        names = [r["id"] for r in self.call("get", "allocations/candidates", {"school": self.school.id}).json()]
        self.assertNotIn(self.students[0].id, names)
        self.assertIn(self.students[1].id, names)
        self.assertNotIn(self.outsider.id, names)

    def test_editing_a_stay_changes_its_terms_not_its_place(self):
        self.assertEqual(self.admit(self.students[:1]).status_code, 200)
        stay = HostelAllocation.objects.get()
        response = self.call("put", "allocations", {"school": self.school.id, "id": stay.id, "monthly_fee": "3999",
                                                    "room": self.room2.id})
        self.assertEqual(response.status_code, 200)
        stay.refresh_from_db()
        self.assertEqual((stay.monthly_fee, stay.room_id), (3999, self.room.id))


class RegisterTests(HostelCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.admit(self.students[:2]).status_code, 200)

    def test_roll_call_marks_only_residents_and_a_second_save_corrects_it(self):
        entries = [{"student": s.id, "status": 2} for s in self.students[:3]]
        response = self.call("post", "attendance", {"school": self.school.id, "hostel": self.hostel.id,
                                                    "date": "2083-06-01", "entries": entries})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(HostelAttendance.objects.count(), 2)
        self.call("post", "attendance", {"school": self.school.id, "hostel": self.hostel.id, "date": "2083-06-01",
                                         "entries": [{"student": self.students[0].id, "status": 1}]})
        self.assertEqual(HostelAttendance.objects.get(student=self.students[0]).status, 1)
        got = self.call("get", "attendance", {"school": self.school.id, "hostel": self.hostel.id, "date": "2083-06-01"})
        self.assertEqual(got.status_code, 200)

    def test_a_gate_pass_is_given_and_closed_on_return(self):
        response = self.call("post", "leaves", {"school": self.school.id, "hostel": self.hostel.id,
                                                "student": self.students[0].id, "leave_type": 2, "status": 2,
                                                "from_date": "2083-06-01", "to_date": "2083-06-03", "reason": "Home"})
        self.assertEqual(response.status_code, 200, response.content)
        listed = self.call("get", "leaves", {"school": self.school.id}).json()
        leave_id = listed[0]["id"] if isinstance(listed, list) else listed["results"][0]["id"]
        response = self.call("put", "leaves", {"school": self.school.id, "id": leave_id, "mark_returned": True,
                                               "actual_return_date": "2083-06-03"})
        self.assertEqual(response.status_code, 200, response.content)

    def test_visitors_complaints_and_discipline_are_kept_per_school(self):
        response = self.call("post", "visitors", {"school": self.school.id, "hostel": self.hostel.id, "name": "Uncle",
                                                  "student": self.students[0].id, "visit_date": "2083-06-02"})
        self.assertEqual(response.status_code, 200, response.content)
        response = self.call("post", "complaints", {"school": self.school.id, "hostel": self.hostel.id,
                                                    "room": self.room.id, "title": "Tap leaking", "category": 3})
        self.assertEqual(response.status_code, 200, response.content)
        response = self.call("post", "discipline", {"school": self.school.id, "hostel": self.hostel.id,
                                                    "student": self.students[1].id, "description": "Late return"})
        self.assertEqual(response.status_code, 200, response.content)
        for path in ("visitors", "complaints", "discipline", "dashboard"):
            self.assertEqual(self.call("get", path, {"school": self.school.id}).status_code, 200, path)
        for report in ("occupancy", "residents", "vacancy", "movement", "attendance", "leaves", "visitors",
                       "complaints", "fee", "dues"):
            response = self.call("get", "reports", {"school": self.school.id, "report": report,
                                                    "from": "2083-01-01", "to": "2083-12-30"})
            self.assertEqual(response.status_code, 200, (report, response.content[:300]))
        theirs = client_for(AdminAuthToken.issue(self.other.account))
        set_school_modules(self.other, {"hostel": True})
        self.assertEqual(self.call("get", "complaints", {"school": self.other.id}, client=theirs).json(), [])

    def test_a_complaint_names_a_room_of_its_own_hostel(self):
        response = self.call("post", "complaints", {"school": self.school.id, "hostel": self.hostel.id,
                                                    "room": self.their_room.id, "title": "Not ours"})
        self.assertIn(response.status_code, (400, 403, 404, 409))
        self.assertFalse(HostelComplaint.objects.exists())

    def test_the_mess_menu_is_written_and_cleared_for_the_schools_own_hostel_only(self):
        HostelMessMenu.objects.create(school=self.other, hostel=self.theirs, day_of_week=1, meal=2, items="Dal bhat")
        response = self.call("put", "mess-menu", {"school": self.school.id, "hostel": self.hostel.id,
                                                  "menu": {"1": {"1": "Tea and biscuits", "2": "Dal bhat"}}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(HostelMessMenu.objects.filter(hostel=self.hostel).count(), 2)
        # clearing another school's meal through this school's account must do nothing
        response = self.call("put", "mess-menu", {"school": self.school.id, "hostel": self.theirs.id,
                                                  "menu": {"1": {"2": ""}}})
        self.assertIn(response.status_code, (400, 403, 404))
        self.assertTrue(HostelMessMenu.objects.filter(hostel=self.theirs).exists())

    def test_the_provider_sees_which_schools_have_the_hostel(self):
        provider = client_for(SuperAdminAuthToken.objects.create(user=SuperAdminAccount.objects.create(username="sa-hostel")))
        response = self.call("get", "manage/access", client=provider)
        self.assertEqual(response.status_code, 200)


@unittest.skip("pending: the chain-key and choice-check migration is not written yet")
class ChainKeyTests(HostelCase):
    """What the database itself refuses, whatever wrote the row."""

    def assertRefused(self, **row):
        defaults = dict(school=self.school, student=self.students[4], hostel=self.hostel, room=self.room,
                        academic_year=self.school.year)
        defaults.update(row)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                HostelAllocation.objects.create(**defaults)
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_an_allocations_bed_is_in_its_room(self):
        self.assertRefused(bed=HostelBed.objects.filter(room=self.room2).first())

    def test_an_allocations_room_is_in_its_hostel(self):
        other_hostel = Hostel.objects.create(school=self.school, name="Annexe")
        self.assertRefused(hostel=other_hostel)

    def test_a_rooms_block_and_type_are_its_hostels(self):
        annexe = Hostel.objects.create(school=self.school, name="Annexe")
        for field, value in (("block", HostelBlock.objects.create(hostel=annexe, name="A")),
                             ("room_type", HostelRoomType.objects.create(hostel=annexe, name="A"))):
            with self.subTest(field=field), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    HostelRoom.objects.create(hostel=self.hostel, room_no=f"x-{field}", **{field: value})
                    with connection.cursor() as cursor:
                        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_a_status_outside_its_choices_is_refused(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hostel.objects.create(school=self.school, name="Odd", hostel_type=99)
