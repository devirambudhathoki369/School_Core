"""The books: ledgers, vouchers, the reports drawn from them, and closing a year.

Double entry is the rule everything here answers to. A voucher's debits equal
its credits; a trial balance over balanced books balances; a balance sheet's
two sides differ only by what the opening balances or a one-sided voucher put
there; closing a year carries every balance forward and moves the year's
result onto the retained-earnings ledger.
"""

import threading
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, TransactionTestCase
from rest_framework.test import APIClient

from account.auth.AuthToken import AdminAuthToken, StaffAuthToken, SuperAdminAuthToken
from account.auth.context import users_context
from account.models import AdminAccount, StaffAccount, SuperAdminAccount
from main.methods.schoolModules import set_school_modules
from main.models.FiscalYears import EconomicYear
from main.models.SchoolAdmin import SchoolAdmin
from main.models.Staff import Staff, StaffRole

from .methods.closingBalances import calculateClosingBalances
from .methods.profitLoss import sign_of, signed_amount, split_income_expense
from .models.AccountingEconomicYear import AccountingEconomicYear
from .models.AccountingLedger import AccountingLedger, AccountingLedgerBalance
from .models.ExpenseEntry import ExpenseEntry
from .models.IncomeEntry import IncomeEntry
from .models.JournalEntry import JournalEntry
from .models.Particulars import ExpenseParticular, IncomeParticular, JournalParticular
from .serializers.IncomeEntrySerializer import IncomeEntrySerializer

DR, CR = 1, 2
CASH, BANK, CAPITAL, FEES, SALARY, RETAINED, CREDITORS, SALES = 7, 3, 6, 11, 14, 24, 26, 21


def client_for(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"IGNITE {token.key}")
    return client


class Books(TestCase):
    """A school with accounting on, an open year and a chart of accounts."""

    @classmethod
    def setUpTestData(cls):
        cls.ey = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-31")
        cls.school = cls.make_school("one")
        cls.other = cls.make_school("two")
        cls.year = AccountingEconomicYear.objects.create(
            school=cls.school, name="2083/84", start_date="2083-04-01", end_date="2084-03-31"
        )
        cls.other_year = AccountingEconomicYear.objects.create(
            school=cls.other, name="2083/84", start_date="2083-04-01", end_date="2084-03-31"
        )
        cls.cash = cls.ledger("Cash in hand", CASH, 10000, DR)
        cls.bank = cls.ledger("Nabil Bank", BANK, 50000, DR)
        cls.capital = cls.ledger("Capital account", CAPITAL, 60000, CR)
        cls.fees = cls.ledger("Tuition fees", FEES)
        cls.salary = cls.ledger("Teachers salary", SALARY)
        cls.retained = cls.ledger("Retained earning", RETAINED)
        cls.creditor = cls.ledger("Book supplier", CREDITORS)
        cls.foreign = AccountingLedger.objects.create(name="Their cash", ledger_group=CASH, school=cls.other)

    @classmethod
    def make_school(cls, tag):
        school = SchoolAdmin.objects.create(
            name=f"Books {tag}", address="Test address", estd_date="2080-01-01", renew_date="2090-01-01",
            pan_no="123", email=f"books-{tag}@example.com",
            account=AdminAccount.objects.create(username=f"books-{tag}"), economic_year=cls.ey,
        )
        set_school_modules(school, {"accounting": True})
        return school

    @classmethod
    def ledger(cls, name, group, opening=0, side=None, year=None):
        ledger = AccountingLedger.objects.create(name=name, ledger_group=group, school=cls.school)
        AccountingLedgerBalance.objects.create(
            ledger=ledger, economic_year=year or cls.year, opening_balance=Decimal(opening), balance_type=side or DR
        )
        return ledger

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.addCleanup(users_context.set, None)
        self.admin = client_for(AdminAuthToken.issue(self.school.account))

    # ---------------------------------------------------------------- helpers
    def post(self, path, data, client=None):
        cache.clear()
        return (client or self.admin).post(f"/accounting/{path}", data, format="json")

    def put(self, path, data, client=None):
        cache.clear()
        return (client or self.admin).put(f"/accounting/{path}", data, format="json")

    def income(self, lines, ledger=None, date="2083-05-10", **extra):
        data = {
            "school": self.school.id, "economic_year": self.year.id, "date": date, "mode": 1,
            "ledger": (ledger or self.cash).id, "remarks": "Fees received",
            "particulars": [{"ledger": l.id, "amount": str(a), "remarks": "Monthly fee"} for l, a in lines],
            **extra,
        }
        return self.post("income_entry", data)

    def expense(self, lines, ledger=None, date="2083-05-12", **extra):
        data = {
            "school": self.school.id, "economic_year": self.year.id, "date": date, "mode": 1,
            "ledger": (ledger or self.cash).id, "remarks": "Salary paid",
            "particulars": [{"ledger": l.id, "amount": str(a), "remarks": "Shrawan salary"} for l, a in lines],
            **extra,
        }
        return self.post("expense_entry", data)

    def journal(self, lines, date="2083-05-15", **extra):
        data = {
            "school": self.school.id, "economic_year": self.year.id, "date": date, "remarks": "Adjustment",
            "particulars": [
                {"ledger": l.id, "amount": str(a), "type": t, "remarks": "Adjusting entry"} for l, a, t in lines
            ],
            **extra,
        }
        return self.post("journal_entry", data)

    def report(self, name, **extra):
        data = {"school": self.school.id, "economic_year": self.year.id,
                "start_date": "2083-04-01", "end_date": "2084-03-31", **extra}
        response = self.post(f"reports/{name}", data)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


