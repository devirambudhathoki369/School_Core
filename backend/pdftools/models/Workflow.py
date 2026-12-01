"""Saved workflows: tools run one after another.

    SchoolAdmin 1 ──── 0..* PdfWorkflow 1 ──── 1..12 PdfWorkflowStep

A step's `options` is JSON because each tool has its own; they are checked
against the tool's own list (engine/registry.py) when saved and when run.
"""

from django.db.models import CASCADE, CharField, CheckConstraint, ForeignKey, JSONField, Model, Q, SmallIntegerField, UniqueConstraint

from main.models.BaseModel import BaseModel


class PdfWorkflow(BaseModel):
    school = ForeignKey("main.SchoolAdmin", on_delete=CASCADE, related_name="pdf_workflows")
    name = CharField(max_length=80)
    created_by = CharField(max_length=80)

    class Meta:
        constraints = [
            UniqueConstraint(fields=["school", "name"], condition=Q(is_active=True), name="pdf_workflow_name_once"),
        ]

    def __str__(self):
        return f"{self.school_id}:{self.name}"


class PdfWorkflowStep(Model):
    workflow = ForeignKey(PdfWorkflow, on_delete=CASCADE, related_name="steps", db_index=False)
    position = SmallIntegerField()
    tool = CharField(max_length=30)
    options = JSONField(default=dict)

    class Meta:
        ordering = ("position",)
        constraints = [
            UniqueConstraint(fields=["workflow", "position"], name="pdf_workflow_step_once"),
            CheckConstraint(condition=Q(position__gte=1, position__lte=12), name="pdf_workflow_step_position"),
        ]
