from django.db import transaction

#
from rest_framework import serializers

#
from ..models.AccountingEconomicYear import AccountingEconomicYear
from ..models.AccountingLedger import AccountingLedger, AccountingLedgerBalance
from ..models import BALANCE_TYPE_CHOICES, BALANCE_CONFIG
from ..constants.ledger_groups import LEDGER_GROUPS_OPTIONS

LEDGER_GROUPS = frozenset(option.value for option in LEDGER_GROUPS_OPTIONS)


class AccountingLedgerSerializer(serializers.ModelSerializer):
    address = serializers.CharField(required=False)
    contact = serializers.CharField(required=False)
    # These are not part of AccountingLedger but will be passed in the request.
    # Fields for accounting-ledger-opening-balance.
    balance_type = serializers.ChoiceField(choices=BALANCE_TYPE_CHOICES)
    opening_balance = serializers.DecimalField(
        **BALANCE_CONFIG, required=False, allow_null=True
    )
    economic_year = serializers.IntegerField(write_only=True)

    class Meta:
        model = AccountingLedger
        fields = "__all__"

    # Allow unsigned opening-balance only! The side is balance_type's.
    def validate_opening_balance(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Opening balance must be non-negative.")
        return value

    def validate_ledger_group(self, value):
        if value not in LEDGER_GROUPS:
            raise serializers.ValidationError("Choose a ledger group from the chart of accounts.")
        return value

    def validate_economic_year(self, value):
        try:
            return AccountingEconomicYear.objects.get(pk=value)
        except AccountingEconomicYear.DoesNotExist:
            raise serializers.ValidationError("Invalid economic year ID")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # a ledger's balance lives in its own school's year: any year by id
        # alone let one school write a row into another school's books
        school = attrs.get("school") or getattr(self.instance, "school", None)
        year = attrs.get("economic_year")
        if year is not None and school is not None and year.school_id != school.id:
            raise serializers.ValidationError({"economic_year": "The fiscal year does not belong to this school."})
        return attrs

    def create(self, validated_data):
        # a ledger opened without a figure opens at nil
        opening_balance = validated_data.pop("opening_balance", None) or 0
        balance_type = validated_data.pop("balance_type")
        economic_year = validated_data.pop("economic_year")
        #
        with transaction.atomic():
            ledger = super().create(validated_data)

            AccountingLedgerBalance.objects.create(
                ledger=ledger,
                economic_year=economic_year,
                opening_balance=opening_balance,
                balance_type=balance_type,
            )

        return ledger

    def update(self, instance, validated_data):
        # a rename or a new contact sends neither: the balance stays as it is
        opening_balance = validated_data.pop("opening_balance", None)
        balance_type = validated_data.pop("balance_type", None)
        economic_year = validated_data.pop("economic_year", None)
        #
        with transaction.atomic():
            ledger = super().update(instance, validated_data)

            if opening_balance is not None and balance_type is not None and economic_year is not None:
                AccountingLedgerBalance.objects.update_or_create(
                    ledger=ledger,
                    economic_year=economic_year,
                    defaults={
                        "opening_balance": opening_balance,
                        "balance_type": balance_type,
                    },
                )

        return ledger


"""
still has some issues and unnecessary things in update! in create, 
and why not update or create in update? (atomicity tries update/create/fail automatically), 
and will integer value be allowed in accountingledgerbalance.create??
"""
