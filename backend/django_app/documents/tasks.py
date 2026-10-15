from __future__ import annotations

from celery import shared_task

from core.ai_tasks import AI_TASK_OPTIONS, retry_or_fail
from documents.models import MedicalDocument
from documents.services.pipeline import extract_document


@shared_task(name="documents.process_upload", **AI_TASK_OPTIONS)
def process_upload(self, doc_id: str) -> None:
    doc = MedicalDocument.objects.filter(pk=doc_id).first()
    # Redelivery after a worker crash, or a swept row: only a pending document is worked on.
    if doc is None or doc.processing_status != MedicalDocument.ProcessingStatus.PENDING:
        return

    def fail(reason: str) -> None:
        doc.processing_status = MedicalDocument.ProcessingStatus.FAILED
        doc.error_message = reason
        doc.save(update_fields=["processing_status", "error_message", "updated_at"])

    try:
        extract_document(doc)
    except Exception as exc:
        retry_or_fail(self, exc, fail)
