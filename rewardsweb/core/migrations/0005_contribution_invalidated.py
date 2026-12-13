from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0004_claimable_issues_archived"),
    ]

    operations = [
        migrations.AddField(
            model_name="contribution",
            name="invalidated",
            field=models.BooleanField(default=False),
        ),
    ]