class ClosingMathTests(TestCase):
    """calculateClosingBalances on its own, ledger by ledger."""

    def test_an_asset_carries_its_net_and_turns_side_when_overdrawn(self):
        ledgers = [
            {"id": 1, "ledger_group": CASH, "opening_balance": Decimal("100"), "balance_type": DR},
            {"id": 2, "ledger_group": BANK, "opening_balance": Decimal("50"), "balance_type": DR},
        ]
        movements = {1: Decimal("40"), 2: Decimal("-80")}
        result = {row["ledger_id"]: row for row in calculateClosingBalances(ledgers, movements, None)}
        self.assertEqual(result[1], {"ledger_id": 1, "opening_balance": Decimal("140"), "balance_type": DR})
        self.assertEqual(result[2], {"ledger_id": 2, "opening_balance": Decimal("30"), "balance_type": CR})

    def test_income_and_expense_close_to_nil_and_their_result_lands_on_retained_earnings(self):
        ledgers = [
            {"id": 1, "ledger_group": FEES, "opening_balance": 0, "balance_type": None},
            {"id": 2, "ledger_group": SALARY, "opening_balance": 0, "balance_type": None},
            {"id": 9, "ledger_group": RETAINED, "opening_balance": Decimal("500"), "balance_type": CR},
        ]
        # fees credited 1,000, salary debited 300: a profit of 700
        result = {row["ledger_id"]: row for row in calculateClosingBalances(ledgers, {1: Decimal("-1000"), 2: Decimal("300")}, 9)}
        self.assertEqual(result[1]["opening_balance"], 0)
        self.assertEqual(result[2]["opening_balance"], 0)
        self.assertEqual(result[9], {"ledger_id": 9, "opening_balance": Decimal("700"), "balance_type": CR})

    def test_a_loss_lands_on_the_debit_side(self):
        ledgers = [{"id": 2, "ledger_group": SALARY, "opening_balance": 0, "balance_type": DR}]
        result = calculateClosingBalances(ledgers, {2: Decimal("250")}, 9)
        self.assertEqual(result[-1], {"ledger_id": 9, "opening_balance": Decimal("250"), "balance_type": DR})

    def test_a_ledger_without_a_saved_side_takes_its_groups_natural_one(self):
        ledgers = [{"id": 3, "ledger_group": CREDITORS, "opening_balance": Decimal("100"), "balance_type": None}]
        [row] = calculateClosingBalances(ledgers, {}, None)
        # a creditor is naturally a credit: 100 Cr stays 100 Cr
        self.assertEqual((row["opening_balance"], row["balance_type"]), (Decimal("100"), CR))


class ProfitLossMathTests(TestCase):
    def test_a_posting_against_a_groups_natural_side_is_a_reversal(self):
        self.assertEqual(sign_of(FEES, CR), 1)
        self.assertEqual(sign_of(FEES, DR), -1)
        self.assertEqual(sign_of(SALARY, DR), 1)
        self.assertEqual(sign_of(SALARY, CR), -1)
        self.assertEqual(sign_of(999, CR), 1)  # an unknown group keeps counting as it was

    def test_sales_is_income_and_corrections_come_off(self):
        income, expense = split_income_expense([
            {"ledger_group": SALES, "amount": "1000", "type": CR},
            {"ledger_group": FEES, "amount": "500", "type": CR},
            {"ledger_group": FEES, "amount": "100", "type": DR},  # a correcting journal
            {"ledger_group": SALARY, "amount": "300", "type": DR},
            {"ledger_group": SALARY, "amount": "x", "type": DR},  # unreadable: skipped
        ])
        self.assertEqual((income, expense), (Decimal("1400"), Decimal("300")))

    def test_an_amount_that_is_not_a_number_is_skipped(self):
        self.assertIsNone(signed_amount({"amount": "abc", "ledger_group": FEES}))


