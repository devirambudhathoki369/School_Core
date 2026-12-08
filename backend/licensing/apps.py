from django.apps import AppConfig


class LicensingConfig(AppConfig):
    """Plans, subscriptions and the licence each school runs on (docs/LICENSING.md)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "licensing"
