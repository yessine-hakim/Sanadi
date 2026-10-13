import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from documents.services.storage import create_download_payload, upload_medical_file


class PrivateDocumentStorageTests(SimpleTestCase):
    """Medical documents must never land under MEDIA_ROOT, which is reachable by URL."""

    def test_round_trip_lands_outside_media_root(self) -> None:
        with tempfile.TemporaryDirectory() as docs, tempfile.TemporaryDirectory() as media:
            with override_settings(DOCUMENTS_ROOT=docs, MEDIA_ROOT=media):
                upload_medical_file("patient_1/a.pdf", b"%PDF-1", "application/pdf")
                self.assertTrue((Path(docs) / "patient_1" / "a.pdf").is_file())
                self.assertEqual(list(Path(media).iterdir()), [])
                payload = create_download_payload("patient_1/a.pdf")
                self.assertEqual(payload["type"], "file")
                with payload["content"] as fh:
                    self.assertEqual(fh.read(), b"%PDF-1")

    def test_missing_file_raises_file_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as docs:
            with override_settings(DOCUMENTS_ROOT=docs):
                with self.assertRaises(FileNotFoundError):
                    create_download_payload("patient_1/missing.pdf")
