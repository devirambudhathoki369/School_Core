"""A first catalog of plans and add-on prices, so the Plans & pricing page does
not open empty. Every figure here is the superadmin's to change there; this
only runs on a database with no plans yet, and never touches one that has.

Rupees, for a term of 1, 3, 6 or 12 BS months. Limits count running students
and employed staff; None is no limit.
"""

from decimal import Decimal

from django.db import migrations

PLANS = (
    {
        "code": "starter", "name": "Starter", "sort_order": 1,
        "description": "Everything every school gets, with exams and results. For a small school.",
        "max_students": 300, "max_staff": 30, "trial_days": 30,
        "prices": {1: 3200, 3: 9000, 6: 16500, 12: 30000},
        "modules": ("exams",),
    },
    {
        "code": "standard", "name": "Standard", "sort_order": 2,
        "description": "The school office on one system: exams, payroll, the accounts and the library.",
        "max_students": 800, "max_staff": 80, "trial_days": 30,
        "prices": {1: 6500, 3: 18000, 6: 33000, 12: 60000},
        "modules": ("exams", "payroll", "accounting", "library"),
    },
    {
        "code": "premium", "name": "Premium", "sort_order": 3,
        "description": "Standard, with the mobile app for students and parents, inventory and the PDF tools.",
        "max_students": 2000, "max_staff": 200, "trial_days": 30,
        "prices": {1: 10500, 3: 30000, 6: 55000, 12: 100000},
        "modules": ("exams", "payroll", "accounting", "library", "inventory", "mobile_app", "pdf_tools"),
    },
    {
        "code": "enterprise", "name": "Enterprise", "sort_order": 4,
        "description": "Every facility, the hostel and the canteen included, with no limit on students or staff.",
        "max_students": None, "max_staff": None, "trial_days": 30,
        "prices": {1: 16500, 3: 48000, 6: 88000, 12: 160000},
        "modules": (
            "exams", "payroll", "accounting", "library", "inventory", "mobile_app", "pdf_tools",
            "hostel", "extra_billing", "canteen",
        ),
    },
)

# a facility bought on its own, a year
ADDONS = {
    "exams": 10000, "payroll": 10000, "accounting": 15000, "library": 8000, "inventory": 8000,
    "hostel": 25000, "extra_billing": 8000, "canteen": 20000, "pdf_tools": 5000, "mobile_app": 25000,
}

NAMES = {
    "exams": "Exams & results", "payroll": "Payroll", "accounting": "Accounting", "library": "Library",
    "inventory": "Inventory", "hostel": "Hostel", "extra_billing": "Extra billing", "canteen": "Canteen",
    "pdf_tools": "PDF tools", "mobile_app": "Mobile app",
}


def seed(apps, schema_editor):
    Module = apps.get_model("main", "Module")
    Plan = apps.get_model("licensing", "Plan")
    PlanPrice = apps.get_model("licensing", "PlanPrice")
    PlanModule = apps.get_model("licensing", "PlanModule")
    AddonPrice = apps.get_model("licensing", "AddonPrice")
    # the catalog rows post_migrate would add only after every migration
    for code, name in NAMES.items():
        Module.objects.get_or_create(code=code, defaults={"name": name})
    if not Plan.objects.exists():
        for spec in PLANS:
            plan = Plan.objects.create(
                code=spec["code"], name=spec["name"], description=spec["description"],
                max_students=spec["max_students"], max_staff=spec["max_staff"],
                trial_days=spec["trial_days"], sort_order=spec["sort_order"], is_public=True,
            )
            for months, amount in spec["prices"].items():
                PlanPrice.objects.create(plan=plan, months=months, amount=Decimal(amount))
            for code in spec["modules"]:
                PlanModule.objects.create(plan=plan, module_id=code)
    if not AddonPrice.objects.exists():
        for code, amount in ADDONS.items():
            AddonPrice.objects.create(module_id=code, yearly_amount=Decimal(amount))


def unseed(apps, schema_editor):
    Plan = apps.get_model("licensing", "Plan")
    Subscription = apps.get_model("licensing", "Subscription")
    PlanRequest = apps.get_model("licensing", "PlanRequest")
    used = set(Subscription.objects.values_list("plan_id", flat=True)) | set(
        PlanRequest.objects.values_list("plan_id", flat=True)
    )
    Plan.objects.filter(code__in=[p["code"] for p in PLANS]).exclude(pk__in=used).delete()
    apps.get_model("licensing", "AddonPrice").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("licensing", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
