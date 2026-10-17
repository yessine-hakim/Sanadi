from fastapi import HTTPException, UploadFile

from core.config import settings


def read_upload(upload: UploadFile) -> bytes:
    """Read an upload, or raise 413 when it is over UPLOAD_MAX_MB (reads at most one byte past the limit)."""
    max_bytes = settings.upload_max_mb * 1024 * 1024
    data = upload.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds maximum size of {settings.upload_max_mb} MB")
    return data
