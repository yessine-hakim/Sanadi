import io
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIRequestFactory, force_authenticate

from documents.views import MeView
from kids.views import KidsChildPhotoUploadView

User = get_user_model()


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="PNG")
    return buffer.getvalue()


class UploadValidationTests(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._settings = override_settings(MEDIA_ROOT=self._tmp.name)
        self._settings.enable()
        self.addCleanup(self._settings.disable)
        self.child = User.objects.create_user(username="child", password="x", role="patient")
        self.factory = APIRequestFactory()

    def _upload_photo(self, name: str, content: bytes, content_type: str):
        request = self.factory.post(
            "/kids/child-photos/upload",
            {"file": SimpleUploadedFile(name, content, content_type=content_type)},
            format="multipart",
        )
        force_authenticate(request, user=self.child)
        return KidsChildPhotoUploadView.as_view()(request)

    def test_real_png_is_accepted(self) -> None:
        self.assertEqual(self._upload_photo("me.png", _png(), "image/png").status_code, 201)

    def test_html_named_file_claiming_to_be_an_image_is_rejected(self) -> None:
        self.assertEqual(self._upload_photo("x.html", b"<script>alert(1)</script>", "image/png").status_code, 400)

    def test_png_named_file_that_is_not_an_image_is_rejected(self) -> None:
        self.assertEqual(self._upload_photo("x.png", b"<script>alert(1)</script>", "image/png").status_code, 400)

    def test_real_image_with_a_script_extension_is_rejected(self) -> None:
        self.assertEqual(self._upload_photo("x.svg", _png(), "image/png").status_code, 400)

    def test_profile_picture_must_be_a_real_image(self) -> None:
        request = self.factory.patch(
            "/users/me",
            {"profile_picture": SimpleUploadedFile("x.html", b"<script>alert(1)</script>", content_type="image/png")},
            format="multipart",
        )
        force_authenticate(request, user=self.child)
        self.assertEqual(MeView.as_view()(request).status_code, 400)
        self.child.refresh_from_db()
        self.assertFalse(self.child.profile_picture)

    def test_profile_picture_is_stored_under_a_random_name(self) -> None:
        request = self.factory.patch(
            "/users/me",
            {"profile_picture": SimpleUploadedFile("me.png", _png(), content_type="image/png")},
            format="multipart",
        )
        force_authenticate(request, user=self.child)
        self.assertEqual(MeView.as_view()(request).status_code, 200)
        self.child.refresh_from_db()
        self.assertTrue(self.child.profile_picture.name.endswith(".png"))
        self.assertNotIn("me", self.child.profile_picture.name.rsplit("/", 1)[-1])
