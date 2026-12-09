import re

from rest_framework import serializers

#
from ..models.ClassPeriod import ClassPeriod
from ..models.FiscalYears import AcademicYear
from ..models.Staff import Staff
from ..models.Subject import Subject

PERIOD_KEY = re.compile(r"^[0-9]{1,2}$")
MAX_PERIODS = 15


class ClassPeriodSerializer(serializers.ModelSerializer):
    """A class's timetable: {period: subject id} and {period: teacher id}.

    The ids in the two maps were never checked, and the timetable is read back
    with each teacher's full name. So a school could save any staff id, of any
    school, into its own timetable and read that person's name back: walking
    the ids listed every school's staff. Every id is now a subject or a staff
    member of the class's own school, and the year is the school's own.

    A subject may be another class's of the same school: real timetables
    reuse them (a class carried into a new year keeps last year's subjects).
    """

    academic_year = serializers.PrimaryKeyRelatedField(
        queryset=AcademicYear.objects.all()
    )

    class Meta:
        model = ClassPeriod
        fields = "__all__"

    def to_representation(self, data):
        return data

    def validate_period_count(self, value):
        if value is None or not 0 <= value <= MAX_PERIODS:
            raise serializers.ValidationError(
                f"A day has between 0 and {MAX_PERIODS} periods."
            )
        return value

    def validate(self, attrs):
        class_info = attrs.get("class_info") or getattr(self.instance, "class_info", None)
        if class_info is None:
            raise serializers.ValidationError({"class_info": "Which class?"})
        school_id = class_info.school_id
        year = attrs.get("academic_year")
        if year is not None and year.school_id != school_id:
            raise serializers.ValidationError(
                {"academic_year": "That year is not this school's."}
            )
        for field, model, noun in (
            ("subjects", Subject, "subject"),
            ("teachers", Staff, "teacher"),
        ):
            if field in attrs:
                attrs[field] = self.school_ids_by_period(
                    attrs[field], field, model, noun, school_id
                )
        return attrs

    @staticmethod
    def school_ids_by_period(value, field, model, noun, school_id):
        """{period: id} with every key a period number and every id one of the
        school's own records of `model`; an empty period may be left out."""
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise serializers.ValidationError({field: "Expected periods and their ids."})
        if len(value) > MAX_PERIODS:
            raise serializers.ValidationError({field: f"At most {MAX_PERIODS} periods."})
        cleaned = {}
        for period, record_id in value.items():
            if not isinstance(period, str) or not PERIOD_KEY.match(period):
                raise serializers.ValidationError({field: f"'{period}' is not a period."})
            if record_id in (None, ""):
                continue
            if isinstance(record_id, bool):
                raise serializers.ValidationError({field: f"Period {period}: not a {noun}."})
            try:
                record_id = int(record_id)
            except (TypeError, ValueError):
                raise serializers.ValidationError({field: f"Period {period}: not a {noun}."})
            cleaned[period] = record_id
        ids = set(cleaned.values())
        known = set(
            model.objects.filter(id__in=ids, school_id=school_id).values_list("id", flat=True)
        )
        unknown = sorted((p for p, record_id in cleaned.items() if record_id not in known), key=int)
        if unknown:
            periods = ", ".join(unknown)
            raise serializers.ValidationError(
                {field: f"Period {periods}: choose a {noun} of this school."}
            )
        return cleaned
