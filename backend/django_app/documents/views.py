import logging
import os

from rest_framework import status, serializers
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from consent import policy as consent_policy
from consent.permissions import HasAIConsent
from rest_framework.response import Response
from rest_framework.views import APIView
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.http import FileResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from uuid import uuid4

from .api_schemas import DocumentListResponseSerializer, DocumentUploadSerializer, MeSerializer
from .models import MedicalDocument
from .serializers import MedicalDocumentSerializer, MedicalDocumentListSerializer
from users.access import can_access_patient_documents, parse_patient_pk, patient_exists
from core.ai_tasks import enqueue_after_commit
from monitoring.glycemic_service import refresh_glycemic_status
from .services.pipeline import UploadRejected, store_upload
from .tasks import process_upload
from .services.storage import create_download_payload

logger = logging.getLogger(__name__)


class MeView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        u = request.user
        data = {
            "id": str(u.pk),
            "username": u.username,
            "email": u.email,
            "email_verified": u.email_verified,
            "pending_email": u.pending_email,
            "role": getattr(u, "role", "patient"),
            "full_name": u.get_full_name() or u.username,
        }

        if getattr(u, "role", None) == "patient":
            p = getattr(u, "patient_profile", None)
            if p:
                data.update({
                    "age":                 p.age,
                    "date_of_birth":       p.date_of_birth.isoformat() if p.date_of_birth else None,
                    "gender":              p.gender,
                    "weight_kg":           float(p.weight_kg) if p.weight_kg else None,
                    "height_cm":           float(p.height_cm) if p.height_cm else None,
                    "hypertension":        p.hypertension,
                    "heart_disease":       p.heart_disease,
                    "smoking_status":      p.smoking_status,
                    "hba1c_level":         float(p.hba1c_level) if p.hba1c_level else None,
                    "blood_glucose_level": p.blood_glucose_level,
                    "diabetes_type":       p.diabetes_type,
                    "allergies":           p.allergies,
                    "blood_glucose_context": p.blood_glucose_context,
                    "diabetes_diagnosed":  p.diabetes_diagnosed,
                    "glycemic_values_updated_at": (
                        p.glycemic_values_updated_at.isoformat() if p.glycemic_values_updated_at else None
                    ),
                    "last_glucose":        f"{p.blood_glucose_level} mg/dL" if p.blood_glucose_level else None,
                    "carb_limit_per_meal_g": 60,
                })

        if getattr(u, "role", None) == "doctor":
            doctor_profile = getattr(u, "doctor_profile", None)
            data["is_verified"] = bool(doctor_profile and doctor_profile.is_verified)

        profile_picture_url = None
        if u.profile_picture:
            profile_picture_url = request.build_absolute_uri(u.profile_picture.url)
        data["profile_picture"] = profile_picture_url
        patient = getattr(u, "role", None) == "patient"
        data["consent"] = {
            "required_ok": consent_policy.required_ok(u),
            "camera": patient and consent_policy.has(u.pk, "camera"),
            "voice": patient and consent_policy.has(u.pk, "voice"),
            "version": consent_policy.CURRENT_VERSION,
        }
        return Response(data)

    def patch(self, request):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.db import IntegrityError
        from users.models import GlucoseContext, PatientProfile

        u = request.user
        data = request.data

        # validate before anything is saved: a 400 must leave the user row untouched too
        if getattr(u, "role", None) == "patient" and data.get("blood_glucose_context") not in (None, "", *GlucoseContext.values):
            return Response(
                {"detail": {"blood_glucose_context": [f"Must be one of: {', '.join(GlucoseContext.values)}."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Handle profile picture upload
        if "profile_picture" in request.FILES:
            try:
                picture = serializers.ImageField().run_validation(request.FILES["profile_picture"])
            except (serializers.ValidationError, DjangoValidationError) as exc:
                # DRF's ImageField lets Django's ValidationError through unconverted.
                detail = exc.detail if isinstance(exc, serializers.ValidationError) else exc.messages
                return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)
            # /media/ is login-only, not per-owner: the stored name must not be guessable.
            picture.name = f"{uuid4().hex}{os.path.splitext(picture.name)[1].lower()}"
            if u.profile_picture:
                u.profile_picture.delete(save=False)
            u.profile_picture = picture
            u.save(update_fields=["profile_picture"])

        # User-table fields
        user_updatable = ["first_name", "last_name"]
        user_changes: list[str] = []
        for field in user_updatable:
            if field not in data:
                continue
            val = data[field]
            if val == "" or val is None:
                continue
            setattr(u, field, val)
            user_changes.append(field)
        if user_changes:
            try:
                u.save(update_fields=user_changes)
            except (DjangoValidationError, IntegrityError, ValueError, TypeError) as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        # Patient profile fields
        if getattr(u, "role", None) == "patient":
            profile_updatable = [
                "date_of_birth", "gender", "height_cm", "weight_kg",
                "hypertension", "heart_disease", "smoking_status",
                "hba1c_level", "blood_glucose_level", "diabetes_type", "allergies",
                "blood_glucose_context", "diabetes_diagnosed",
            ]
            profile_nullable = {
                "date_of_birth", "gender", "height_cm", "weight_kg",
                "hypertension", "heart_disease", "smoking_status",
                "hba1c_level", "blood_glucose_level",
            }
            profile, _ = PatientProfile.objects.get_or_create(user=u)
            glycemic_values = ("hba1c_level", "blood_glucose_level", "blood_glucose_context")
            before = {f: getattr(profile, f) for f in (*glycemic_values, "diabetes_diagnosed")}
            profile_changes: list[str] = []
            for field in profile_updatable:
                if field not in data:
                    continue
                val = data[field]
                if field in profile_nullable:
                    setattr(profile, field, None if (val == "" or val is None) else val)
                else:
                    if val == "" or val is None:
                        continue
                    setattr(profile, field, val)
                profile_changes.append(field)
            try:
                # the profile page resends the whole form ("6.10" for 6.1): compare as model values, so a resave
                # neither re-dates the values nor refreshes the status
                changed = {
                    f for f, old in before.items() if PatientProfile._meta.get_field(f).to_python(getattr(profile, f)) != old
                }
            except DjangoValidationError as exc:
                return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
            # The one exception to "stamp only on change": a legacy profile (values but no date) re-saved with the
            # same values gets dated, otherwise its "save them again" prompt could never clear.
            dates_legacy = (
                profile.glycemic_values_updated_at is None
                and any(f in data for f in glycemic_values)
                and (profile.hba1c_level is not None or profile.blood_glucose_level is not None)
            )
            if changed & set(glycemic_values) or dates_legacy:
                profile.glycemic_values_updated_at = timezone.now()
                profile_changes.append("glycemic_values_updated_at")
            if profile_changes:
                try:
                    profile.save(update_fields=profile_changes)
                except (DjangoValidationError, IntegrityError, ValueError, TypeError) as exc:
                    return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
                if changed or dates_legacy:
                    try:  # the profile is already saved: a status error must not turn the request into a 500
                        refresh_glycemic_status(int(u.pk))
                    except Exception:
                        logger.exception("glycemic status refresh failed for patient %s", u.pk)

        return self.get(request)


class DocumentListCreateView(APIView):
    permission_classes = [IsAuthenticated, HasAIConsent]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        operation_id="documents_list",
        parameters=[OpenApiParameter("patient_id", str, required=True)],
        responses=DocumentListResponseSerializer,
    )
    def get(self, request):
        raw_patient_id = request.query_params.get("patient_id")
        if not raw_patient_id:
            return Response({"detail": "patient_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        patient_id = parse_patient_pk(raw_patient_id)
        if patient_id is None:
            return Response({"detail": "patient_id must be a positive integer"}, status=status.HTTP_400_BAD_REQUEST)
        if not patient_exists(patient_id):
            return Response({"detail": "Patient not found"}, status=status.HTTP_404_NOT_FOUND)
        if not can_access_patient_documents(request.user, patient_id):
            return Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        docs = MedicalDocument.objects.filter(patient_id=patient_id).order_by("-created_at")
        serializer = MedicalDocumentListSerializer(docs, many=True)
        return Response({"items": serializer.data, "total": docs.count()})

    @extend_schema(
        request={"multipart/form-data": DocumentUploadSerializer},
        responses={202: MedicalDocumentSerializer},
    )
    def post(self, request):
        raw_patient_id = request.data.get("patient_id")
        file = request.FILES.get("file")

        if not raw_patient_id or not file:
            return Response(
                {"detail": "patient_id and file are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        patient_id = parse_patient_pk(raw_patient_id)
        if patient_id is None:
            return Response({"detail": "patient_id must be a positive integer"}, status=status.HTTP_400_BAD_REQUEST)
        if not patient_exists(patient_id):
            return Response({"detail": "Patient not found"}, status=status.HTTP_404_NOT_FOUND)
        if not can_access_patient_documents(request.user, patient_id):
            return Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)
        if not consent_policy.has(patient_id, "ai_processing"):  # a doctor uploading for an unconsented patient
            return Response(
                {"detail": "consent_required", "missing": ["ai_processing"]}, status=status.HTTP_403_FORBIDDEN
            )

        doc = None
        try:
            mime_type = file.content_type
            original_filename = file.name
            file_bytes = file.read()
            
            # Prepare storage path
            from .services.pipeline import safe_filename
            s_name = safe_filename(original_filename)
            # Use a unique object key to avoid storage collisions on same filename.
            storage_path = f"patient_{patient_id}/{uuid4().hex}_{s_name}"

            # Create the record in PENDING state
            doc = MedicalDocument.objects.create(
                patient_id=patient_id,
                uploaded_by=request.user,
                original_filename=original_filename,
                mime_type=mime_type,
                storage_path=storage_path,
                processing_status=MedicalDocument.ProcessingStatus.PENDING,
            )

            # Validate and store now; extraction runs in the worker.
            store_upload(doc, file_bytes, mime_type)
            enqueue_after_commit(process_upload, str(doc.pk))

            serializer = MedicalDocumentSerializer(doc, context={"request": request})
            return Response(serializer.data, status=status.HTTP_202_ACCEPTED)
        except FileExistsError as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        except UploadRejected as e:
            # Bad type or size; the message is ours and safe to show.
            if doc is not None:
                doc.delete()
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Document upload failed")
            return Response({"detail": "Upload failed."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class DocumentDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=MedicalDocumentSerializer)
    def get(self, request, pk):
        doc = get_object_or_404(MedicalDocument, pk=pk)
        if not can_access_patient_documents(request.user, doc.patient_id):
            return Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)
             
        serializer = MedicalDocumentSerializer(doc, context={"request": request})
        return Response(serializer.data)


class DocumentDownloadView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        doc = get_object_or_404(MedicalDocument, pk=pk)
        if not can_access_patient_documents(request.user, doc.patient_id):
            return Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        try:
            payload = create_download_payload(doc)
            return FileResponse(
                payload["content"],
                as_attachment=True,
                filename=payload["filename"],
            )
        except FileNotFoundError:
            return Response({"detail": "File not found."}, status=status.HTTP_404_NOT_FOUND)
        except Exception:
            logger.exception("Document read failed")
            return Response({"detail": "Could not read the document."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class DocumentPreviewView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        doc = get_object_or_404(MedicalDocument, pk=pk)
        if not can_access_patient_documents(request.user, doc.patient_id):
            return Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)

        try:
            payload = create_download_payload(doc)
            return FileResponse(
                payload["content"],
                as_attachment=False,
                filename=payload["filename"],
                content_type=doc.mime_type,
            )
        except FileNotFoundError:
            return Response({"detail": "File not found."}, status=status.HTTP_404_NOT_FOUND)
        except Exception:
            logger.exception("Document read failed")
            return Response({"detail": "Could not read the document."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
