from django.db import transaction
from django.test import TestCase
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken
from account.models import AdminAccount
from account.auth.context import users_context
from library.models.Book import Book, BookCopy, BookIssue
from library.models.Library import Library
from main.models.FiscalYears import AcademicYearMapping
from main.models.Ledger import StudentLedger
from main.methods.academicYear import gen_class_key
from main.models.ClassInfo import ClassInfo, CLASS_DETAILS_FIELDS
from main.models.SchoolAdmin import SchoolAdmin
from main.test_invoice_audit import AuditSchoolWithStudent


class BookReturnWithoutAYearTests(AuditSchoolWithStudent, TestCase):
    """A book can be returned when the screen sends no academic year.

    The return screen sends the academic year it is working in, and none at all
    when it has none picked. The serializer read it with [] and the return
    failed with a 500 for as long as that was so: five tries in three minutes
    on 2083-06-26. The year is needed only to post a student's fine, and that
    fine belongs to the year the student's own class is running in.
    """

    def setUp(self):
        self.addCleanup(users_context.set, None)
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"IGNITE {AdminAuthToken.objects.create(user=self.admin).key}"
        )
        library = Library.objects.create(school=self.school, name="Main", preferences={"fine_per_day": 5})
        book = Book.objects.create(
            school=self.school, library=library, entry_date="2083-01-01", title="Muna Madan",
            edition="1st", place_and_publisher="Kathmandu, Sajha", quantity=1, price=200,
            published_year="2070", broad_subject="Literature", keywords="poem",
            personal_author="Laxmi Prasad Devkota",
        )
        self.copy = BookCopy.objects.create(book=book)
        self.issue = BookIssue.objects.create(
            school=self.school, student=self.student, book=self.copy,
            issued_date="2083-05-01", due_date="2083-05-10",
        )
        details = ClassInfo.objects.filter(id=self.ten.id).values(*CLASS_DETAILS_FIELDS).first()
        AcademicYearMapping.objects.create(
            school=self.school, key=gen_class_key(details), academic_year=self.ay,
        )

    def give_back(self, **extra):
        return self.client.put("/library/books/issue", {
            "action": "return", "id": self.issue.id, "school": self.school.id,
            "returned_date": "2083-05-14", "is_lost": False, "is_damaged": False, **extra,
        }, format="json")

    def test_the_book_comes_back_and_the_fine_goes_to_the_class_year(self):
        done = self.give_back()
        self.assertEqual(done.status_code, 200, done.content)
        issue = BookIssue.objects.get(id=self.issue.id)
        self.assertEqual((issue.returned_date, issue.fine_amount), ("2083-05-14", 20))  # 4 days late
        fine = StudentLedger.objects.get(student=self.student)
        self.assertEqual((fine.academic_year, fine.total, fine.details["lib_fine"]), (self.ay, 20, 20))

    def test_a_year_that_is_sent_is_still_the_one_used(self):
        done = self.give_back(academic_year=self.ay.id)
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual(StudentLedger.objects.get(student=self.student).academic_year, self.ay)


