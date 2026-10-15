from django.conf import settings
from django.test import SimpleTestCase


class CeleryConfigTests(SimpleTestCase):
    def test_app_is_configured_from_settings(self):
        from core.celery import app

        self.assertEqual(app.main, "sanadi")
        self.assertIs(app.conf.task_acks_late, True)
        self.assertEqual(app.conf.worker_prefetch_multiplier, 1)
        self.assertIs(app.conf.task_ignore_result, True)
        self.assertEqual(app.conf.task_time_limit, 900)
        self.assertEqual(app.conf.task_soft_time_limit, 840)
        self.assertEqual(app.conf.broker_transport_options["visibility_timeout"], 1800)
        self.assertEqual(app.conf.timezone, "Africa/Tunis")

    def test_visibility_timeout_exceeds_hard_limit(self):
        from core.celery import app

        self.assertGreater(
            app.conf.broker_transport_options["visibility_timeout"],
            app.conf.task_time_limit,
        )

    def test_broker_url_comes_from_redis_url(self):
        from core.celery import app

        self.assertEqual(settings.CELERY_BROKER_URL, settings.REDIS_URL)
        self.assertEqual(app.conf.broker_url, settings.REDIS_URL)

    def test_tests_run_tasks_eagerly(self):
        from core.celery import app

        self.assertIs(app.conf.task_always_eager, True)
