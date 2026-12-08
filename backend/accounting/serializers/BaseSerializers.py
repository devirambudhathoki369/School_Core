from django.db import transaction
from django.db.models import Q, Max

#
from rest_framework import serializers
from decimal import Decimal, InvalidOperation

#
from ..models.BaseModels import BaseEntry
from ..models import BALANCE_TYPE_CHOICES

INCOME_ENTRY, EXPENSE_ENTRY = 1, 2
DEBIT, CREDIT = 1, 2
SIDES = {value for value, _ in BALANCE_TYPE_CHOICES}
# The particulars' amount column: 18 digits, 2 of them after the point.
LARGEST_AMOUNT = Decimal("9999999999999999.99")


def line_amount(value):
    """A line's amount as a Decimal of at most two places, or ValidationError.
    Amounts arrive as JSON numbers or as strings; floats go through str() so
    0.1 stays 0.1."""
    if isinstance(value, bool) or value in (None, ""):
        raise serializers.ValidationError({"particulars": "Every line needs an amount."})
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise serializers.ValidationError({"particulars": f"{value!r} is not an amount."})
    if not amount.is_finite() or abs(amount) > LARGEST_AMOUNT:
        raise serializers.ValidationError({"particulars": f"{value!r} is not an amount."})
    if amount != amount.quantize(Decimal("0.01")):
        raise serializers.ValidationError({"particulars": "Amounts have at most two decimal places."})
    return amount.quantize(Decimal("0.01"))


