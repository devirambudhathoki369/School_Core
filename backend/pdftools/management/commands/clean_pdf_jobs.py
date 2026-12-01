from django.core.management.base import BaseCommand

from pdftools.services.jobs import clean


class Command(BaseCommand):
    help = "Remove PDF tool files past their hour. The server does this itself as it is used; this is for a schedule."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="also the ones still within their hour")

    def handle(self, *args, **options):
        clean(everything=options["all"])
