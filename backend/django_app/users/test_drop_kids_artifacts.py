import importlib

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import connection, migrations
from django.test import TestCase

migration = importlib.import_module("users.migrations.0008_drop_kids_artifacts")


class DropKidsArtifactsTests(TestCase):
    def _tables(self):
        return set(connection.introspection.table_names())

    def test_drops_tables_and_bookkeeping_and_is_idempotent(self) -> None:
        with connection.schema_editor() as editor:
            editor.execute("CREATE TABLE kids_kidsprofile (id integer)")
            editor.execute("CREATE TABLE kids_kidsstorysession (id integer)")
            ContentType.objects.create(app_label="kids", model="kidsprofile")
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO django_migrations (app, name, applied) VALUES ('kids', '0001_initial', CURRENT_TIMESTAMP)"
                )
            migration.drop_kids_artifacts(apps, editor)
            migration.drop_kids_artifacts(apps, editor)  # second run must be a no-op

        self.assertFalse({"kids_kidsprofile", "kids_kidsstorysession"} & self._tables())
        self.assertFalse(ContentType.objects.filter(app_label="kids").exists())
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM django_migrations WHERE app = 'kids'")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_single_irreversible_run_python(self) -> None:
        ops = migration.Migration.operations
        self.assertEqual(len(ops), 1)
        self.assertIsInstance(ops[0], migrations.RunPython)
        self.assertIs(ops[0].reverse_code, migrations.RunPython.noop)