class LedgerTests(Books):
    def test_a_ledger_is_saved_with_its_opening_balance_and_listed_with_it(self):
        response = self.post("ledgers", {
            "school": self.school.id, "name": "Petty cash", "ledger_group": CASH,
            "opening_balance": "2500.50", "balance_type": DR, "economic_year": self.year.id,
        })
        self.assertEqual(response.status_code, 200, response.content)
        ledger = AccountingLedger.objects.get(school=self.school, name="Petty cash")
        balance = AccountingLedgerBalance.objects.get(ledger=ledger, economic_year=self.year)
        self.assertEqual((balance.opening_balance, balance.balance_type), (Decimal("2500.50"), DR))
        cache.clear()
        listed = self.admin.get("/accounting/ledgers", {"school": self.school.id, "economic_year": self.year.id}).json()
        row = next(r for r in listed["results"] if r["id"] == ledger.id)
        self.assertEqual(Decimal(str(row["opening_balance"])), Decimal("2500.50"))

    def test_a_negative_opening_balance_is_refused(self):
        response = self.post("ledgers", {
            "school": self.school.id, "name": "Overdraft", "ledger_group": BANK,
            "opening_balance": "-1", "balance_type": DR, "economic_year": self.year.id,
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountingLedger.objects.filter(name="Overdraft").exists())

    def test_a_ledger_without_an_opening_balance_is_saved_at_nil(self):
        response = self.post("ledgers", {
            "school": self.school.id, "name": "New supplier", "ledger_group": CREDITORS,
            "opening_balance": None, "balance_type": CR, "economic_year": self.year.id,
        })
        self.assertLess(response.status_code, 500, response.content)

    def test_a_ledger_group_outside_the_chart_is_refused(self):
        response = self.post("ledgers", {
            "school": self.school.id, "name": "Mystery", "ledger_group": 99,
            "opening_balance": "0", "balance_type": DR, "economic_year": self.year.id,
        })
        self.assertEqual(response.status_code, 400)

    def test_another_schools_year_cannot_hold_this_schools_balance(self):
        response = self.post("ledgers", {
            "school": self.school.id, "name": "Sneaky", "ledger_group": CASH,
            "opening_balance": "10", "balance_type": DR, "economic_year": self.other_year.id,
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountingLedgerBalance.objects.filter(economic_year=self.other_year).exists())

    def test_renaming_a_ledger_keeps_its_balance(self):
        response = self.put("ledgers", {"id": self.creditor.id, "school": self.school.id, "name": "Book house"})
        self.assertEqual(response.status_code, 200, response.content)
        self.creditor.refresh_from_db()
        self.assertEqual(self.creditor.name, "Book house")
        self.assertTrue(AccountingLedgerBalance.objects.filter(ledger=self.creditor, economic_year=self.year).exists())

    def test_changing_an_opening_balance_updates_that_years_row(self):
        response = self.put("ledgers", {
            "id": self.cash.id, "school": self.school.id, "opening_balance": "12000",
            "balance_type": DR, "economic_year": self.year.id,
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(AccountingLedgerBalance.objects.get(ledger=self.cash, economic_year=self.year).opening_balance, 12000)

    def test_editing_a_ledger_that_is_not_there_is_the_callers_error(self):
        response = self.put("ledgers", {"id": 987654, "school": self.school.id, "name": "Ghost"})
        self.assertIn(response.status_code, (400, 404))

    def test_another_schools_ledger_cannot_be_edited(self):
        response = self.put("ledgers", {"id": self.foreign.id, "school": self.school.id, "name": "Mine now"})
        self.assertIn(response.status_code, (400, 403, 404))
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.name, "Their cash")

    def test_ledger_search_groups_and_names(self):
        response = self.post("search/ledgers", {
            "school": self.school.id, "economic_year": self.year.id, "ledger_groups": [CASH, BANK], "as_options": True,
        })
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual([r["value"] for r in body[str(CASH)]], [self.cash.id])
        self.assertEqual([r["value"] for r in body[str(BANK)]], [self.bank.id])
        response = self.post("search/ledgers", {"school": self.school.id, "economic_year": self.year.id, "name": "salary",
                                                "detailed": True})
        self.assertEqual([r["id"] for r in response.json()], [self.salary.id])
        self.assertEqual(self.post("search/ledgers", {"school": self.school.id, "economic_year": self.year.id,
                                                      "name": "nothing like it"}).status_code, 404)


class VoucherTests(Books):
    def test_an_income_voucher_debits_cash_with_the_sum_of_its_lines(self):
        response = self.income([(self.fees, 3000), (self.fees, 1500)])
        self.assertEqual(response.status_code, 200, response.content)
        entry = IncomeEntry.objects.get(school=self.school)
        self.assertEqual(entry.voucher_id, "INV-1")
        lines = list(IncomeParticular.objects.filter(entry=entry).order_by("id").values_list("ledger_id", "amount"))
        self.assertEqual(lines, [(self.cash.id, Decimal("4500")), (self.fees.id, Decimal("3000")), (self.fees.id, Decimal("1500"))])
        voucher = response.json()["entry"]
        self.assertEqual(voucher["particulars"][0]["ledger"], self.cash.id)  # the major ledger comes first

    def test_vouchers_are_numbered_per_school_per_year_and_never_reused(self):
        for _ in range(3):
            self.assertEqual(self.expense([(self.salary, 100 + _)]).status_code, 200)
        third = ExpenseEntry.objects.get(school=self.school, _voucher_id=3)
        self.assertEqual(self.put("expense_entry", {"entry": third.id, "school": self.school.id,
                                                    "delete_reason": "Entered twice"}).status_code, 200)
        self.assertEqual(self.expense([(self.salary, 999)]).status_code, 200)
        numbers = sorted(ExpenseEntry.objects.filter(school=self.school).values_list("_voucher_id", flat=True))
        self.assertEqual(numbers, [1, 2, 3, 4])

    def test_the_same_voucher_sent_twice_is_saved_once(self):
        first = self.income([(self.fees, 700)])
        with mock.patch.object(cache, "clear"):  # the duplicate guard lives in the cache
            again = self.income([(self.fees, 700)])
        self.assertEqual(first.status_code, 200)
        self.assertTrue(again.json().get("duplicate"))
        self.assertEqual(IncomeEntry.objects.filter(school=self.school).count(), 1)

    def test_a_voucher_cannot_touch_another_schools_ledger(self):
        response = self.income([(self.foreign, 100)])
        self.assertEqual(response.status_code, 400)
        response = self.income([(self.fees, 100)], ledger=self.foreign)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(IncomeEntry.objects.exists())

    def test_a_voucher_cannot_go_into_another_schools_year(self):
        response = self.income([(self.fees, 100)], economic_year=self.other_year.id)
        self.assertEqual(response.status_code, 400)

    def test_a_voucher_with_no_lines_is_refused(self):
        response = self.income([])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(IncomeEntry.objects.exists())

    def test_a_balanced_journal_is_saved(self):
        response = self.journal([(self.bank, 5000, DR), (self.cash, 5000, CR)])
        self.assertEqual(response.status_code, 200, response.content)
        entry = JournalEntry.objects.get(school=self.school)
        self.assertEqual(entry.voucher_id, "JRV-1")
        self.assertEqual(JournalParticular.objects.filter(entry=entry).count(), 2)

    def test_a_journal_whose_debits_and_credits_differ_is_refused(self):
        response = self.journal([(self.bank, 5000, DR), (self.cash, 4000, CR)])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(JournalEntry.objects.exists())

    def test_a_journal_line_without_a_side_is_refused(self):
        response = self.journal([(self.bank, 5000, DR), (self.cash, 5000, None)])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(JournalEntry.objects.exists())

    def test_a_voucher_that_moves_nothing_is_refused(self):
        self.assertEqual(self.journal([(self.bank, 0, DR), (self.cash, 0, CR)]).status_code, 400)
        self.assertEqual(self.expense([(self.salary, 0)]).status_code, 400)
        self.assertEqual(self.income([(self.fees, 100), (self.fees, -100)]).status_code, 400)
        self.assertFalse(JournalEntry.objects.exists() or ExpenseEntry.objects.exists() or IncomeEntry.objects.exists())

    def test_a_less_line_and_a_negative_credit_are_kept_as_schools_write_them(self):
        # "less: discount" inside a receipt, and an income reversed by a negative credit
        self.assertEqual(self.income([(self.fees, 1000), (self.fees, -120)]).status_code, 200)
        self.assertEqual(IncomeParticular.objects.get(ledger=self.cash).amount, Decimal("880"))
        response = self.journal([(self.cash, -500, DR), (self.fees, -500, CR)])
        self.assertEqual(response.status_code, 200, response.content)

    def test_an_amount_with_paisa_is_kept_to_the_paisa(self):
        self.assertEqual(self.income([(self.fees, "1200.50"), (self.fees, 99.25)]).status_code, 200)
        self.assertEqual(IncomeParticular.objects.get(ledger=self.cash).amount, Decimal("1299.75"))
        self.assertEqual(self.income([(self.fees, "10.555")]).status_code, 400)

    def test_the_refusal_says_why(self):
        response = self.journal([(self.bank, 5000, DR), (self.cash, 4000, CR)])
        self.assertIn("must be equal", response.json()["message"])

    def test_a_line_of_another_voucher_cannot_be_edited_through_this_one(self):
        self.assertEqual(self.journal([(self.bank, 50, DR), (self.cash, 50, CR)]).status_code, 200)
        self.assertEqual(self.journal([(self.bank, 70, DR), (self.cash, 70, CR)], date="2083-05-16").status_code, 200)
        first, second = JournalEntry.objects.order_by("id")
        theirs = JournalParticular.objects.filter(entry=second).first()
        response = self.put("journal_entry", {
            "id": first.id, "school": self.school.id, "economic_year": self.year.id,
            "particulars": [
                {"id": theirs.id, "ledger": self.bank.id, "amount": "50", "type": DR, "remarks": "x"},
                {"ledger": self.cash.id, "amount": "50", "type": CR, "remarks": "x"},
            ],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(JournalParticular.objects.filter(entry=second).count(), 2)

    def test_changing_only_the_date_and_ledger_of_a_voucher_moves_its_cash_line(self):
        self.assertEqual(self.income([(self.fees, 400)]).status_code, 200)
        entry = IncomeEntry.objects.get(school=self.school)
        response = self.put("income_entry", {"id": entry.id, "school": self.school.id, "date": "2083-05-20",
                                             "ledger": self.bank.id})
        self.assertEqual(response.status_code, 200, response.content)
        entry.refresh_from_db()
        self.assertEqual((entry.date, entry.ledger_id), ("2083-05-20", self.bank.id))
        self.assertEqual(sorted(IncomeParticular.objects.filter(entry=entry).values_list("ledger_id", flat=True)),
                         sorted([self.bank.id, self.fees.id]))

    def test_an_amount_that_is_not_a_number_is_refused(self):
        self.assertEqual(self.income([(self.fees, "a lot")]).status_code, 400)

    def test_editing_a_voucher_replaces_its_lines(self):
        self.assertEqual(self.expense([(self.salary, 1000), (self.creditor, 200)]).status_code, 200)
        entry = ExpenseEntry.objects.get(school=self.school)
        lines = {p.ledger_id: p for p in ExpenseParticular.objects.filter(entry=entry)}
        response = self.put("expense_entry", {
            "id": entry.id, "school": self.school.id, "economic_year": self.year.id, "ledger": self.cash.id,
            "particulars": [
                {"id": lines[self.cash.id].id, "ledger": self.cash.id, "amount": "1200", "remarks": ""},
                {"id": lines[self.salary.id].id, "ledger": self.salary.id, "amount": "1500", "remarks": "Revised"},
            ],
        })
        self.assertEqual(response.status_code, 200, response.content)
        rows = sorted(ExpenseParticular.objects.filter(entry=entry).values_list("ledger_id", "amount"))
        self.assertEqual(rows, sorted([(self.cash.id, Decimal("1500")), (self.salary.id, Decimal("1500"))]))

    def test_an_edit_whose_lines_are_all_new_drops_the_old_ones(self):
        self.assertEqual(self.journal([(self.bank, 5000, DR), (self.cash, 5000, CR)]).status_code, 200)
        entry = JournalEntry.objects.get(school=self.school)
        response = self.put("journal_entry", {
            "id": entry.id, "school": self.school.id, "economic_year": self.year.id,
            "particulars": [
                {"ledger": self.creditor.id, "amount": "300", "type": DR, "remarks": "Settled"},
                {"ledger": self.cash.id, "amount": "300", "type": CR, "remarks": "Settled"},
            ],
        })
        self.assertEqual(response.status_code, 200, response.content)
        rows = sorted(JournalParticular.objects.filter(entry=entry).values_list("ledger_id", "amount", "type"))
        self.assertEqual(rows, sorted([(self.creditor.id, Decimal("300"), DR), (self.cash.id, Decimal("300"), CR)]))

    def test_an_edit_that_unbalances_a_journal_is_refused(self):
        self.assertEqual(self.journal([(self.bank, 5000, DR), (self.cash, 5000, CR)]).status_code, 200)
        entry = JournalEntry.objects.get(school=self.school)
        bank_line = JournalParticular.objects.get(entry=entry, ledger=self.bank)
        cash_line = JournalParticular.objects.get(entry=entry, ledger=self.cash)
        response = self.put("journal_entry", {
            "id": entry.id, "school": self.school.id, "economic_year": self.year.id,
            "particulars": [
                {"id": bank_line.id, "ledger": self.bank.id, "amount": "9000", "type": DR, "remarks": "x"},
                {"id": cash_line.id, "ledger": self.cash.id, "amount": "5000", "type": CR, "remarks": "x"},
            ],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(JournalParticular.objects.get(pk=bank_line.pk).amount, 5000)

    def test_an_edit_that_leaves_out_its_year_keeps_it(self):
        self.assertEqual(self.income([(self.fees, 400)]).status_code, 200)
        entry = IncomeEntry.objects.get(school=self.school)
        response = self.put("income_entry", {
            "id": entry.id, "school": self.school.id,
            "particulars": [{"ledger": self.fees.id, "amount": "500", "remarks": "Revised"}],
        })
        self.assertEqual(response.status_code, 200, response.content)
        rows = sorted(IncomeParticular.objects.filter(entry=entry).values_list("ledger_id", "amount"))
        self.assertEqual(rows, sorted([(self.cash.id, Decimal("500")), (self.fees.id, Decimal("500"))]))

    def test_a_deleted_voucher_stays_listed_and_cannot_be_edited(self):
        self.assertEqual(self.income([(self.fees, 400)]).status_code, 200)
        entry = IncomeEntry.objects.get(school=self.school)
        self.assertEqual(self.put("income_entry", {"entry": entry.id, "school": self.school.id,
                                                   "delete_reason": "Wrong student"}).status_code, 200)
        entry.refresh_from_db()
        self.assertFalse(entry.is_active)
        self.assertEqual(entry.remarks, "Wrong student")
        cache.clear()
        listed = self.admin.get("/accounting/income_entry", {"school": self.school.id}).json()["results"]
        self.assertEqual([(r["id"], r["is_active"]) for r in listed], [(entry.id, False)])
        response = self.put("income_entry", {"id": entry.id, "school": self.school.id, "economic_year": self.year.id,
                                             "ledger": self.cash.id,
                                             "particulars": [{"ledger": self.fees.id, "amount": "1", "remarks": "x"}]})
        self.assertEqual(response.status_code, 400)

    def test_a_voucher_is_read_only_by_its_own_school(self):
        self.assertEqual(self.income([(self.fees, 400)]).status_code, 200)
        entry = IncomeEntry.objects.get(school=self.school)
        mine = self.admin.get("/accounting/income_entry", {"school": self.school.id, "entry": entry.id}).json()
        self.assertEqual(mine["voucher_id"], "INV-1")
        theirs = client_for(AdminAuthToken.issue(self.other.account))
        cache.clear()
        response = theirs.get("/accounting/income_entry", {"school": self.other.id, "entry": entry.id})
        self.assertEqual(response.json(), {})

    def test_vouchers_are_found_by_number_and_date(self):
        self.assertEqual(self.income([(self.fees, 100)], date="2083-05-01").status_code, 200)
        self.assertEqual(self.income([(self.fees, 200)], date="2083-06-01").status_code, 200)
        found = self.post("search/entries", {"school": self.school.id, "economic_year": self.year.id,
                                             "voucher_type": 1, "voucher_id": "INV-2"}).json()
        self.assertEqual([r["voucher_id"] for r in found], ["INV-2"])
        found = self.post("search/entries", {"school": self.school.id, "economic_year": self.year.id, "voucher_type": 1,
                                             "from_date": "2083-04-01", "to_date": "2083-05-30"}).json()
        self.assertEqual([r["voucher_id"] for r in found], ["INV-1"])


class ClosedYearTests(Books):
    def setUp(self):
        super().setUp()
        AccountingEconomicYear.objects.filter(pk=self.year.pk).update(closed=True)

    def test_a_closed_year_takes_no_new_voucher(self):
        self.assertEqual(self.income([(self.fees, 100)]).status_code, 403)
        self.assertEqual(self.journal([(self.bank, 1, DR), (self.cash, 1, CR)]).status_code, 403)

    def test_a_closed_years_voucher_cannot_be_edited_or_deleted(self):
        entry = IncomeEntry.objects.create(school=self.school, economic_year=self.year, date="2083-05-01", mode=1,
                                           ledger=self.cash, voucher_id=1)
        self.assertEqual(self.put("income_entry", {"entry": entry.id, "school": self.school.id,
                                                   "delete_reason": "x"}).status_code, 403)
        self.assertEqual(self.put("income_entry", {"id": entry.id, "school": self.school.id, "economic_year": self.year.id,
                                                   "ledger": self.cash.id,
                                                   "particulars": [{"ledger": self.fees.id, "amount": "1",
                                                                    "remarks": "x"}]}).status_code, 403)
        self.assertTrue(IncomeEntry.objects.get(pk=entry.pk).is_active)


class ReportTests(Books):
    """The year's books: opening 60,000 Dr (cash 10,000 + bank 50,000) against capital 60,000 Cr."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.income([(self.fees, 8000)], date="2083-05-01").status_code, 200)
        self.assertEqual(self.income([(self.fees, 2000)], ledger=self.bank, date="2083-06-01").status_code, 200)
        self.assertEqual(self.expense([(self.salary, 3000)], date="2083-06-05").status_code, 200)
        # cash deposited into the bank
        self.assertEqual(self.journal([(self.bank, 4000, DR), (self.cash, 4000, CR)], date="2083-06-10").status_code, 200)
        # books bought on credit
        self.assertEqual(self.journal([(self.salary, 500, DR), (self.creditor, 500, CR)], date="2083-07-01").status_code, 200)
        # a voucher deleted later must count nowhere
        self.assertEqual(self.income([(self.fees, 99999)], date="2083-07-02").status_code, 200)
        gone = IncomeEntry.objects.get(school=self.school, _voucher_id=3)
        self.assertEqual(self.put("income_entry", {"entry": gone.id, "school": self.school.id,
                                                   "delete_reason": "Typo"}).status_code, 200)

    def test_the_trial_balance_balances(self):
        tb = self.report("trial_balance")
        self.assertEqual(Decimal(str(tb["total_debit"])), Decimal(str(tb["total_credit"])))
        self.assertEqual(Decimal(str(tb["total_opening_debit"])), Decimal("60000"))
        self.assertEqual(Decimal(str(tb["total_opening_credit"])), Decimal("60000"))
        self.assertEqual(Decimal(str(tb["total_closing_debit"])), Decimal(str(tb["total_closing_credit"])))
        rows = {row["id"]: row for group in tb["data"] for row in group["ledgers"]}
        # cash: 10,000 + 8,000 - 3,000 - 4,000 = 11,000 Dr
        self.assertEqual(Decimal(str(rows[self.cash.id]["closing_debit"])), Decimal("11000"))
        # bank: 50,000 + 2,000 + 4,000 = 56,000 Dr
        self.assertEqual(Decimal(str(rows[self.bank.id]["closing_debit"])), Decimal("56000"))
        self.assertEqual(Decimal(str(rows[self.fees.id]["closing_credit"])), Decimal("10000"))
        self.assertEqual(Decimal(str(rows[self.creditor.id]["closing_credit"])), Decimal("500"))

    def test_profit_and_loss(self):
        pl = self.report("profit_loss")
        self.assertEqual(pl["totals"]["income"], 10000)
        self.assertEqual(pl["totals"]["expense"], 3500)
        self.assertEqual(pl["totals"]["net_profit_loss"], 6500)

    def test_the_balance_sheet_closes_on_the_years_profit(self):
        sheet = self.report("balance_sheet")
        self.assertEqual(Decimal(str(sheet["net_profit_loss"])), Decimal("6500"))
        self.assertEqual(Decimal(str(sheet["difference"]["amount"])), 0)
        self.assertEqual(Decimal(str(sheet["difference"]["opening"])), 0)
        self.assertEqual(Decimal(str(sheet["difference"]["vouchers"])), 0)
        self.assertEqual(Decimal(str(sheet["totals"]["assets"])), Decimal("67000"))

    def test_a_balance_sheet_before_the_year_opens_is_refused_in_words(self):
        response = self.post("reports/balance_sheet", {"school": self.school.id, "economic_year": self.year.id,
                                                       "start_date": "2083-01-01", "end_date": "2083-02-01"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("opens on", response.json()["message"])

    def test_cash_flow_moves_from_opening_to_closing(self):
        flow = self.report("cash_flow")
        self.assertEqual(flow["opening_cash"], 60000)
        self.assertEqual(flow["net_change"], 7000)  # 8,000 + 2,000 in, 3,000 out; the deposit moves nothing
        self.assertEqual(flow["closing_cash"], 67000)

    def test_the_day_book_lists_every_live_voucher(self):
        book = self.report("day_book")
        text = repr(book)
        for number in ("INV-1", "INV-2", "EXV-1", "JRV-1", "JRV-2"):
            self.assertIn(number, text)
        self.assertNotIn("INV-3", text)

    def test_an_individual_ledger_report_runs_from_its_opening_balance(self):
        report = self.report("ledger_report", ledger=self.cash.id, ledger_group=[CASH])
        self.assertIn("Opening balance", repr(report))

    def test_a_groupwise_ledger_report(self):
        report = self.report("ledger_report", ledger_group=[CASH])
        self.assertIn("Cash in hand", repr(report))

    def test_reports_refuse_a_backwards_or_unreadable_period(self):
        for start, end in (("2083-08-01", "2083-05-01"), ("not a date", "2083-05-01")):
            response = self.post("reports/trial_balance", {"school": self.school.id, "economic_year": self.year.id,
                                                           "start_date": start, "end_date": end})
            self.assertEqual(response.status_code, 400, (start, end, response.content))

    def test_a_report_without_its_year_is_refused(self):
        response = self.post("reports/profit_loss", {"school": self.school.id})
        self.assertEqual(response.status_code, 400)


class YearCloseTests(Books):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.income([(self.fees, 8000)], date="2083-05-01").status_code, 200)
        self.assertEqual(self.expense([(self.salary, 3000)], date="2084-03-31").status_code, 200)

    def close(self, **extra):
        data = {
            "school": self.school.id, "id": self.year.id, "start_date": "2083-04-01", "end_date": "2084-03-30",
            "selected_retained_earning_ledger": self.retained.id,
            "new_accounting_economic_year": {"name": "2084/85", "start_date": "2084-04-01", "end_date": "2085-03-30"},
            **extra,
        }
        return self.post("economic_year/closing", data)

    def test_closing_carries_every_balance_and_the_result_forward(self):
        response = self.close()
        self.assertEqual(response.status_code, 200, response.content)
        self.year.refresh_from_db()
        self.assertTrue(self.year.closed)
        new = AccountingEconomicYear.objects.get(school=self.school, previous_ey=self.year)
        balances = {b.ledger_id: (b.opening_balance, b.balance_type)
                    for b in AccountingLedgerBalance.objects.filter(economic_year=new)}
        # the voucher on the year's own last day counts, whatever end date the screen sent
        self.assertEqual(balances[self.cash.id], (Decimal("15000"), DR))
        self.assertEqual(balances[self.bank.id], (Decimal("50000"), DR))
        self.assertEqual(balances[self.capital.id], (Decimal("60000"), CR))
        self.assertEqual(balances[self.fees.id][0], 0)
        self.assertEqual(balances[self.salary.id][0], 0)
        self.assertEqual(balances[self.retained.id], (Decimal("5000"), CR))
        # and the closed year takes nothing more
        self.assertEqual(self.income([(self.fees, 1)]).status_code, 403)

    def test_another_school_cannot_close_this_schools_year(self):
        theirs = client_for(AdminAuthToken.issue(self.other.account))
        response = self.post("economic_year/closing", {
            "school": self.other.id, "id": self.year.id, "selected_retained_earning_ledger": self.retained.id,
            "new_accounting_economic_year": {"name": "x", "start_date": "2084-04-01", "end_date": "2085-03-30"},
        }, client=theirs)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountingEconomicYear.objects.get(pk=self.year.pk).closed)

    def test_the_result_cannot_be_moved_onto_another_schools_ledger(self):
        response = self.close(selected_retained_earning_ledger=self.foreign.id)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountingEconomicYear.objects.get(pk=self.year.pk).closed)
        self.assertFalse(AccountingLedgerBalance.objects.filter(ledger=self.foreign).exists())

    def test_a_close_without_a_retained_earnings_ledger_is_refused(self):
        response = self.close(selected_retained_earning_ledger=None)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AccountingEconomicYear.objects.get(pk=self.year.pk).closed)

    def test_a_half_posted_voucher_stops_the_close(self):
        entry = IncomeEntry.objects.get(school=self.school)
        IncomeParticular.objects.filter(entry=entry, ledger=self.cash).delete()
        response = self.close()
        self.assertEqual(response.status_code, 400)
        self.assertIn("bad_entry_ids", repr(response.json()))
        self.assertFalse(AccountingEconomicYear.objects.get(pk=self.year.pk).closed)
        self.assertFalse(AccountingEconomicYear.objects.filter(previous_ey=self.year).exists())

    def test_the_provider_can_undo_a_close(self):
        self.assertEqual(self.close().status_code, 200)
        provider = client_for(SuperAdminAuthToken.objects.create(user=SuperAdminAccount.objects.create(username="sa-books")))
        cache.clear()
        listed = provider.get("/accounting/economic_year/closing/undo", {"school": self.school.id}).json()
        self.assertEqual([y["id"] for y in listed], [self.year.id])
        response = self.post("economic_year/closing/undo", {"school": self.school.id, "closed_economic_year": self.year.id},
                             client=provider)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(AccountingEconomicYear.objects.get(pk=self.year.pk).closed)
        self.assertFalse(AccountingEconomicYear.objects.filter(previous_ey=self.year).exists())

    def test_an_undo_that_names_nothing_is_the_callers_error(self):
        provider = client_for(SuperAdminAuthToken.objects.create(user=SuperAdminAccount.objects.create(username="sa-undo")))
        response = self.post("economic_year/closing/undo", {}, client=provider)
        self.assertEqual(response.status_code, 400)

    def test_an_undo_names_the_school_whose_year_it_reopens(self):
        self.assertEqual(self.close().status_code, 200)
        provider = client_for(SuperAdminAuthToken.objects.create(user=SuperAdminAccount.objects.create(username="sa-mix")))
        response = self.post("economic_year/closing/undo", {"school": self.other.id, "closed_economic_year": self.year.id},
                             client=provider)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(AccountingEconomicYear.objects.get(pk=self.year.pk).closed)


class StaffAccessTests(Books):
    def test_a_member_of_staff_needs_the_accounting_permission(self):
        account = StaffAccount.objects.create(username="books-clerk")
        Staff.objects.create(account=account, school=self.school, role=StaffRole.objects.create(role="Clerk"),
                             first_name="Clerk", last_name="One", primary_contact="9800000001", location="Test",
                             permissions=[])
        clerk = client_for(StaffAuthToken.issue(account))
        with self.settings(ENFORCE_STAFF_PERMISSIONS=True):
            response = self.post("income_entry", {
                "school": self.school.id, "economic_year": self.year.id, "date": "2083-05-10", "mode": 1,
                "ledger": self.cash.id, "particulars": [{"ledger": self.fees.id, "amount": "100", "remarks": "x"}],
            }, client=clerk)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(IncomeEntry.objects.exists())


class ConcurrentVoucherTests(TransactionTestCase):
    """Two counters saving at the same moment get two numbers, not a server error."""

    def setUp(self):
        ey = EconomicYear.objects.create(name="2083/84", start_date="2083-04-01", end_date="2084-03-31")
        self.school = SchoolAdmin.objects.create(
            name="Race school", address="Test", estd_date="2080-01-01", renew_date="2090-01-01", pan_no="1",
            email="race@example.com", account=AdminAccount.objects.create(username="race-admin"), economic_year=ey,
        )
        self.year = AccountingEconomicYear.objects.create(school=self.school, name="2083/84",
                                                          start_date="2083-04-01", end_date="2084-03-31")
        self.cash = AccountingLedger.objects.create(name="Cash", ledger_group=CASH, school=self.school)
        self.fees = AccountingLedger.objects.create(name="Fees", ledger_group=FEES, school=self.school)

    def test_two_vouchers_saved_together_are_numbered_one_after_the_other(self):
        barrier = threading.Barrier(2)
        original = IncomeEntrySerializer.get_voucher_id
        errors, saved = [], []

        def slow_number(serializer, school, year):
            number = original(serializer, school, year)
            try:  # both have read the highest number before either writes
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass
            return number

        def save(amount):
            try:
                serializer = IncomeEntrySerializer(data={
                    "school": self.school.id, "economic_year": self.year.id, "date": "2083-05-10", "mode": 1,
                    "ledger": self.cash.id,
                    "particulars": [{"ledger": self.fees.id, "amount": str(amount), "remarks": "Fee"}],
                })
                serializer.is_valid(raise_exception=True)
                saved.append(serializer.save(entry_type_id=1).voucher_id)
            except Exception as error:  # noqa: BLE001 -- the assertion below names it
                errors.append(repr(error))
            finally:
                connection.close()

        with mock.patch.object(IncomeEntrySerializer, "get_voucher_id", slow_number):
            threads = [threading.Thread(target=save, args=(n,)) for n in (100, 200)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(sorted(saved), ["INV-1", "INV-2"])


class JournalBalanceRuleTests(Books):
    """The database's own rule (main/migrations/0124): a live journal's debits
    equal its credits when the transaction commits, whatever wrote the lines."""

    def checked(self, change):
        """Run `change`, then make the deferred rule fire as a commit would."""
        from django.db import transaction

        with transaction.atomic():
            change()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def saved_journal(self):
        response = self.journal([(self.salary, 500, DR), (self.cash, 500, CR)])
        self.assertEqual(response.status_code, 200, response.content)
        return JournalEntry.objects.get(school=self.school)

    def test_a_line_changed_behind_the_api_cannot_unbalance_a_journal(self):
        from django.db import IntegrityError

        entry = self.saved_journal()
        debit = JournalParticular.objects.get(entry=entry, type=DR)
        with self.assertRaises(IntegrityError):
            self.checked(lambda: JournalParticular.objects.filter(pk=debit.pk).update(amount=Decimal("499")))
        with self.assertRaises(IntegrityError):
            self.checked(lambda: JournalParticular.objects.filter(pk=debit.pk).delete())
        with self.assertRaises(IntegrityError):
            self.checked(lambda: JournalParticular.objects.create(
                entry=entry, ledger=self.bank, amount=1, type=DR, remarks="One more line"))

    def test_both_sides_changed_together_still_balance(self):
        entry = self.saved_journal()
        self.checked(lambda: JournalParticular.objects.filter(entry=entry).update(amount=Decimal("750")))
        self.checked(lambda: entry.delete())
        self.assertFalse(JournalParticular.objects.filter(entry_id=entry.pk).exists())

    def test_a_voided_journal_is_left_alone_until_it_is_brought_back(self):
        from django.db import IntegrityError

        entry = self.saved_journal()
        JournalEntry.objects.filter(pk=entry.pk).update(is_active=False)
        debit = JournalParticular.objects.get(entry=entry, type=DR)
        self.checked(lambda: JournalParticular.objects.filter(pk=debit.pk).update(amount=Decimal("1")))
        with self.assertRaises(IntegrityError):
            self.checked(lambda: JournalEntry.objects.filter(pk=entry.pk).update(is_active=True))
