"""Medical documents live in a private directory no URL serves; views stream them after an access check."""

from __future__ import annotations

from os.path import basename

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage


def _storage() -> FileSystemStorage:
    return FileSystemStorage(location=settings.DOCUMENTS_ROOT)


def upload_medical_file(storage_path: str, data: bytes, content_type: str) -> None:
    _storage().save(storage_path, ContentFile(data))


def read_medical_file(storage_path: str) -> bytes:
    with _storage().open(storage_path, "rb") as fh:
        return fh.read()


def create_download_payload(document_or_path) -> dict[str, object]:
    storage_path = getattr(document_or_path, "storage_path", document_or_path)
    original_filename = getattr(document_or_path, "original_filename", basename(storage_path))
    storage = _storage()
    if not storage.exists(storage_path):
        raise FileNotFoundError(storage_path)
    return {"type": "file", "content": storage.open(storage_path, "rb"), "filename": original_filename}
