from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import SimpleTestCase

from customs.NepaliDateField import NepaliDateField
from main.views.errors import api_exception_handler


class ApiErrorTests(SimpleTestCase):
    def answer(self, exc):
        with self.assertLogs("django.request", level="ERROR"):
            return api_exception_handler(exc, {"view": self})

    def test_what_the_caller_sent_wrong_is_a_400(self):
        for exc in (ValueError("abc"), KeyError("school"), TypeError("x"), AttributeError("x")):
            self.assertEqual(self.answer(exc).status_code, 400, exc)

    def test_a_write_the_database_refuses_is_a_409(self):
        answer = self.answer(IntegrityError("duplicate key"))
        self.assertEqual(answer.status_code, 409)
        self.assertNotIn("duplicate key", answer.data["message"])

    def test_a_day_the_calendar_does_not_have_is_named(self):
        for typed, says in (
            ("2083-08-30", "2083-08-30 is not a day in the Nepali calendar (day must be in 1..29)."),
            ("2083-13-01", "2083-13-01 is not a day in the Nepali calendar (month must be in 1..12)."),
            ("30/08/2083", '"30/08/2083" is not a date: write it as YYYY-MM-DD.'),
            ("x" * 5000, f'"{"x" * 20}" is not a date: write it as YYYY-MM-DD.'),  # not echoed whole
        ):
            with self.subTest(typed=typed):
                try:
                    NepaliDateField().get_prep_value(typed)
                except ValidationError as exc:
                    answer = self.answer(exc)
                else:
                    self.fail(f"{typed} was taken as a date")
                self.assertEqual((answer.status_code, answer.data["message"]), (400, says))

    def test_other_validation_errors_keep_the_plain_answer(self):
        answer = self.answer(ValidationError("internal detail", code="invalid"))
        self.assertEqual(answer.data["message"], "Invalid request!")

    def test_anything_else_stays_a_server_error(self):
        self.assertIsNone(api_exception_handler(OSError("disk"), {"view": self}))
