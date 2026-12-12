"""Django management command storing platform account ids on contributors' handles."""

import csv

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Handle, SocialPlatform
from utils.helpers import parse_full_handle


class Command(BaseCommand):
    help = (
        "Store platform account ids from a CSV (person, platform, uid columns) "
        "in Handle.uid. Reports only, unless --apply is given."
    )

    def add_arguments(self, parser):
        """Add the CSV path and the --apply switch."""
        parser.add_argument("csv_path", type=str)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        """Match every CSV row to a handle and store its uid.

        :var planned: (handle, uid) pairs that can be stored
        :type planned: list
        :var claimed: uid -> person, per platform, to catch one account under two names
        :type claimed: dict
        """
        with open(options["csv_path"], newline="") as csv_file:
            rows = [row for row in csv.DictReader(csv_file) if row.get("uid")]

        planned, claimed = [], {}
        for row in rows:
            person, uid = row["person"].strip(), row["uid"].strip()
            platform = SocialPlatform.objects.filter(name=row["platform"]).first()
            if platform is None:
                self.stdout.write(f"UNKNOWN PLATFORM {row['platform']}: {person}")
                continue

            _, name = parse_full_handle(person)
            handle = Handle.objects.filter(platform=platform, handle=name).first()
            if handle is None:
                handle = Handle.objects.filter(
                    platform=platform, handle__iexact=name
                ).first()
            if handle is None:
                self.stdout.write(f"NO HANDLE {platform.name}: {person}")
                continue

            key = (platform.pk, uid)
            if key in claimed and claimed[key] != handle.contributor_id:
                self.stdout.write(
                    f"SAME ACCOUNT {platform.name} {uid}: {person} and "
                    f"contributor {claimed[key]}"
                )
                continue
            claimed[key] = handle.contributor_id

            other = Handle.objects.filter(platform=platform, uid=uid).exclude(
                pk=handle.pk
            )
            if handle.uid and handle.uid != uid or other.exists():
                self.stdout.write(f"CONFLICT {platform.name}: {person} ({uid})")
                continue

            if handle.uid != uid and all(h.pk != handle.pk for h, _ in planned):
                planned.append((handle, uid))

        self.stdout.write(f"{len(planned)} handle(s) to update")
        if not options["apply"]:
            return

        with transaction.atomic():
            for handle, uid in planned:
                handle.uid = uid
                handle.save(update_fields=["uid", "updated_at"])

        self.stdout.write(f"{len(planned)} handle(s) updated")
