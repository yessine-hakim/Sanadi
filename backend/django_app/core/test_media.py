import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

User = get_user_model()


class ProtectedMediaTests(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        (root / "uploads").mkdir()
        (root / "uploads" / "a.png").write_bytes(b"\x89PNG\r\n")
        (root / "uploads" / "page.html").write_text("<script>alert(1)</script>")
        (root / "uploads" / "scene.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        (root.parent / "outside.txt").write_text("secret")
        self.addCleanup((root.parent / "outside.txt").unlink)
        self._settings = override_settings(MEDIA_ROOT=root)
        self._settings.enable()
        self.addCleanup(self._settings.disable)
        self.client = APIClient()
        self.user = User.objects.create_user(username="u", password="x", role="patient")

    def _get(self, path: str):
        response = self.client.get(path)
        # Draining a streamed file lets the test client close it; calling response.close() here would fire
        # request_finished inside the test transaction and drop the DB connection.
        response.body = b"".join(response.streaming_content) if response.streaming else response.content
        return response

    def test_anonymous_is_refused(self) -> None:
        self.assertIn(self._get("/media/uploads/a.png").status_code, (401, 403))

    def test_signed_in_user_gets_the_file(self) -> None:
        self.client.force_authenticate(self.user)
        response = self._get("/media/uploads/a.png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        # FileResponse sends "inline; filename=..." on its own; what matters is that it is not forced to download.
        self.assertNotIn("attachment", response.get("Content-Disposition", ""))

    def test_html_and_svg_are_forced_to_download(self) -> None:
        self.client.force_authenticate(self.user)
        for name in ("page.html", "scene.svg"):
            self.assertEqual(self._get(f"/media/uploads/{name}")["Content-Disposition"], "attachment")

    def test_path_cannot_climb_out_of_media_root(self) -> None:
        self.client.force_authenticate(self.user)
        for path in ("/media/../outside.txt", "/media/uploads/../../outside.txt", "/media/%2e%2e/outside.txt"):
            response = self._get(path)
            self.assertIn(response.status_code, (400, 404), path)
            self.assertNotIn(b"secret", response.body)

    def test_missing_file_is_404(self) -> None:
        self.client.force_authenticate(self.user)
        self.assertEqual(self._get("/media/uploads/nope.png").status_code, 404)
