from django.db import IntegrityError, transaction
from rest_framework.response import Response

from ..engine import workflow
from ..models import PdfWorkflow, PdfWorkflowStep
from .BaseViews import PdfToolsView

MOST = 60


def shown(row):
    steps = [{"tool": s.tool, "options": s.options} for s in row.steps.all()]
    return {"id": row.id, "name": row.name, "created_by": row.created_by, "steps": steps}


class PdfWorkflowView(PdfToolsView):
    """The school's saved workflows: shared by everyone there who has the PDF tools."""

    def rows(self, request):
        return PdfWorkflow.objects.filter(school_id=self.school_id(request), is_active=True).prefetch_related("steps")

    def get(self, request):
        return Response({"workflows": [shown(r) for r in self.rows(request).order_by("name")]})

    def post(self, request):
        return self.save(request, None)

    def put(self, request):
        row = self.rows(request).filter(pk=self.as_record_id(request.data.get("id"))).first()
        return self.save(request, row) if row else self.RESPONSE__NOT_FOUND

    def delete(self, request):
        row = self.rows(request).filter(pk=self.as_record_id(request.query_params.get("id"))).first()
        if not row:
            return self.RESPONSE__NOT_FOUND
        row.is_active = False
        row.save(update_fields=["is_active", "updated_at"])
        return Response({"message": f"{row.name} was deleted."})

    def save(self, request, row):
        school = self.school_id(request)
        if not school:
            return self.RESPONSE__INVALID_REQUEST
        name = request.data.get("name")
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not 2 <= len(name) <= 80:
            return self.refuse("Give the workflow a name of 2 to 80 letters.")
        steps = workflow.check(request.data.get("steps"))
        if any(s["options"].get("password") or s["options"].get("again") for s in steps):
            # it would be kept readable, for everyone at the school
            return self.refuse("A password cannot be saved in a workflow. Leave Protect and Unlock out of it, or run it without saving.")
        if row is None and self.rows(request).count() >= MOST:
            return self.refuse(f"A school can save {MOST} workflows. Delete one first.")
        try:
            with transaction.atomic():
                if row is None:
                    row = PdfWorkflow(school_id=school, created_by=self.entered_by(request, school))
                row.name = name
                row.save()
                row.steps.all().delete()
                PdfWorkflowStep.objects.bulk_create(
                    PdfWorkflowStep(workflow=row, position=n, tool=s["tool"], options=s["options"]) for n, s in enumerate(steps, 1)
                )
        except IntegrityError:
            return self.refuse("Another workflow already has that name.")
        return Response({"message": "Saved.", "workflow": shown(PdfWorkflow.objects.prefetch_related("steps").get(pk=row.pk))})
