# Rules the real data already keeps, now enforced by the database (2026-12-09):
#
#   1. A coded column holds one of its codes. 71 columns carry `choices` that
#      only the forms knew; a raw insert, a restore or a view that sets the
#      attribute itself could write a 99 every screen then shows as blank.
#   2. Chain keys in the hostel. A row that names both a parent and its
#      grandparent must name a matching pair:
#
#        allocation (bed_id, room_id)      ──FK──▶ bed (id, room_id)
#        allocation (room_id, hostel_id)   ──FK──▶ room (id, hostel_id)
#        complaint  (room_id, hostel_id)   ──FK──▶ room (id, hostel_id)
#        room       (block_id, hostel_id)  ──FK──▶ block (id, hostel_id)
#        room       (room_type_id, hostel_id) ─FK─▶ room type (id, hostel_id)
#
#      A NULL bed, block, room type or complaint room is not checked (MATCH
#      SIMPLE), which is what SET_NULL on those links needs.
#   3. A live journal balances: its debits equal its credits, checked when the
#      transaction commits, so lines may be written in any order.
#
# Every rule was measured on real data before it was written. Voided journals
# are left out of the balance rule: they no longer count in any book.
#
# The same way as 0110 and 0111: not atomic, unique keys built CONCURRENTLY,
# checks and keys added NOT VALID and then validated, so the scan runs under a
# lock that lets writes carry on. A rule whose data no longer holds on the day
# is skipped (a check) or left unvalidated (a key) with a warning rather than
# stopping the deploy; `manage.py normalization_audit` lists what is missing.
#
# The codes are written out here, not read from the models: a migration must
# say what the database held at the time. When a model gains a code, a new
# migration widens its rule; main/test_coded_values.py fails until it does.

from django.db import IntegrityError, migrations

