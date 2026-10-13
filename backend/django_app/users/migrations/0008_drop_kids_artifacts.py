from django.db import migrations

# Owner decision: the kids feature was removed and its data is dropped, no archive.
KIDS_TABLES = [
    "kids_kidsinteraction",
    "kids_kidsprofile",
    "kids_kidsinstructiondocument",
    "kids_kidsinstructionchunk",
    "kids_kidsdailycheckin",
    "kids_kidsassistantturn",
    "kids_kidsstorysession",
]


def drop_kids_artifacts(apps, schema_editor):
    """Idempotent and a no-op on fresh databases: every statement tolerates missing objects."""
    for table in KIDS_TABLES:
        schema_editor.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    apps.get_model("contenttypes", "ContentType").objects.filter(app_label="kids").delete()
    schema_editor.execute("DELETE FROM django_migrations WHERE app = %s", ["kids"])


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0007_doctorprofile_is_verified"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(drop_kids_artifacts, migrations.RunPython.noop),
    ]
