"""The mobile app becomes a module like the others (main.SchoolModule).

A school had the app when SchoolAdmin.uses_mobile_app was true; it now has it
while its `mobile_app` grant is active, so a plan can include it or leave it
out (licensing/). This gives the grant to every school that had the column on.

The column stays one release as a mirror (main/methods/schoolModules._MIRRORED),
so code of the previous release reads the right answer during the deploy and
after a rollback. Reversing removes the grants and leaves the column as it is.
"""

from django.db import migrations, models


def grant_mobile_app(apps, schema_editor):
    Module = apps.get_model("main", "Module")
    SchoolAdmin = apps.get_model("main", "SchoolAdmin")
    SchoolModule = apps.get_model("main", "SchoolModule")
    # post_migrate adds catalog rows after every migration has run: this one
    # needs its row now
    Module.objects.get_or_create(code="mobile_app", defaults={"name": "Mobile app"})
    for school_id in SchoolAdmin.objects.filter(uses_mobile_app=True).values_list("id", flat=True):
        row, created = SchoolModule.objects.get_or_create(school_id=school_id, module_id="mobile_app")
        if not created and not row.is_active:
            row.is_active = True
            row.save(update_fields=["is_active"])


def take_back(apps, schema_editor):
    apps.get_model("main", "SchoolModule").objects.filter(module_id="mobile_app").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0122_homework_messages"),
    ]

    operations = [
        migrations.AlterField(
            model_name="schooladmin",
            name="uses_mobile_app",
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.RunPython(grant_mobile_app, take_back),
    ]
