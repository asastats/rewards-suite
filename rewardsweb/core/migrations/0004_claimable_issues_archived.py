from django.db import migrations


def archive_claimable(apps, schema_editor):
    """Issues are archived at allocation now; claimable is no longer used."""
    Issue = apps.get_model("core", "Issue")
    Issue.objects.filter(status="claimable").update(status="archived")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_contribution_allocated"),
    ]

    operations = [
        migrations.RunPython(archive_claimable, migrations.RunPython.noop),
    ]