class BaseEntrySerializer(serializers.ModelSerializer):
    """
    expects ParticularModel to create Particular instances.
    """

    _voucher_id = serializers.SerializerMethodField(required=False)
    remarks = serializers.CharField(required=False)
    particulars = serializers.ListField()  # particulars[]

    @property
    def is_journal(self):
        return getattr(self.Meta.model, "KEY", None) == "JRV"

    @property
    def has_major_ledger(self):
        # income and expense vouchers carry their cash/bank ledger in the
        # header, and its line is written from the others' total
        return getattr(self.Meta.model, "KEY", None) in ("INV", "EXV")

    def validate_particulars(self, rows):
        """
        Every line, normalized: {ledger: int, amount: Decimal, remarks: str}
        plus `type` (1 Dr / 2 Cr) on a journal's lines and `id` on a line
        that already exists. A line used to reach the database as the client
        sent it, so an amount of "1200.50" made an edit fail half way and a
        journal line without a side was refused only by the NOT NULL.
        """
        clean = []
        for row in rows:
            if not isinstance(row, dict):
                raise serializers.ValidationError("Invalid particular.")
            ledger = row.get("ledger")
            if isinstance(ledger, bool):
                raise serializers.ValidationError("Invalid ledger.")
            try:
                ledger = int(ledger)
            except (TypeError, ValueError):
                raise serializers.ValidationError("Every line needs a ledger.")
            line = {
                "ledger": ledger,
                "amount": line_amount(row.get("amount")),
                "remarks": str(row.get("remarks") or "")[:250],
            }
            if row.get("id") not in (None, ""):
                try:
                    line["id"] = int(row["id"])
                except (TypeError, ValueError):
                    raise serializers.ValidationError("Invalid particular.")
            if self.is_journal:
                if row.get("type") not in SIDES:
                    raise serializers.ValidationError("Every journal line is a debit (1) or a credit (2).")
                line["type"] = row["type"]
            clean.append(line)
        return clean

    def validate_double_entry(self, attrs):
        """
        The voucher must move something, and a journal must balance.

        A journal is Dr = Cr by definition. A line may carry a negative
        amount -- schools write "less" lines and reverse an income by a
        negative credit -- so the sides are compared as signed sums, which is
        what every report adds up. Measured on the production copy before
        this was enforced: every live voucher passes.
        """
        rows = attrs.get("particulars")
        if rows is None:
            return
        if not rows:
            raise serializers.ValidationError({"particulars": "A voucher needs at least one line."})
        if self.is_journal:
            debit = sum((r["amount"] for r in rows if r["type"] == DEBIT), Decimal("0"))
            credit = sum((r["amount"] for r in rows if r["type"] == CREDIT), Decimal("0"))
            if debit != credit:
                raise serializers.ValidationError(
                    {"particulars": f"Debits ({debit:,.2f}) and credits ({credit:,.2f}) must be equal."}
                )
            if all(r["amount"] == 0 for r in rows):
                raise serializers.ValidationError({"particulars": "A journal of nothing moves nothing."})
            return
        if self.has_major_ledger:
            instance = getattr(self, "instance", None)
            major = attrs.get("ledger") or getattr(instance, "ledger", None)
            major_id = getattr(major, "id", None)
            # On an edit the client sends the header ledger's own line back
            # (it is rewritten from the others); on a new voucher it is added
            # here, so a line of its own would count it twice.
            existing_major = getattr(instance, "ledger_id", None)
            own = [r for r in rows if r["ledger"] in (major_id, existing_major)]
            if len(own) > (1 if instance is not None else 0):
                raise serializers.ValidationError(
                    {"particulars": "The voucher's cash or bank ledger cannot also be one of its lines."}
                )
            others = [r for r in rows if r["ledger"] not in (major_id, existing_major)]
            if not others:
                raise serializers.ValidationError({"particulars": "A voucher needs at least one line."})
            if sum((r["amount"] for r in others), Decimal("0")) <= 0:
                raise serializers.ValidationError({"particulars": "A voucher's lines must add up to more than nothing."})

    def validate(self, attrs):
        """Keep every voucher inside its own open accounting fiscal year.

        The UI already makes a selected closed year read-only, but validation
        must live here too.  The voucher date is deliberately NOT range-checked
        against start_date/end_date: those are stored per school and are often
        stale or short (Ashad 31/32), which rejected valid entries.
        """
        attrs = super().validate(attrs)
        instance = getattr(self, "instance", None)
        economic_year = attrs.get("economic_year") or getattr(
            instance, "economic_year", None
        )
        school = attrs.get("school") or getattr(instance, "school", None)
        self.validate_ledgers_belong_to_school(attrs, school)
        self.validate_double_entry(attrs)

        if not economic_year:
            return attrs

        if school and economic_year.school_id != school.id:
            raise serializers.ValidationError(
                {"economic_year": "The fiscal year does not belong to this school."}
            )
        if economic_year.closed:
            raise serializers.ValidationError(
                {"economic_year": "This fiscal year is closed and cannot accept vouchers."}
            )
        return attrs

    def validate_ledgers_belong_to_school(self, attrs, school):
        """
        Every ledger a voucher touches must be its own school's.

        Ledger ids arrive from the client (the major `ledger` and each
        particular's `ledger`) and were never checked, so a school could post
        a voucher into ANOTHER school's ledgers — and that school's ledger
        report, trial balance and balance sheet would carry it.
        """
        if not school:
            return
        from ..models.AccountingLedger import AccountingLedger

        ledger_ids = set()
        major = attrs.get("ledger")
        if major is not None:
            ledger_ids.add(getattr(major, "id", major))
        for row in attrs.get("particulars") or []:
            if not isinstance(row, dict):
                raise serializers.ValidationError(
                    {"particulars": "Invalid particular."}
                )
            if row.get("ledger") not in (None, ""):
                ledger_ids.add(row.get("ledger"))
        if not ledger_ids:
            return
        try:
            ledger_ids = {int(i) for i in ledger_ids}
        except (TypeError, ValueError):
            raise serializers.ValidationError({"particulars": "Invalid ledger."})
        owned = AccountingLedger.objects.filter(
            id__in=ledger_ids, school=school
        ).count()
        if owned != len(ledger_ids):
            raise serializers.ValidationError(
                {"ledger": "The ledger does not belong to this school."}
            )

    # def get_voucher_id(self, obj):
    #     return obj.voucher_id

    def create(self, validated_data):
        particulars = validated_data.pop("particulars", [])
        school = validated_data.get("school")
        economic_year = validated_data.get("economic_year")
        if len(particulars) > 0 and school and economic_year:
            ParticularModel = getattr(self.Meta, "ParticularModel", None)
            if ParticularModel:
                entry_type_id = validated_data.pop("entry_type_id", None)
                with transaction.atomic():
                    # One counter numbers at a time per school and year: two
                    # saves at the same moment read the same highest number,
                    # and the second then broke the unique voucher number. The
                    # year row is the lock, as SchoolAdmin's is for receipts.
                    type(economic_year).objects.select_for_update().filter(pk=economic_year.pk).exists()
                    voucher_id = self.get_voucher_id(school, economic_year)
                    validated_data["voucher_id"] = voucher_id
                    entry_instance = super().create(validated_data)
                    # prepare particulars
                    if entry_type_id in [INCOME_ENTRY, EXPENSE_ENTRY]:
                        ledger_id = validated_data.get("ledger").id
                        total_amount = self.getParticularsTotal(particulars)
                        particulars = [
                            {"ledger": ledger_id, "amount": total_amount},
                            *particulars,
                        ]
                    particulars = [
                        ParticularModel(
                            entry=entry_instance,
                            ledger_id=attributes.pop("ledger"),
                            **attributes,
                        )
                        for attributes in particulars
                    ]
                    # bulk save particulars.
                    ParticularModel.objects.bulk_create(particulars)
                    return entry_instance

    def getParticularsTotal(self, particulars):
        return sum(Decimal(par.get("amount", 0)) for par in particulars)

    def get_voucher_id(self, school_id, economic_year_id):
        """
        Vouchers are numbered per school per economic year, so a freshly opened
        year always starts again at 1.

        Takes the highest number rather than the newest row: deleting the latest
        entry would otherwise hand its number back out and create a duplicate.
        """
        Model = getattr(self.Meta, "model", None)
        if Model:
            highest = Model.objects.filter(
                school=school_id, economic_year=economic_year_id
            ).aggregate(highest=Max("_voucher_id"))["highest"]
            return (highest or 0) + 1

    def update(self, instance, validated_data):
        entry_type_id = validated_data.pop("entry_type_id", None)
        updated_particulars = validated_data.pop("particulars", None)
        is_ie = entry_type_id in [INCOME_ENTRY, EXPENSE_ENTRY] or self.has_major_ledger
        if not updated_particulars:
            # the header alone: date, remarks, mode -- and, on an income or
            # expense voucher, its cash/bank ledger, whose line moves with it
            with transaction.atomic():
                new_ledger = validated_data.get("ledger")
                ParticularModel = getattr(self.Meta, "ParticularModel", None)
                if is_ie and new_ledger is not None and new_ledger.id != instance.ledger_id and ParticularModel:
                    ParticularModel.objects.filter(entry=instance, ledger_id=instance.ledger_id).update(
                        ledger_id=new_ledger.id
                    )
                for attr, value in validated_data.items():
                    setattr(instance, attr, value)
                instance.save()
                return instance
        updated_ledger_id, exisiting_ledger_id = None, None
        if is_ie:
            updated_ledger_id = (validated_data.get("ledger") or instance.ledger).id
            exisiting_ledger_id = instance.ledger_id
        ParticularModel = getattr(self.Meta, "ParticularModel", None)
        own_ids = set(ParticularModel.objects.filter(entry=instance).values_list("id", flat=True))
        if any(row.get("id") is not None and row["id"] not in own_ids for row in updated_particulars):
            raise serializers.ValidationError({"particulars": "A line belongs to another voucher."})
        to_create, to_update, update_ids = self.extractParticulars(
            updated_particulars, updated_ledger_id, exisiting_ledger_id
        )
        #
        return self.executeUpdate(
            instance,
            validated_data,
            to_create,
            to_update,
            update_ids,
        )

    particular_update_keys = ["ledger_id", "amount", "remarks"]

    def executeUpdate(self, entry, validated_data, to_create, to_update, update_ids):
        with transaction.atomic():
            ParticularModel = getattr(self.Meta, "ParticularModel", None)
            if ParticularModel:
                update_keys = list(self.particular_update_keys)
                if self.is_journal:
                    update_keys.append("type")
                # DELETE: a line the edit no longer holds is gone -- also when
                # every line it holds is new, which used to keep the old ones
                # beside them and double the voucher
                q = ~Q(id__in=update_ids) & Q(entry=entry.id)
                ParticularModel.objects.filter(q).delete()
                # UPDATE
                if len(to_update) > 0:
                    instances_to_update = []
                    saved_pars = self.getParticulars(entry, ParticularModel)
                    for e in to_update:
                        id = e.pop("id")
                        ins = saved_pars.get(id)
                        for key in update_keys:
                            setattr(ins, key, e.get(key))
                        instances_to_update.append(ins)
                    ParticularModel.objects.bulk_update(instances_to_update, update_keys)
                # CREATE
                if len(to_create) > 0:
                    instances_to_create = [
                        ParticularModel(
                            entry=entry,
                            **par,
                        )
                        for par in to_create
                    ]
                    ParticularModel.objects.bulk_create(instances_to_create)
                # instance update
                for attr, value in validated_data.items():
                    setattr(entry, attr, value)
                entry.save()
                return entry

    def extractParticulars(self, updated_pars, updated_ledger_id, exisiting_ledger_id):
        """
        from updated_pars,
        if id is in saved_pars, update them
        if id is only in saved_pars, delete them
        if id doesn't exist, create them!
        """
        to_create, to_update = [], []
        update_ids = []
        # handling major ledger as particular in income and expense entries!
        particulars_total = self.getParticularsTotal(updated_pars)
        majorLedgerParticularFound = False
        #
        for e in updated_pars:
            id = e.get("id")
            ledger_id = e.pop("ledger")
            e["ledger_id"] = ledger_id  #
            """
                if major ledger is already as particulars, 
                id of particular exists then goes for update 
                with updated_ledger_id (which may be changed or unchanged)
                this particular can't be changed in web, 
                so ledger_id will be same as existing major ledger id!
                using ledger id, we'll find one and update!
                else,
                needs to be created!
            """
            if ledger_id == exisiting_ledger_id:
                # update [only works for income and expense entries]
                e["ledger_id"] = updated_ledger_id
                particulars_total -= e.get("amount") or 0
                e["amount"] = particulars_total
                # remarks will be ""
                majorLedgerParticularFound = True
            if id:
                to_update.append(e)
                update_ids.append(id)
            else:
                to_create.append(e)
        if not majorLedgerParticularFound and updated_ledger_id:
            to_create.insert(
                0,
                {
                    "ledger_id": updated_ledger_id,
                    "amount": particulars_total,
                    "remarks": "",
                },
            )
        # print(to_create, to_update)
        return to_create, to_update, update_ids

    def getParticulars(self, entry, ParticularModel):
        pars = ParticularModel.objects.filter(entry=entry.id)
        pars = {par.id: par for par in pars}
        return pars

    class Meta:
        model = BaseEntry
        fields = "__all__"
