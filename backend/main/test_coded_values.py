"""The database's rules for coded columns stay in step with the models.

main/migrations/0124 wrote every coded column's codes out by hand, as a
migration must. A model that later gains, loses or renames a code fails here
until a migration replaces that column's rule (drop it, add it back with the
new codes) and RULE_SOURCES names that migration.
"""

from importlib import import_module

from django.apps import apps
from django.db import connection
from django.db.models import CheckConstraint
from django.test import SimpleTestCase, TestCase

# Migrations holding CHOICE_RULES, oldest first: a later one's codes win.
RULE_SOURCES = ["main.migrations.0124_coded_values_and_chain_keys"]
# Columns left without a rule, and why.
UNCHECKED = {
    # dropped next release (one palette for every school, 2026-11-24)
    ("main_schooladmin", "ui_theme"),
}


def rules():
    found = {}
    for source in RULE_SOURCES:
        for table, column, codes in import_module(source).CHOICE_RULES:
            found[(table, column)] = set(codes)
    return found


def coded_columns():
    """{(table, column): codes} for every coded column the database must check:
    not those a model checks itself (Meta.constraints) or UNCHECKED."""
    columns = {}
    for model in apps.get_models():
        meta = model._meta
        if not meta.managed or meta.proxy or meta.app_label in ("auth", "contenttypes", "sessions", "admin"):
            continue
        own = " ".join(
            str(constraint.condition) for constraint in meta.constraints if isinstance(constraint, CheckConstraint)
        )
        for field in meta.concrete_fields:
            if not field.choices or field.many_to_one or field.name in own:
                continue
            if (meta.db_table, field.column) in UNCHECKED:
                continue
            columns[(meta.db_table, field.column)] = {code for code, _label in field.flatchoices}
    return columns


class CodedColumnRulesTests(SimpleTestCase):
    def test_every_coded_column_has_a_rule_with_the_models_codes(self):
        written = rules()
        for key, codes in sorted(coded_columns().items()):
            with self.subTest(column=".".join(key)):
                self.assertIn(key, written, "a coded column with no database rule: write a migration")
                self.assertEqual(written[key], codes, "the model's codes changed: write a migration that replaces the rule")

    def test_no_rule_is_left_for_a_column_that_is_gone(self):
        self.assertEqual(set(rules()) - set(coded_columns()), set())

    def test_rule_names_are_unique_and_fit_postgres(self):
        migration = import_module(RULE_SOURCES[0])
        names = [migration.choice_rule_name(table, column) for table, column, _codes in migration.CHOICE_RULES]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(len(name) <= 63 for name in names))


class CodedColumnRulesInPlaceTests(TestCase):
    def test_the_test_database_holds_every_rule_validated(self):
        migration = import_module(RULE_SOURCES[0])
        expected = {migration.choice_rule_name(t, c) for t, c, _ in migration.CHOICE_RULES}
        expected |= {name for name, *_ in migration.CHAIN_LINKS}
        with connection.cursor() as cursor:
            cursor.execute("SELECT conname FROM pg_constraint WHERE convalidated AND conname = ANY(%s)", [list(expected)])
            present = {row[0] for row in cursor.fetchall()}
        self.assertEqual(expected - present, set())

    def test_a_code_outside_the_list_is_refused_with_a_400(self):
        from django.db import IntegrityError, transaction

        from hostel.models.Hostel import Hostel
        from main import test_digital_id as fixtures
        from main.models.FiscalYears import EconomicYear
        from main.views.errors import NOT_A_CHOICE, api_exception_handler

        year = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-30")
        hostel = Hostel.objects.create(school=fixtures.DigitalIdTests.school("coded", year), name="Boys")
        with self.assertRaises(IntegrityError) as raised, transaction.atomic():
            Hostel.objects.filter(pk=hostel.pk).update(hostel_type=99)
        response = api_exception_handler(raised.exception, {"view": None})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["message"], NOT_A_CHOICE)
