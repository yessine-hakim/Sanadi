from django.db import migrations
from django.db.models import F


def backfill(apps, schema_editor):
    # Profiles locked before the request time was recorded: updated_at is the best available stand-in.
    PsychologyProfile = apps.get_model("psychology", "PsychologyProfile")
    PsychologyProfile.objects.filter(
        physician_review_required=True, physician_review_requested_at__isnull=True
    ).update(physician_review_requested_at=F("updated_at"))


class Migration(migrations.Migration):

    dependencies = [
        ('psychology', '0007_psychologyprofile_physician_review_requested_at'),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