class LendingDeskBoundaryTests(AuditSchoolWithStudent, TestCase):
    """A school lends only from its own libraries and those shared to it.

    An accession number is a global id, so without this fence a desk could
    look up and issue another school's books by trying numbers. Switching
    `uses_shared_library` on is the borrowing school's own setting: it reaches
    a library only if that library's owner named the school in `shared_to`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.own_library = Library.objects.create(school=cls.school, name="Main")
        cls.own_copy = BookCopy.objects.create(book=cls.book(cls.school, cls.own_library, "Muna Madan"))
        other = SchoolAdmin.objects.create(
            name="Other School", address="Elsewhere", estd_date="2080-01-01", renew_date="2090-01-01",
            pan_no="999", email="other@example.com", account=AdminAccount.objects.create(username="other-lib"),
            economic_year=cls.fy,
        )
        cls.other_library = Library.objects.create(school=other, name="Theirs")
        cls.other_copy = BookCopy.objects.create(book=cls.book(other, cls.other_library, "Seto Bagh"))

    @staticmethod
    def book(school, library, title):
        return Book.objects.create(
            school=school, library=library, entry_date="2083-01-01", title=title, edition="1st",
            place_and_publisher="Kathmandu, Sajha", quantity=1, price=200, published_year="2070",
            broad_subject="Literature", keywords="novel", personal_author="Some Author",
        )

    def setUp(self):
        self.addCleanup(users_context.set, None)
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"IGNITE {AdminAuthToken.objects.create(user=self.admin).key}"
        )

    def borrow_shared(self):
        SchoolAdmin.objects.filter(id=self.school.id).update(preferences={"uses_shared_library": True})

    def search(self, library):
        return self.client.post(
            "/library/books/search", {"school": self.school.id, "library": library.id, "title": ""}, format="json"
        )

    def issue(self, copy):
        return self.client.post("/library/books/issue", {
            "school": self.school.id, "student": self.student.id, "book": copy.id,
            "issued_date": "2083-05-01", "due_date": "2083-05-10",
        }, format="json")

    def test_the_desk_finds_and_issues_its_own_books(self):
        found = self.search(self.own_library)
        self.assertEqual([row["id"] for row in found.data], [self.own_copy.id])
        self.assertEqual(self.issue(self.own_copy).status_code, 200)

    def test_another_schools_books_are_out_of_reach(self):
        for borrows in (False, True):
            with self.subTest(uses_shared_library=borrows):
                if borrows:
                    self.borrow_shared()  # the school's own switch grants nothing
                self.assertEqual(list(self.search(self.other_library).data), [])
                self.assertEqual(self.issue(self.other_copy).status_code, 400)
                self.assertFalse(BookIssue.objects.filter(book=self.other_copy).exists())
                libraries = self.client.get("/library/libraries", {"school": self.school.id}).data
                self.assertNotIn(self.other_library.id, [row["id"] for row in libraries])

    def test_a_library_its_owner_shares_can_be_used(self):
        Library.objects.filter(id=self.other_library.id).update(preferences={"shared_to": str(self.school.id)})
        self.borrow_shared()
        self.assertEqual([row["id"] for row in self.search(self.other_library).data], [self.other_copy.id])
        self.assertEqual(self.issue(self.other_copy).status_code, 200)

    def test_a_renewal_moves_only_the_due_date(self):
        loan = BookIssue.objects.create(
            school=self.school, student=self.student, book=self.own_copy,
            issued_date="2083-05-01", due_date="2083-05-10",
        )
        done = self.client.put("/library/books/issue", {
            "action": "renew", "id": loan.id, "school": self.school.id, "due_date": "2083-05-20",
            "book": self.other_copy.id, "issued_date": "2083-01-01",
        }, format="json")
        self.assertEqual(done.status_code, 200, done.content)
        loan.refresh_from_db()
        self.assertEqual((loan.due_date, loan.book_id, loan.issued_date), ("2083-05-20", self.own_copy.id, "2083-05-01"))

    def test_a_renewal_to_a_day_that_does_not_exist_says_so(self):
        loan = BookIssue.objects.create(
            school=self.school, student=self.student, book=self.own_copy,
            issued_date="2083-08-01", due_date="2083-08-10",
        )
        # Mangsir 2083 has 29 days. The request gets a savepoint of its own: a
        # save that raises marks the test's enclosing transaction for rollback,
        # which a real request (autocommit) does not have.
        with transaction.atomic():
            done = self.client.put("/library/books/issue", {
                "action": "renew", "id": loan.id, "school": self.school.id, "due_date": "2083-08-30",
            }, format="json")
        self.assertEqual(done.status_code, 400, done.content)
        self.assertIn("2083-08-30 is not a day in the Nepali calendar", done.data["message"])
        loan.refresh_from_db()
        self.assertEqual(loan.due_date, "2083-08-10")
