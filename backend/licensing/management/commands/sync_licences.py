"""Bring every school's facilities and renew date in line with the
subscription in effect today.

    manage.py sync_licences            # write
    manage.py sync_licences --dry-run  # say what would change

Sends nothing and is safe to rerun. The scheduler runs it after midnight
(docker/scheduler.py, ENABLE_LICENCE_SYNC); each school is also synced on its
first request of the day, so this is the safety net, not the only way.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from licensing.models import Subscription
from licensing.services.entitlements import entitled_codes, refresh_school
from licensing.services.licence import licence_of
from main.methods.schoolModules import granted_modules


class Command(BaseCommand):
    help = "Bring every school's facilities and renew date in line with its subscription."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report only; change nothing.")

    def handle(self, *args, dry_run=False, **options):
        school_ids = sorted(set(Subscription.objects.values_list("school_id", flat=True)))
        changed = 0
        for school_id in school_ids:
            licence = licence_of(school_id)
            if dry_run:
                wanted = entitled_codes(school_id, licence) or set()
                have = granted_modules([school_id])[school_id]
                on, off = sorted(wanted - have), sorted(have - wanted)
            else:
                with transaction.atomic():
                    result = refresh_school(school_id)
                on, off = result["on"], result["off"]
            if on or off:
                changed += 1
                self.stdout.write(f"school {school_id} ({licence.state}): on {on or '-'}, off {off or '-'}")
        verb = "would change" if dry_run else "changed"
        self.stdout.write(f"{len(school_ids)} schools on subscriptions, {changed} {verb}.")