# (table, column, its codes)
CHOICE_RULES = [
    ("accounting_accountingledgerbalance", "balance_type", (1, 2)),
    ("accounting_expenseentry", "mode", (1, 2)),
    ("accounting_incomeentry", "mode", (1, 2)),
    ("accounting_journalparticular", "type", (1, 2)),
    ("canteen_canteenitem", "food_type", (0, 1, 2)),
    ("canteen_canteenplan", "kind", (1, 2)),
    ("canteen_canteensale", "buyer_type", (1, 2, 3)),
    ("canteen_canteensale", "payment", (1, 2, 3)),
    ("canteen_canteensettings", "run_by", (1, 2)),
    ("canteen_canteentransaction", "kind", (1, 2, 3, 6, 7)),
    ("canteen_canteentransaction", "mode", (1, 2, 3, 4)),
    ("extra_billing_billingparty", "party_type", (1, 2, 3, 4, 5, 6)),
    ("extra_billing_extrainvoice", "mode", (1, 2, 3, 4)),
    ("hostel_hostel", "hostel_type", (1, 2, 3)),
    ("hostel_hostelallocation", "status", (1, 2, 3)),
    ("hostel_hostelattendance", "status", (1, 2, 3, 4)),
    ("hostel_hostelcomplaint", "category", (1, 2, 3, 4, 5, 6, 7, 8)),
    ("hostel_hostelcomplaint", "priority", (1, 2, 3)),
    ("hostel_hostelcomplaint", "status", (1, 2, 3, 4)),
    ("hostel_hosteldisciplinerecord", "severity", (1, 2, 3)),
    ("hostel_hostelleave", "leave_type", (1, 2, 3, 4)),
    ("hostel_hostelleave", "status", (1, 2, 3, 4)),
    ("hostel_hostelmessmenu", "day_of_week", (1, 2, 3, 4, 5, 6, 7)),
    ("hostel_hostelmessmenu", "meal", (1, 2, 3, 4)),
    ("hostel_hostelroom", "status", (1, 2, 3)),
    ("main_birthdaytemplate", "audience", ("staff", "student")),
    ("main_calendarevent", "color", ("#0000FF", "#008000", "#800080", "#FF0000", "#FFFF00")),
    ("main_calendarevent", "type", (1, 2, 3, 4, 5)),
    ("main_classinfo", "education_level", (1, 2, 3, 4, 5, 8, 9, 10)),
    ("main_classinfo", "faculty", (1, 2, 3, 4, 5, 6)),
    ("main_classinfo", "grade", (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)),
    ("main_classinfo", "semester", (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)),
    ("main_classinfo", "year", (1, 2, 3, 4)),
    ("main_course", "education_level", (1, 2, 3, 4, 5, 8, 9, 10)),
    ("main_course", "faculty", (1, 2, 3, 4, 5, 6)),
    ("main_documentstyle", "font_family", ("mono", "sans", "serif", "system")),
    ("main_documentstyle", "theme", ("classic", "compact", "elegant", "formal", "modern", "royal", "vintage")),
    ("main_gradingrules", "type", (1, 2, 4)),
    ("main_historylog", "action", (1, 2, 3, 4)),
    ("main_homeworksubmission", "status", (1, 2)),
    ("main_idcardtemplate", "card_type", ("staff", "student")),
    ("main_inventorytransaction", "txn_type", (1, 2, 3, 4)),
    ("main_notificationhistory", "recipient_role", ("staff", "student")),
    ("main_notificationhistory", "status", (1, 2, 3)),
    ("main_schoolhiddeneducationlevel", "education_level", (1, 2, 3, 4, 5, 8, 9, 10)),
    ("main_seatplanroom", "order_by", (1, 2, 3, 4)),
    ("main_seatplanroomclass", "order_by", (1, 2, 3, 4)),
    ("main_smslog", "sms_type", (1, 2, 3, 4, 5, 6, 7, 8, 9)),
    ("main_smstemplate", "type", (1, 2, 3, 4, 5, 7)),
    ("main_staff", "status", (1, 2, 3, 4)),
    ("main_staffinvoice", "mode", (1, 2, 3, 4)),
    ("main_staffotherinfo", "blood_group", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
    ("main_staffotherinfo", "ethnicity", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)),
    ("main_staffotherinfo", "gender", (1, 2, 3)),
    ("main_staffotherinfo", "marrital_status", (1, 2)),
    ("main_staffotherinfo", "sport", (0, 1, 2, 3, 4)),
    ("main_student", "gender", (1, 2, 3)),
    ("main_student", "status", (1, 2, 3)),
    ("main_studentguardianinfo", "father_occupation", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
    ("main_studentguardianinfo", "grandfather_occupation", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
    ("main_studentguardianinfo", "mother_occupation", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
    ("main_studentinvoice", "mode", (1, 2, 3, 4)),
    ("main_studentotherinfo", "blood_group", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
    ("main_studentotherinfo", "ethnicity", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)),
    ("main_studentotherinfo", "sport", (0, 1, 2, 3, 4)),
    ("main_subject", "type", (1, 2)),
    ("pdftools_signfield", "kind", (1, 2, 3, 4)),
    ("rfid_device", "direction", ("in", "out")),
    ("rfid_device", "reader_kind", ("uhf", "zk_push")),
    ("rfid_device", "state", ("connecting", "offline", "online")),
    ("rfid_devicecommand", "status", ("done", "failed", "pending", "sent")),
]

# A composite key needs a unique key on exactly these columns to point at.
CHAIN_PARENTS = [
    ("hostel_hostelbed", "id, room_id"),
    ("hostel_hostelroom", "id, hostel_id"),
    ("hostel_hostelblock", "id, hostel_id"),
    ("hostel_hostelroomtype", "id, hostel_id"),
]

# (key name, child table, its columns, parent table, the parent's columns)
CHAIN_LINKS = [
    ("chain_allocation_bed_in_room", "hostel_hostelallocation", "bed_id, room_id", "hostel_hostelbed", "id, room_id"),
    ("chain_allocation_room_in_hostel", "hostel_hostelallocation", "room_id, hostel_id", "hostel_hostelroom", "id, hostel_id"),
    ("chain_complaint_room_in_hostel", "hostel_hostelcomplaint", "room_id, hostel_id", "hostel_hostelroom", "id, hostel_id"),
    ("chain_room_block_in_hostel", "hostel_hostelroom", "block_id, hostel_id", "hostel_hostelblock", "id, hostel_id"),
    ("chain_room_type_in_hostel", "hostel_hostelroom", "room_type_id, hostel_id", "hostel_hostelroomtype", "id, hostel_id"),
]

DEBIT, CREDIT = 1, 2


def choice_rule_name(table, column):
    return f"chk_{table}_{column}"[:58] + "_code"


def sql_literal(value):
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return str(int(value))


def choice_condition(column, codes):
    return f"{column} IS NULL OR {column} IN ({', '.join(sql_literal(v) for v in codes)})"


def outside_codes(column, codes):
    return f"NOT ({choice_condition(column, codes)})"


def chain_index(table, columns):
    return ("uniq_" + table + "_" + columns.replace(", ", "_"))[:63]


def add_choice_rules(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for table, column, codes in CHOICE_RULES:
            name = choice_rule_name(table, column)
            cursor.execute("SELECT 1 FROM pg_constraint WHERE conname = %s", [name])
            if cursor.fetchone() is not None:
                continue
            # A CHECK runs on every save of the row. Left NOT VALID over an old
            # bad code, it would make that row impossible to save at all, so a
            # column gets its rule only once it is clean.
            cursor.execute(f"SELECT 1 FROM {table} WHERE {outside_codes(column, codes)} LIMIT 1")
            if cursor.fetchone() is not None:
                print(f"\n  SKIPPED {name}: {table}.{column} holds a value outside its codes")
                continue
            cursor.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({choice_condition(column, codes)}) NOT VALID"
            )
            try:
                cursor.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")
            except IntegrityError:
                # A bad code arrived after the look above.
                cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
                print(f"\n  SKIPPED {name}: {table}.{column} holds a value outside its codes")


def drop_choice_rules(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for table, column, _codes in CHOICE_RULES:
            cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {choice_rule_name(table, column)}")


def add_chain_keys(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for table, columns in CHAIN_PARENTS:
            index = chain_index(table, columns)
            # A failed CONCURRENTLY build leaves an invalid index, which IF NOT EXISTS would then keep for good.
            cursor.execute("SELECT 1 FROM pg_index WHERE indexrelid = to_regclass(%s) AND NOT indisvalid", [index])
            if cursor.fetchone() is not None:
                cursor.execute(f"DROP INDEX CONCURRENTLY {index}")
            cursor.execute(f"CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS {index} ON {table} ({columns})")
        for name, child, columns, parent, parent_columns in CHAIN_LINKS:
            cursor.execute("SELECT 1 FROM pg_constraint WHERE conname = %s", [name])
            if cursor.fetchone() is None:
                cursor.execute(
                    f"ALTER TABLE {child} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
                    f"REFERENCES {parent} ({parent_columns}) DEFERRABLE INITIALLY DEFERRED NOT VALID"
                )
            try:
                cursor.execute(f"ALTER TABLE {child} VALIDATE CONSTRAINT {name}")
            except IntegrityError:
                print(f"\n  NOT VALIDATED {name}: {child} has rows whose ({columns}) do not match")


def drop_chain_keys(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for name, child, _columns, _parent, _parent_columns in CHAIN_LINKS:
            cursor.execute(f"ALTER TABLE {child} DROP CONSTRAINT IF EXISTS {name}")
        for table, columns in CHAIN_PARENTS:
            cursor.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {chain_index(table, columns)}")


# A row trigger, deferred to the commit: by then every line of the voucher is
# written, whatever order the application wrote them in. A journal that is not
# live (voided), or no longer there, is not checked.
JOURNAL_BALANCE = f"""
CREATE OR REPLACE FUNCTION accounting_journal_balances() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    journal bigint;
    debit numeric;
    credit numeric;
BEGIN
    IF TG_TABLE_NAME = 'accounting_journalentry' THEN
        journal := NEW.id;
    ELSIF TG_OP = 'DELETE' THEN
        journal := OLD.entry_id;
    ELSE
        journal := NEW.entry_id;
    END IF;
    SELECT coalesce(sum(p.amount) FILTER (WHERE p.type = {DEBIT}), 0),
           coalesce(sum(p.amount) FILTER (WHERE p.type = {CREDIT}), 0)
      INTO debit, credit
      FROM accounting_journalentry e
      LEFT JOIN accounting_journalparticular p ON p.entry_id = e.id
     WHERE e.id = journal AND e.is_active;
    IF debit IS DISTINCT FROM credit THEN
        RAISE EXCEPTION 'journal % does not balance: debits % and credits %', journal, debit, credit
            USING ERRCODE = 'check_violation';
    END IF;
    -- an UPDATE that moves a line to another journal leaves the first one to check too
    IF TG_TABLE_NAME = 'accounting_journalparticular' AND TG_OP = 'UPDATE' AND OLD.entry_id <> NEW.entry_id THEN
        SELECT coalesce(sum(p.amount) FILTER (WHERE p.type = {DEBIT}), 0),
               coalesce(sum(p.amount) FILTER (WHERE p.type = {CREDIT}), 0)
          INTO debit, credit
          FROM accounting_journalentry e
          LEFT JOIN accounting_journalparticular p ON p.entry_id = e.id
         WHERE e.id = OLD.entry_id AND e.is_active;
        IF debit IS DISTINCT FROM credit THEN
            RAISE EXCEPTION 'journal % does not balance: debits % and credits %', OLD.entry_id, debit, credit
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS journal_lines_balance ON accounting_journalparticular;
CREATE CONSTRAINT TRIGGER journal_lines_balance
    AFTER INSERT OR UPDATE OR DELETE ON accounting_journalparticular
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION accounting_journal_balances();

-- a voided journal brought back must balance as well
DROP TRIGGER IF EXISTS journal_revived_balances ON accounting_journalentry;
CREATE CONSTRAINT TRIGGER journal_revived_balances
    AFTER UPDATE OF is_active ON accounting_journalentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.is_active AND NOT OLD.is_active)
    EXECUTE FUNCTION accounting_journal_balances();
"""

DROP_JOURNAL_BALANCE = """
DROP TRIGGER IF EXISTS journal_revived_balances ON accounting_journalentry;
DROP TRIGGER IF EXISTS journal_lines_balance ON accounting_journalparticular;
DROP FUNCTION IF EXISTS accounting_journal_balances();
"""


def add_journal_balance(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(JOURNAL_BALANCE)


def drop_journal_balance(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(DROP_JOURNAL_BALANCE)


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("main", "0123_mobile_app_module"),
        ("accounting", "0005_seed_missing_accounting_years"),
        ("hostel", "0001_initial"),
        ("extra_billing", "0002_more_normalized_tables"),
        ("canteen", "0008_units_products_and_discounts"),
        ("pdftools", "0001_initial"),
        ("rfid", "0004_encrypted_secrets"),
    ]

    operations = [
        migrations.RunPython(add_choice_rules, drop_choice_rules),
        migrations.RunPython(add_chain_keys, drop_chain_keys),
        migrations.RunPython(add_journal_balance, drop_journal_balance),
    ]
