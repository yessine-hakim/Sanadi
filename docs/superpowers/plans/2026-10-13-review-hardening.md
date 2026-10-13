# Review Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the security holes and reliability bugs found in the 2026-10-13 whole-repo review, move local development and tests from hosted Supabase to a Docker Postgres, and rename every remaining mention of the old project name "Glunova" to "Sanadi".

**Architecture:** No new services. Postgres runs as a Compose service; medical documents move to a private directory that no URL serves; `/media/` is served by an authenticated Django view; access checks are centralised in `documents/access.py` and `users/doctor_scope.py`; doctors gain an admin-set `is_verified` flag that every doctor access path checks.

**Tech Stack:** Django 6 + DRF + simplejwt, FastAPI, psycopg pool, PostgreSQL 16 (Docker), pytest, GitHub Actions.

**Spec:** There is no separate spec. The source is the review findings, restated in "Findings covered" below. The roadmap spec `docs/superpowers/specs/2026-10-12-sanadi-saas-roadmap-design.md` section 1.6 sets the safety rules this plan must not weaken.

## Findings covered

| # | Finding | Task |
|---|---|---|
| S1 | Kids endpoints take `patient_id` with no link check | 2 |
| S2 | `SameSite=None` auth cookies, no CSRF check; tokens also returned in the body | 3 |
| S3 | Doctors are self-declared; any doctor can re-index the KB or ack any crisis event | 5 |
| S4 | `/media/` is public; kids uploads and profile pictures trust client type and extension | 1, 6 |
| S5 | Dev and tests point at hosted Supabase | 1 |
| R1 | One gunicorn worker; a document upload blocks the API | 8 |
| R2 | Signup is not atomic and does not validate profile fields | 4 |
| R3 | Signup risk refresh ignores `AI_SERVICE_URL` | 4 |
| R4 | Bad integer query values return 500 | 7 |
| R5 | Raw exception text returned in 500 responses | 7 |
| R6 | `/extraction/extract` has no size limit | 7 |
| R7 | No login rate limit, no password-strength validation | 4 |
| R8 | Gateway retry has no pause | 7 |
| M1 | `_resolve_patient_scope` copied in three files | 7 |
| M2 | `print()` in nutrition service code | 7 |
| M3 | No CI; KB test fails on a clean clone | 9 |
| M4 | Tracked files that should not be (prescription image, eval reports, telemetry) | 9 |
| M5 | Docker images pull `uv:latest` | 8 |
| N1 | The old project name "Glunova" appears in 56 tracked files (code, file names, config, docs) | 10 |

## Not in this plan (and why)

- **Email verification and password reset** — need an email provider, which arrives with reminders in roadmap weeks 2–4.
- **Kids module's direct Groq calls** — the roadmap hides the kids module at launch and leaves it as is.
- **The 91 broad `except Exception:` blocks** — each needs a case-by-case decision; fix them when the surrounding module is next changed.
- **`print()` in the fusion predictor (`monitoring/fusion_v11/`)** — vendored model package; Task 10 renames it but does not otherwise change it.
- **Non-root Docker user** — changes volume ownership in the deployed stack; belongs to the production pass the owner deferred.
- **Migrating existing Supabase data** — the owner asked to stop using Supabase; local Postgres starts empty.
- **Frontend "pending verification" banner for doctors** — the API exposes `is_verified`; the UI is a later change.

## Global Constraints

- Start from a clean working tree. The uncommitted voice-screening removal is the owner's work: ask the owner to commit it before Task 1. Do not commit or stash it yourself.
- Work on a new branch: `git checkout -b fix/review-hardening`.
- Commit messages: no `Co-Authored-By` trailer and no tool attribution of any kind.
- All commands run from the repository root in Git Bash unless a step says otherwise.
- Python is `.venv/Scripts/python.exe` (Windows venv at the repo root).
- Django tests: `(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test <label>)`.
- FastAPI tests: `(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest <path> -q)`.
- Never run Django tests while `DATABASE_URL` points at a remote host. Task 1 fixes this first.
- New Django test modules are named `test_*.py` and sit in the app directory (or its existing `tests/` package where one exists).
- Do not add dependencies. Everything here uses packages already installed.
- Do not edit `backend/.env` beyond the lines a step names; it holds the owner's secrets.
- The project is called Sanadi. Anything this plan creates (database, containers, CI values) uses `sanadi`. Tasks 1–9 still refer to existing identifiers by their current names (for example `GlunovaTokenObtainPairView`); Task 10 renames them all at the end, so do not rename anything early.

## Review Focus

1. A caregiver whose invitation is still **pending** calls a kids endpoint with the child's id — expected: 403, same as no link. (Test in Task 2.)
2. A doctor is verified, linked, then **un-verified** by an admin — expected: access to that patient's data stops immediately, in Django and in FastAPI. (Tests in Task 5.)
3. Signup as a doctor with `"is_verified": true` in the request body — expected: account is created unverified. (Test in Task 5.)
4. `GET /media/../manage.py` or any path that climbs out of the media directory — expected: 400 or 404, never the file. (Test in Task 6.)
5. An upload of exactly the size limit to `/extraction/extract` — expected: accepted; one byte more: 413. (Tests in Task 7.)

---

### Task 1: Docker Postgres for dev and tests; documents out of the public media folder; Supabase removed

**Files:**
- Modify: `docker-compose.yml`
- Modify: `Makefile`
- Modify: `scripts/start_backends_local.bat`
- Modify: `backend/.env.example`
- Modify: `backend/.env` (one line, local only, not committed)
- Modify: `backend/django_app/core/settings.py`
- Modify: `backend/django_app/documents/services/storage.py`
- Modify: `backend/django_app/documents/views.py`
- Modify: `backend/django_app/requirements.txt`
- Modify: `.gitignore`
- Modify: `backend/README.md`, `backend/ARCHITECTURE.md`
- Test: `backend/django_app/documents/tests/test_storage.py`

**Interfaces:**
- Produces: `settings.DOCUMENTS_ROOT` (a `Path`); `upload_medical_file(storage_path: str, data: bytes, content_type: str) -> None`; `create_download_payload(document_or_path) -> {"type": "file", "content": <open file>, "filename": str}`. The `"url"` payload type no longer exists.
- Produces: a Postgres at `postgresql://sanadi:sanadi@localhost:5432/sanadi` once `docker compose up -d --wait db` has run.

- [ ] **Step 1: Write the failing test**

Create `backend/django_app/documents/tests/test_storage.py`:

```python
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
```

- [ ] **Step 2: Start local Postgres and point the local env at it**

Replace `docker-compose.yml` with:

```yaml
services:
  db:
    image: postgres:16-alpine
    container_name: sanadi-db
    restart: unless-stopped
    environment:
      POSTGRES_USER: sanadi
      POSTGRES_PASSWORD: sanadi
      POSTGRES_DB: sanadi
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U sanadi"]
      interval: 5s
      timeout: 3s
      retries: 10

  django_app:
    build:
      context: ./backend/django_app
    container_name: sanadi-django
    restart: unless-stopped
    env_file:
      - ./backend/.env
    environment:
      # Inside Compose the services reach each other by name, not localhost.
      AI_SERVICE_URL: http://fastapi_ai:8001
      DATABASE_URL: postgresql://sanadi:sanadi@db:5432/sanadi
    depends_on:
      db:
        condition: service_healthy
    ports:
      - "8000:8000"

  fastapi_ai:
    build:
      context: ./backend/fastapi_ai
    container_name: sanadi-fastapi
    restart: unless-stopped
    env_file:
      - ./backend/.env
    environment:
      DATABASE_URL: postgresql://sanadi:sanadi@db:5432/sanadi
    depends_on:
      db:
        condition: service_healthy
    ports:
      - "8001:8001"

volumes:
  pgdata:
```

The new database uses the name, user and password `sanadi`. An older throwaway container named `sanadi-pg` may hold port 5432. Remove it (its data was a scratch database), then start the new one:

```bash
docker rm -f sanadi-pg 2>/dev/null; docker compose up -d --wait db
```

Expected: `Container sanadi-db  Healthy`.

In `backend/.env` change only the `DATABASE_URL` line to:

```
DATABASE_URL=postgresql://sanadi:sanadi@localhost:5432/sanadi
```

Then:

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py migrate)
```

Expected: every migration prints `OK`.

- [ ] **Step 3: Run the test to verify it fails**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.tests.test_storage)
```

Expected: `test_round_trip_lands_outside_media_root` FAILS (the file is written under `MEDIA_ROOT`).

- [ ] **Step 4: Replace the storage module**

Replace the whole of `backend/django_app/documents/services/storage.py` with:

```python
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


def create_download_payload(document_or_path) -> dict[str, object]:
    storage_path = getattr(document_or_path, "storage_path", document_or_path)
    original_filename = getattr(document_or_path, "original_filename", basename(storage_path))
    storage = _storage()
    if not storage.exists(storage_path):
        raise FileNotFoundError(storage_path)
    return {"type": "file", "content": storage.open(storage_path, "rb"), "filename": original_filename}
```

In `backend/django_app/core/settings.py` replace the three `SUPABASE_*` lines with:

```python
# Medical documents: outside MEDIA_ROOT so no URL serves them.
DOCUMENTS_ROOT = BASE_DIR / "private_media"
```

In `backend/django_app/documents/views.py`:
- change `from django.http import FileResponse, HttpResponseRedirect` to `from django.http import FileResponse`
- in `DocumentDownloadView.get` replace the `if payload["type"] == "url": ... else: return FileResponse(...)` block with the `FileResponse(...)` call alone
- in `DocumentPreviewView.get` delete the two lines `if payload["type"] == "url":` / `return HttpResponseRedirect(payload["url"])`

Delete the line `supabase>=2.6.0` from `backend/django_app/requirements.txt`.

Append to `.gitignore`:

```
backend/django_app/private_media/
```

- [ ] **Step 5: Run the tests to verify they pass**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents)
```

Expected: all `documents` tests PASS, with the test database created on `localhost`.

Confirm nothing references Supabase any more:

```bash
grep -rni "supabase" backend/django_app --include=*.py --include=*.txt
```

Expected: no output.

- [ ] **Step 6: Wire the database into the local workflow and docs**

Append to `Makefile` (tabs, not spaces, before each command):

```make
db-up:
	docker compose up -d --wait db

test:
	cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test
	cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q
```

and add `db-up test` to the `.PHONY` line.

In `scripts/start_backends_local.bat`, directly above the line `echo [2/3] Running Django migrations...`, add:

```bat
docker compose up -d --wait db
if errorlevel 1 goto :fail
```

In `backend/.env.example`:
- set `DATABASE_URL=postgresql://sanadi:sanadi@localhost:5432/sanadi`
- above it add the comment `# Local Postgres from docker-compose.yml: run "make db-up" (or "docker compose up -d --wait db") first.`
- delete the three commented `SUPABASE_*` lines and their heading comment

In `backend/README.md` step 1, replace `(e.g. Supabase)` with `(the default points at the Compose `db` service; run `docker compose up -d --wait db`)`.

In `backend/ARCHITECTURE.md` line 29, replace `(Supabase in deployed environments)` with `(the `db` service in `docker-compose.yml` for local development)`.

- [ ] **Step 7: Commit**

```bash
git add docker-compose.yml Makefile scripts/start_backends_local.bat backend/.env.example .gitignore backend/README.md backend/ARCHITECTURE.md backend/django_app/core/settings.py backend/django_app/documents backend/django_app/requirements.txt
git commit -m "feat: local Docker Postgres; private document storage; remove Supabase"
```

---

### Task 2: Kids endpoints check the patient link

**Files:**
- Modify: `backend/django_app/kids/views.py:110-116`
- Test: `backend/django_app/kids/test_access.py`

**Interfaces:**
- Consumes: `documents.access.can_access_patient_documents(actor, patient_pk: int) -> bool`, `documents.access.parse_patient_pk(raw) -> int | None`.
- Produces: `_resolve_patient_id(request) -> int` now raises DRF `ValidationError` (400) when a non-patient sends no valid id and `PermissionDenied` (403) when the caller has no link.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/kids/test_access.py`:

```python
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from kids.models import KidsProfile
from kids.views import KidsProfileView
from users.models import PatientCaregiverLink

User = get_user_model()


class KidsAccessTests(TestCase):
    def setUp(self) -> None:
        self.child = User.objects.create_user(username="child", password="x", role="patient")
        self.other_child = User.objects.create_user(username="other", password="x", role="patient")
        self.caregiver = User.objects.create_user(username="parent", password="x", role="caregiver")
        self.doctor = User.objects.create_user(username="doc", password="x", role="doctor")
        self.factory = APIRequestFactory()

    def _get(self, user, query: str = ""):
        request = self.factory.get(f"/kids/profile{query}")
        force_authenticate(request, user=user)
        return KidsProfileView.as_view()(request)

    def test_unlinked_doctor_is_denied(self) -> None:
        self.assertEqual(self._get(self.doctor, f"?patient_id={self.child.pk}").status_code, 403)
        self.assertFalse(KidsProfile.objects.filter(patient=self.child).exists())

    def test_unlinked_caregiver_is_denied(self) -> None:
        self.assertEqual(self._get(self.caregiver, f"?patient_id={self.child.pk}").status_code, 403)

    def test_caregiver_with_pending_invitation_is_denied(self) -> None:
        PatientCaregiverLink.objects.create(patient=self.child, caregiver=self.caregiver, status="pending")
        self.assertEqual(self._get(self.caregiver, f"?patient_id={self.child.pk}").status_code, 403)

    def test_caregiver_with_accepted_link_is_allowed(self) -> None:
        PatientCaregiverLink.objects.create(patient=self.child, caregiver=self.caregiver, status="accepted")
        self.assertEqual(self._get(self.caregiver, f"?patient_id={self.child.pk}").status_code, 200)

    def test_non_patient_without_patient_id_gets_400(self) -> None:
        self.assertEqual(self._get(self.caregiver).status_code, 400)

    def test_non_numeric_patient_id_gets_400(self) -> None:
        self.assertEqual(self._get(self.caregiver, "?patient_id=abc").status_code, 400)

    def test_patient_always_acts_on_self(self) -> None:
        self.assertEqual(self._get(self.child, f"?patient_id={self.other_child.pk}").status_code, 200)
        self.assertTrue(KidsProfile.objects.filter(patient=self.child).exists())
        self.assertFalse(KidsProfile.objects.filter(patient=self.other_child).exists())
```

- [ ] **Step 2: Run to verify they fail**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test kids.test_access)
```

Expected: the three `..._is_denied` tests FAIL with 200, and the two `..._gets_400` tests ERROR with `ValueError`.

- [ ] **Step 3: Fix the helper**

In `backend/django_app/kids/views.py` add to the imports:

```python
from rest_framework.exceptions import PermissionDenied, ValidationError

from documents.access import can_access_patient_documents, parse_patient_pk
```

and replace `_resolve_patient_id` with:

```python
def _resolve_patient_id(request) -> int:
    if getattr(request.user, "role", None) == "patient":
        return int(request.user.id)
    patient_id = parse_patient_pk(request.query_params.get("patient_id") or request.data.get("patient_id"))
    if patient_id is None:
        raise ValidationError({"detail": "patient_id is required for non-patient users"})
    if not can_access_patient_documents(request.user, patient_id):
        raise PermissionDenied("Permission denied")
    return patient_id
```

- [ ] **Step 4: Run to verify they pass**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test kids.test_access)
```

Expected: 7 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/django_app/kids/views.py backend/django_app/kids/test_access.py
git commit -m "fix: kids endpoints require a patient link for doctors and caregivers"
```

---

### Task 3: Auth cookies are SameSite=Lax and tokens leave the response body

**Files:**
- Modify: `backend/django_app/core/settings.py` (`SIMPLE_JWT`)
- Modify: `backend/django_app/core/auth_views.py` (`GlunovaTokenObtainPairView.post`, `GlunovaTokenRefreshView.post`)
- Test: `backend/django_app/core/test_auth_cookies.py`

**Interfaces:**
- Produces: `POST /api/auth/token/` and `POST /api/auth/token/refresh/` set `access_token` / `refresh_token` cookies with `SameSite=Lax` and return a body with no `access` or `refresh` key. The frontend already ignores the body (`frontend/lib/auth.ts`).

Why Lax is enough: browsers do not attach Lax cookies to cross-site POST, PUT, PATCH or DELETE requests, which is the attack. The frontend calls the API through same-origin Next.js rewrites, so it is unaffected. A frontend configured with `NEXT_PUBLIC_DJANGO_API_URL` on a different site would stop being logged in; that setup is not supported.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/core/test_auth_cookies.py`:

```python
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

User = get_user_model()
_PASSWORD = "correct-horse-battery-9"


class AuthCookieTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        User.objects.create_user(username="pat", password=_PASSWORD, role="patient")

    def _login(self):
        return self.client.post(
            "/api/auth/token/", {"username": "pat", "password": _PASSWORD}, content_type="application/json"
        )

    def test_login_sets_lax_httponly_cookies(self) -> None:
        response = self._login()
        self.assertEqual(response.status_code, 200)
        for name in ("access_token", "refresh_token"):
            self.assertEqual(response.cookies[name]["samesite"], "Lax")
            self.assertTrue(response.cookies[name]["httponly"])

    def test_login_body_carries_no_tokens(self) -> None:
        body = self._login().json()
        self.assertNotIn("access", body)
        self.assertNotIn("refresh", body)

    def test_refresh_from_cookie_rotates_and_hides_tokens(self) -> None:
        self._login()
        response = self.client.post("/api/auth/token/refresh/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies["access_token"]["samesite"], "Lax")
        self.assertNotIn("access", response.json())
        self.assertNotIn("refresh", response.json())

    def test_session_works_from_cookie_alone(self) -> None:
        self._login()
        self.assertEqual(self.client.get("/api/v1/users/me").status_code, 200)
```

- [ ] **Step 2: Run to verify they fail**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test core.test_auth_cookies)
```

Expected: the samesite assertions FAIL with `'None' != 'Lax'`; the body assertions FAIL.

- [ ] **Step 3: Implement**

In `backend/django_app/core/settings.py`, inside `SIMPLE_JWT`, change both values:

```python
    "AUTH_COOKIE_SAMESITE": "Lax",
```

```python
    "REFRESH_COOKIE_SAMESITE": "Lax",
```

In `backend/django_app/core/auth_views.py`:

In `GlunovaTokenObtainPairView.post`, replace

```python
            access_token = response.data.get("access")
            refresh_token = response.data.get("refresh")
```

with

```python
            # Tokens travel only in httpOnly cookies; a body copy would hand them to any script on the page.
            access_token = response.data.pop("access", None)
            refresh_token = response.data.pop("refresh", None)
```

and delete the three trailing comment lines beginning `# Remove tokens from response body`.

In `GlunovaTokenRefreshView.post`, replace

```python
            response = Response(serializer.validated_data, status=status.HTTP_200_OK)
```

with

```python
            response = Response(dict(serializer.validated_data), status=status.HTTP_200_OK)
```

and replace

```python
            access_token = response.data.get("access")
```

with

```python
            access_token = response.data.pop("access", None)
```

and replace

```python
            new_refresh = response.data.get("refresh")
```

with

```python
            new_refresh = response.data.pop("refresh", None)
```

- [ ] **Step 4: Run to verify they pass**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test core.test_auth_cookies)
```

Expected: 4 tests PASS.

- [ ] **Step 5: Check the real login flow in the browser**

Start the stack (`scripts/start_backends_local.bat`, then `cd frontend && pnpm dev`). Sign up, log out, log in at `http://localhost:3000/en/login`. Expected: the dashboard loads and stays loaded after a page refresh.

- [ ] **Step 6: Commit**

```bash
git add backend/django_app/core/settings.py backend/django_app/core/auth_views.py backend/django_app/core/test_auth_cookies.py
git commit -m "fix: SameSite=Lax auth cookies; tokens no longer returned in the body"
```

---

### Task 4: Signup is validated, atomic and rate-limited

**Files:**
- Modify: `backend/django_app/core/settings.py`
- Modify: `backend/django_app/core/auth_views.py`
- Test: `backend/django_app/core/test_register.py`

**Interfaces:**
- Produces: module-level `_PROFILE_SERIALIZERS: dict[str, type[serializers.ModelSerializer]]` in `core/auth_views.py`, keyed `"patient" | "doctor" | "caregiver"`. Task 5 relies on the doctor serializer's field list being exactly `_DOCTOR_PROFILE_FIELDS`.
- Produces: throttle scope `"auth"` at `10/min`, applied to register and login.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/core/test_register.py`:

```python
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from users.models import PatientProfile

User = get_user_model()
_PASSWORD = "correct-horse-battery-9"


class RegisterTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def _register(self, **overrides):
        payload = {"username": "newpat", "email": "p@example.com", "password": _PASSWORD, "role": "patient"}
        payload.update(overrides)
        with patch("core.auth_views.httpx.post") as post:
            response = self.client.post("/api/auth/register/", payload, content_type="application/json")
        return response, post

    def test_valid_patient_creates_user_and_profile(self) -> None:
        response, _ = self._register(hba1c_level="6.5", blood_glucose_level=110)
        self.assertEqual(response.status_code, 201)
        profile = PatientProfile.objects.get(user__username="newpat")
        self.assertEqual(float(profile.hba1c_level), 6.5)

    def test_bad_profile_value_is_400_and_creates_nothing(self) -> None:
        response, _ = self._register(hba1c_level="not-a-number")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="newpat").exists())

    def test_empty_optional_fields_are_ignored(self) -> None:
        response, _ = self._register(hba1c_level="", date_of_birth="", diabetes_type="")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(PatientProfile.objects.get(user__username="newpat").diabetes_type, "Type 2")

    def test_common_password_is_rejected(self) -> None:
        response, _ = self._register(password="12345678")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="newpat").exists())

    def test_risk_refresh_uses_ai_service_url(self) -> None:
        _, post = self._register()
        self.assertTrue(post.call_args.args[0].startswith(f"{settings.AI_SERVICE_URL}/monitoring/internal/refresh-tier/"))

    def test_login_is_rate_limited(self) -> None:
        codes = [
            self.client.post(
                "/api/auth/token/", {"username": "nobody", "password": "wrong"}, content_type="application/json"
            ).status_code
            for _ in range(11)
        ]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)
```

- [ ] **Step 2: Run to verify they fail**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test core.test_register)
```

Expected: `test_bad_profile_value...` ERRORS (500), `test_empty_optional_fields...` ERRORS, `test_common_password...` FAILS with 201, `test_risk_refresh...` FAILS, `test_login_is_rate_limited` FAILS with 401.

- [ ] **Step 3: Add settings**

In `backend/django_app/core/settings.py`, after `AUTH_USER_MODEL`, add:

```python
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
```

and add one entry to `REST_FRAMEWORK`:

```python
    # Applied only where a view sets throttle_scope = "auth" (login, register).
    "DEFAULT_THROTTLE_RATES": {"auth": "10/min"},
```

- [ ] **Step 4: Rewrite registration**

In `backend/django_app/core/auth_views.py`:

Replace `import os` with nothing if no other use remains (it does not after this step), and add to the imports:

```python
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework.throttling import ScopedRateThrottle
```

In `_trigger_fusion_refresh`, replace

```python
    base = os.environ.get("FASTAPI_INTERNAL_URL", "http://127.0.0.1:8001")
    url = f"{base.rstrip('/')}/monitoring/internal/refresh-tier/{patient_id}"
```

with

```python
    url = f"{settings.AI_SERVICE_URL}/monitoring/internal/refresh-tier/{patient_id}"
```

Replace `RegisterSerializer` and `RegisterView` with:

```python
class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ("username", "email", "password", "first_name", "last_name", "role")

    def validate_password(self, value):
        validate_password(value)
        return value

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class _PatientProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientProfile
        fields = _PATIENT_PROFILE_FIELDS


class _DoctorProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = DoctorProfile
        fields = _DOCTOR_PROFILE_FIELDS


class _CaregiverProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = CaregiverProfile
        fields = _CAREGIVER_PROFILE_FIELDS


_PROFILE_SERIALIZERS = {
    "patient": _PatientProfileSerializer,
    "doctor": _DoctorProfileSerializer,
    "caregiver": _CaregiverProfileSerializer,
}


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        role = serializer.validated_data.get("role", "patient")

        profile_cls = _PROFILE_SERIALIZERS[role]
        # Optional signup fields: omit empties so model defaults apply (e.g. diabetes_type -> Type 2).
        profile_data = {
            k: request.data[k] for k in profile_cls.Meta.fields if request.data.get(k) not in (None, "")
        }
        profile = profile_cls(data=profile_data)
        profile.is_valid(raise_exception=True)

        with transaction.atomic():
            user = serializer.save()
            profile.save(user=user)

        if role == "patient":
            _trigger_fusion_refresh(int(user.id))

        return Response(
            {"id": user.id, "username": user.username, "email": user.email, "role": user.role},
            status=status.HTTP_201_CREATED,
        )
```

In `GlunovaTokenObtainPairView`, below `serializer_class = ...`, add:

```python
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"
```

- [ ] **Step 5: Run to verify they pass**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test core)
```

Expected: all `core` tests PASS (Task 3's and these).

- [ ] **Step 6: Commit**

```bash
git add backend/django_app/core
git commit -m "fix: signup validates profile fields atomically; password rules and auth rate limit"
```

---

### Task 5: Doctors must be verified; KB re-index and crisis acknowledgement are scoped

**Files:**
- Modify: `backend/django_app/users/models.py` (`DoctorProfile`)
- Create: `backend/django_app/users/migrations/0007_doctorprofile_is_verified.py` (generated)
- Create: `backend/django_app/users/admin.py`
- Modify: `backend/django_app/users/doctor_scope.py`
- Modify: `backend/django_app/documents/access.py`
- Modify: `backend/django_app/documents/views.py` (`MeView.get`)
- Modify: `backend/django_app/carecircle/views.py` (`_resolve_patient_scope`, `AvailableDoctorsView`, `MyDoctorView.post`)
- Modify: `backend/fastapi_ai/core/patient_access.py` (`_doctor_linked_to_patient`)
- Modify: `backend/fastapi_ai/psychology/schemas.py` (`CrisisAckRequest`)
- Modify: `backend/fastapi_ai/psychology/router.py` (`knowledge_reindex`, `crisis_acknowledge`)
- Test: `backend/django_app/users/test_doctor_verification.py`
- Test: `backend/fastapi_ai/tests/test_doctor_scope.py`

**Interfaces:**
- Consumes: `_PROFILE_SERIALIZERS` and `_DOCTOR_PROFILE_FIELDS` from Task 4.
- Produces: `DoctorProfile.is_verified: bool` (default `False`); `users.doctor_scope.is_verified_doctor(user) -> bool`; `patient_ids_for_doctor(doctor) -> list[int]` returns `[]` for an unverified doctor.
- Produces: `GET /api/v1/users/me` includes `"is_verified": bool` for doctors.
- Produces: `POST /psychology/knowledge/reindex` requires the `X-Internal-Key` header; `POST /psychology/crisis/ack` requires `patient_id`.

How a doctor gets verified: an admin opens `/admin/users/doctorprofile/`, ticks `is_verified`, saves. Create the admin once with `manage.py createsuperuser`.

- [ ] **Step 1: Write the failing Django tests**

Create `backend/django_app/users/test_doctor_verification.py`:

```python
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from carecircle.views import AvailableDoctorsView, MyDoctorView
from documents.access import can_access_patient_documents
from users.doctor_scope import patient_ids_for_doctor
from users.models import DoctorProfile, PatientDoctorLink

User = get_user_model()


class DoctorVerificationTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.patient = User.objects.create_user(username="pat", password="x", role="patient")
        self.doctor = User.objects.create_user(username="doc", password="x", role="doctor")
        self.profile = DoctorProfile.objects.create(user=self.doctor)
        self.factory = APIRequestFactory()

    def _verify(self, value: bool = True) -> None:
        self.profile.is_verified = value
        self.profile.save(update_fields=["is_verified"])

    def test_new_doctor_is_unverified(self) -> None:
        self.assertFalse(self.profile.is_verified)

    def test_unverified_doctor_has_no_access_even_with_a_link(self) -> None:
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.assertFalse(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertEqual(patient_ids_for_doctor(self.doctor), [])

    def test_verified_linked_doctor_has_access(self) -> None:
        self._verify()
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.assertTrue(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertEqual(patient_ids_for_doctor(self.doctor), [self.patient.pk])

    def test_revoking_verification_removes_access_immediately(self) -> None:
        self._verify()
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self._verify(False)
        self.assertFalse(can_access_patient_documents(self.doctor, self.patient.pk))
        self.assertEqual(patient_ids_for_doctor(self.doctor), [])

    def test_doctor_with_no_profile_row_has_no_access(self) -> None:
        bare = User.objects.create_user(username="bare", password="x", role="doctor")
        PatientDoctorLink.objects.create(patient=self.patient, doctor=bare)
        self.assertFalse(can_access_patient_documents(bare, self.patient.pk))

    def test_available_doctors_lists_only_verified(self) -> None:
        request = self.factory.get("/care-circle/available-doctors")
        force_authenticate(request, user=self.patient)
        self.assertEqual(AvailableDoctorsView.as_view()(request).data["total"], 0)
        self._verify()
        request = self.factory.get("/care-circle/available-doctors")
        force_authenticate(request, user=self.patient)
        self.assertEqual(AvailableDoctorsView.as_view()(request).data["total"], 1)

    def test_patient_cannot_link_unverified_doctor(self) -> None:
        request = self.factory.post("/care-circle/my-doctor", {"doctor_id": self.doctor.pk}, format="json")
        force_authenticate(request, user=self.patient)
        self.assertEqual(MyDoctorView.as_view()(request).status_code, 404)
        self.assertFalse(PatientDoctorLink.objects.exists())

    def test_signup_cannot_self_verify(self) -> None:
        payload = {
            "username": "sneaky", "email": "s@example.com", "password": "correct-horse-battery-9",
            "role": "doctor", "license_number": "X1", "is_verified": True,
        }
        with patch("core.auth_views.httpx.post"):
            response = self.client.post("/api/auth/register/", payload, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertFalse(DoctorProfile.objects.get(user__username="sneaky").is_verified)
```

- [ ] **Step 2: Run to verify they fail**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test users.test_doctor_verification)
```

Expected: ERROR — `DoctorProfile` has no field `is_verified`.

- [ ] **Step 3: Add the field, migration and admin**

In `backend/django_app/users/models.py`, inside `DoctorProfile`, below `hospital_affiliation`, add:

```python
    # Set by an admin after checking the licence; unverified doctors see no patient data.
    is_verified          = models.BooleanField(default=False)
```

Generate the migration:

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py makemigrations users -n doctorprofile_is_verified)
```

Expected: `users/migrations/0007_doctorprofile_is_verified.py` is created with one `AddField`.

Create `backend/django_app/users/admin.py`:

```python
from django.contrib import admin

from .models import DoctorProfile


@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "specialization", "license_number", "hospital_affiliation", "is_verified")
    list_editable = ("is_verified",)
    list_filter = ("is_verified",)
    search_fields = ("user__username", "license_number")
```

- [ ] **Step 4: Check verification on every Django doctor path**

Replace `backend/django_app/users/doctor_scope.py` with:

```python
"""Doctor ↔ patient assignment used for scoped APIs (documents, monitoring, nutrition, etc.)."""


def is_verified_doctor(user) -> bool:
    from users.models import DoctorProfile

    return DoctorProfile.objects.filter(user=user, is_verified=True).exists()


def patient_ids_for_doctor(doctor) -> list[int]:
    """Patients who linked this doctor (Care Circle → Manage My Care Team); none until the doctor is verified."""
    from users.models import PatientDoctorLink

    if not is_verified_doctor(doctor):
        return []
    return list(
        PatientDoctorLink.objects.filter(doctor=doctor).values_list("patient_id", flat=True).distinct()
    )
```

In `backend/django_app/documents/access.py` add the import

```python
from users.doctor_scope import is_verified_doctor
```

and replace the doctor branch of `can_access_patient_documents` with:

```python
    if role == "doctor":
        return (
            is_verified_doctor(actor)
            and PatientDoctorLink.objects.filter(doctor=actor, patient_id=patient_pk).exists()
        )
```

In `backend/django_app/carecircle/views.py`:

Add the import `from users.doctor_scope import patient_ids_for_doctor`.

In `_resolve_patient_scope`, replace

```python
        ids = set(PatientDoctorLink.objects.filter(doctor=user).values_list("patient_id", flat=True))
        return list(ids), None
```

with

```python
        return patient_ids_for_doctor(user), None
```

In `AvailableDoctorsView.get`, replace `User.objects.filter(role=UserRole.DOCTOR)` with:

```python
            User.objects.filter(role=UserRole.DOCTOR, doctor_profile__is_verified=True)
```

In `MyDoctorView.post`, replace `doctor = User.objects.get(pk=doctor_id, role=UserRole.DOCTOR)` with:

```python
            doctor = User.objects.get(pk=doctor_id, role=UserRole.DOCTOR, doctor_profile__is_verified=True)
```

In `backend/django_app/documents/views.py`, in `MeView.get`, directly above `profile_picture_url = None`, add:

```python
        if getattr(u, "role", None) == "doctor":
            doctor_profile = getattr(u, "doctor_profile", None)
            data["is_verified"] = bool(doctor_profile and doctor_profile.is_verified)
```

- [ ] **Step 5: Run the Django tests**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py migrate && ../../.venv/Scripts/python.exe manage.py test users carecircle documents kids core)
```

Expected: all PASS, including the 8 new tests.

- [ ] **Step 6: Write the failing FastAPI tests**

Create `backend/fastapi_ai/tests/test_doctor_scope.py`:

```python
import pytest
from pydantic import ValidationError

from core import patient_access
from core.internal_auth import require_internal_key
from psychology.schemas import CrisisAckRequest


class _Cursor:
    def __init__(self, row):
        self.row, self.sql = row, ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sql = sql

    def fetchone(self):
        return self.row


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self._cursor


class _Pool:
    def __init__(self, cursor):
        self._cursor = cursor

    def connection(self, **_):
        return _Conn(self._cursor)


def test_doctor_link_query_requires_a_verified_profile(monkeypatch):
    cursor = _Cursor(row=None)
    monkeypatch.setattr(patient_access, "get_connection_pool", lambda: _Pool(cursor))
    assert patient_access._doctor_linked_to_patient(7, 3) is False
    sql = " ".join(cursor.sql.split())
    assert "JOIN users_doctorprofile" in sql
    assert "is_verified" in sql


def test_crisis_ack_requires_patient_id():
    with pytest.raises(ValidationError):
        CrisisAckRequest(event_id="evt-1")
    assert CrisisAckRequest(event_id="evt-1", patient_id=3).patient_id == 3


def test_kb_reindex_is_internal_only():
    from psychology.router import router

    route = next(r for r in router.routes if getattr(r, "path", "") == "/psychology/knowledge/reindex")
    assert require_internal_key in [d.call for d in route.dependant.dependencies]
```

Run:

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_doctor_scope.py -q)
```

Expected: 3 FAIL.

- [ ] **Step 7: Implement the FastAPI side**

In `backend/fastapi_ai/core/patient_access.py`, in `_doctor_linked_to_patient`, replace the `cur.execute(...)` call with:

```python
            cur.execute(
                """
                SELECT 1 FROM users_patientdoctorlink l
                JOIN users_doctorprofile d ON d.user_id = l.doctor_id AND d.is_verified
                WHERE l.doctor_id = %s AND l.patient_id = %s
                LIMIT 1
                """,
                (doctor_id, patient_id),
            )
```

In `backend/fastapi_ai/psychology/schemas.py`, change `CrisisAckRequest` to:

```python
class CrisisAckRequest(BaseModel):
    event_id: str
    patient_id: int = Field(gt=0)
```

In `backend/fastapi_ai/psychology/router.py`:

Add the import `from core.internal_auth import require_internal_key`.

Replace `knowledge_reindex` with:

```python
@router.post("/knowledge/reindex", dependencies=[Depends(require_internal_key)])
def knowledge_reindex() -> dict:
    stats = knowledge_base.reindex_sources()
    return {"qdrant_enabled": knowledge_base.enabled, **stats}
```

Replace the body of `crisis_acknowledge` with:

```python
    assert_patient_access(claims, payload.patient_id)
    ok = service.acknowledge_crisis(payload.event_id, payload.patient_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Crisis event not found or already acknowledged")
    return {"ok": True}
```

In `frontend/lib/psychology-api.ts`, change the signature `acknowledgeCrisisEvent(eventId: string, patientId?: number)` to `acknowledgeCrisisEvent(eventId: string, patientId: number)`. Then:

```bash
(cd frontend && pnpm exec tsc --noEmit 2>&1 | grep -i acknowledgeCrisisEvent)
```

Expected: no output. If a caller is reported, pass the patient id it already has in scope.

- [ ] **Step 8: Run both suites**

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_doctor_scope.py -q)
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test)
```

Expected: 3 PASS; full Django suite PASS.

- [ ] **Step 9: Commit**

```bash
git add backend/django_app/users backend/django_app/documents backend/django_app/carecircle backend/fastapi_ai/core/patient_access.py backend/fastapi_ai/psychology/schemas.py backend/fastapi_ai/psychology/router.py backend/fastapi_ai/tests/test_doctor_scope.py frontend/lib/psychology-api.ts
git commit -m "feat: doctors need admin verification before any patient access; scope KB reindex and crisis ack"
```

---

### Task 6: Media needs a login; uploads are checked by content, not by the client's word

**Files:**
- Create: `backend/django_app/core/media_views.py`
- Modify: `backend/django_app/core/urls.py`
- Modify: `backend/django_app/kids/views.py` (`_save_upload`)
- Modify: `backend/django_app/documents/views.py` (`MeView.patch`)
- Modify: `Caddyfile`
- Test: `backend/django_app/core/test_media.py`
- Test: `backend/django_app/kids/test_uploads.py`

**Interfaces:**
- Produces: `core.media_views.ProtectedMediaView` at `media/<path:path>`: 401/403 without a session, 404 for a missing path, 400 or 404 for a path that escapes the folder, file otherwise, always with `X-Content-Type-Options: nosniff`, and `Content-Disposition: attachment` for anything that is not a plain image, audio or video type.
- Produces: `_save_upload(request, upload, folder, allowed_prefixes) -> str` raises `ValueError` for a disallowed extension or an image that does not decode.

Known limit, stated in code: any signed-in user who knows a media URL can fetch it. File names are random UUIDs. Per-owner paths are a later change when the kids module is brought to launch quality.

- [ ] **Step 1: Write the failing tests**

Create `backend/django_app/core/test_media.py`:

```python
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
        (root / "kids").mkdir()
        (root / "kids" / "a.png").write_bytes(b"\x89PNG\r\n")
        (root / "kids" / "page.html").write_text("<script>alert(1)</script>")
        (root / "kids" / "scene.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        (root.parent / "outside.txt").write_text("secret")
        self.addCleanup((root.parent / "outside.txt").unlink)
        self._settings = override_settings(MEDIA_ROOT=root)
        self._settings.enable()
        self.addCleanup(self._settings.disable)
        self.client = APIClient()
        self.user = User.objects.create_user(username="u", password="x", role="patient")

    def _get(self, path: str):
        response = self.client.get(path)
        self.addCleanup(response.close)
        return response

    def test_anonymous_is_refused(self) -> None:
        self.assertIn(self._get("/media/kids/a.png").status_code, (401, 403))

    def test_signed_in_user_gets_the_file(self) -> None:
        self.client.force_authenticate(self.user)
        response = self._get("/media/kids/a.png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Content-Disposition", response)

    def test_html_and_svg_are_forced_to_download(self) -> None:
        self.client.force_authenticate(self.user)
        for name in ("page.html", "scene.svg"):
            self.assertEqual(self._get(f"/media/kids/{name}")["Content-Disposition"], "attachment")

    def test_path_cannot_climb_out_of_media_root(self) -> None:
        self.client.force_authenticate(self.user)
        for path in ("/media/../outside.txt", "/media/kids/../../outside.txt", "/media/%2e%2e/outside.txt"):
            response = self._get(path)
            self.assertIn(response.status_code, (400, 404), path)
            self.assertNotIn(b"secret", b"".join(getattr(response, "streaming_content", [])) or response.content)

    def test_missing_file_is_404(self) -> None:
        self.client.force_authenticate(self.user)
        self.assertEqual(self._get("/media/kids/nope.png").status_code, 404)
```

Create `backend/django_app/kids/test_uploads.py`:

```python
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
```

- [ ] **Step 2: Run to verify they fail**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test core.test_media kids.test_uploads)
```

Expected: `test_anonymous_is_refused` FAILS with 200; the download-header tests FAIL; the three rejection tests and the profile picture test FAIL (201 / 200).

- [ ] **Step 3: Add the protected media view**

Create `backend/django_app/core/media_views.py`:

```python
"""MEDIA_ROOT holds child photos and voice samples, so it is served only to signed-in users."""

import mimetypes

from django.conf import settings
from django.views.static import serve
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

_INLINE_PREFIXES = ("image/", "audio/", "video/")
_SCRIPTABLE = {"image/svg+xml"}


class ProtectedMediaView(APIView):
    # shortcut: any signed-in user with the URL can fetch a file (names are random UUIDs);
    # upgrade to per-owner paths when the kids module is brought to launch quality.
    permission_classes = [IsAuthenticated]

    def get(self, request, path):
        response = serve(request._request, path, document_root=settings.MEDIA_ROOT)
        content_type = mimetypes.guess_type(path)[0] or ""
        response["X-Content-Type-Options"] = "nosniff"
        if content_type in _SCRIPTABLE or not content_type.startswith(_INLINE_PREFIXES):
            # Never let an uploaded file open as a page on our origin.
            response["Content-Disposition"] = "attachment"
        return response
```

In `backend/django_app/core/urls.py`:
- delete the imports `from django.conf import settings` and `from django.conf.urls.static import static`
- add `from core.media_views import ProtectedMediaView`
- add to `urlpatterns`: `path("media/<path:path>", ProtectedMediaView.as_view(), name="media"),`
- delete the trailing comment block and the line `urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)`

In `Caddyfile`, delete the whole block:

```
    handle /media/* {
        root * /
        file_server
    }
```

so `/media/*` falls through to Django.

- [ ] **Step 4: Validate uploads**

In `backend/django_app/kids/views.py`, add `from PIL import Image` to the module-level imports (the file currently imports it only inside functions), then replace `_save_upload` with:

```python
_UPLOAD_EXTENSIONS = {
    "image": {".jpg", ".jpeg", ".png", ".webp", ".gif"},
    "audio": {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".webm"},
    "video": {".mp4", ".webm", ".mov"},
}


def _save_upload(request, upload, folder: str, allowed_prefixes: tuple[str, ...]) -> str:
    content_type = (getattr(upload, "content_type", "") or "").lower()
    if not any(content_type.startswith(prefix) for prefix in allowed_prefixes):
        raise ValueError(f"Unsupported file type: {content_type or 'unknown'}")
    family = content_type.split("/")[0]
    # The stored extension decides how a browser treats the file, so it never comes unchecked from the client.
    extension = os.path.splitext(upload.name or "")[1].lower()
    if extension not in _UPLOAD_EXTENSIONS.get(family, set()):
        raise ValueError(f"Unsupported file extension: {extension or 'none'}")
    if family == "image":
        try:
            Image.open(upload).verify()
        except Exception as exc:
            raise ValueError("File is not a valid image") from exc
        upload.seek(0)
    path = default_storage.save(f"kids/{folder}/{uuid4().hex}{extension}", upload)
    return _media_url(request, path)
```

In `backend/django_app/documents/views.py`, in `MeView.patch`, replace

```python
        if "profile_picture" in request.FILES:
            if u.profile_picture:
                u.profile_picture.delete(save=False)
            u.profile_picture = request.FILES["profile_picture"]
            u.save(update_fields=["profile_picture"])
```

with

```python
        if "profile_picture" in request.FILES:
            try:
                picture = serializers.ImageField().run_validation(request.FILES["profile_picture"])
            except serializers.ValidationError as exc:
                return Response({"detail": exc.detail}, status=status.HTTP_400_BAD_REQUEST)
            if u.profile_picture:
                u.profile_picture.delete(save=False)
            u.profile_picture = picture
            u.save(update_fields=["profile_picture"])
```

- [ ] **Step 5: Run to verify they pass**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test core.test_media kids documents)
```

Expected: all PASS.

- [ ] **Step 6: Check images still show in the app**

With the stack running, log in as a patient, upload a profile picture at `/en/dashboard/profile`. Expected: the picture renders. Then open the picture's `/media/...` URL in a private window. Expected: an authentication error, not the image.

- [ ] **Step 7: Commit**

```bash
git add backend/django_app/core backend/django_app/kids backend/django_app/documents/views.py Caddyfile
git commit -m "fix: media requires a session; uploads validated by extension and image content"
```

---

### Task 7: Bad input returns 4xx, errors stay server-side, shared scope helper, retry pause

**Files:**
- Modify: `backend/django_app/documents/access.py`
- Modify: `backend/django_app/monitoring/views.py`
- Modify: `backend/django_app/nutrition/views.py`
- Modify: `backend/django_app/carecircle/views.py`
- Modify: `backend/django_app/documents/views.py`
- Modify: `backend/fastapi_ai/core/config.py`
- Modify: `backend/fastapi_ai/extraction/router.py`
- Modify: `backend/fastapi_ai/nutrition/router.py`
- Modify: `backend/fastapi_ai/nutrition/pipeline_nutrition.py`
- Modify: `backend/fastapi_ai/core/llm.py`
- Create: `backend/fastapi_ai/tests/conftest.py`
- Test: `backend/django_app/documents/tests/test_access_helpers.py`
- Test: `backend/django_app/documents/tests/test_upload_errors.py`
- Test: `backend/fastapi_ai/tests/test_extraction_size_limit.py`
- Test: `backend/fastapi_ai/tests/test_llm_retry_delay.py`

**Interfaces:**
- Consumes: `patient_ids_for_doctor` from Task 5.
- Produces: `documents.access.parse_int(raw: object, default: int) -> int`; `documents.access.resolve_patient_scope(user, raw_patient_id: str | None) -> tuple[list[int] | None, Response | None]`.
- Produces: FastAPI setting `settings.upload_max_mb: int` (env `UPLOAD_MAX_MB`, default 10); `core.llm._RETRY_DELAY_S: float`.

- [ ] **Step 1: Write the failing Django tests**

Create `backend/django_app/documents/tests/test_access_helpers.py`:

```python
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from documents.access import parse_int, resolve_patient_scope
from monitoring.views import MonitoringTimelineView
from users.models import DoctorProfile, PatientCaregiverLink, PatientDoctorLink

User = get_user_model()


class ParseIntTests(TestCase):
    def test_falls_back_on_garbage(self) -> None:
        for raw in (None, "", "abc", "1.5", [], {}):
            self.assertEqual(parse_int(raw, 50), 50, raw)

    def test_parses_numbers(self) -> None:
        self.assertEqual(parse_int("7", 50), 7)
        self.assertEqual(parse_int(7, 50), 7)


class ResolvePatientScopeTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="pat", password="x", role="patient")
        self.doctor = User.objects.create_user(username="doc", password="x", role="doctor")
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        self.caregiver = User.objects.create_user(username="care", password="x", role="caregiver")

    def test_patient_scope_is_self(self) -> None:
        self.assertEqual(resolve_patient_scope(self.patient, None), ([self.patient.pk], None))

    def test_doctor_scope_is_linked_patients(self) -> None:
        PatientDoctorLink.objects.create(patient=self.patient, doctor=self.doctor)
        self.assertEqual(resolve_patient_scope(self.doctor, None), ([self.patient.pk], None))

    def test_caregiver_scope_is_accepted_links_only(self) -> None:
        PatientCaregiverLink.objects.create(patient=self.patient, caregiver=self.caregiver, status="pending")
        self.assertEqual(resolve_patient_scope(self.caregiver, None), ([], None))

    def test_explicit_id_without_access_is_403(self) -> None:
        ids, error = resolve_patient_scope(self.caregiver, str(self.patient.pk))
        self.assertIsNone(ids)
        self.assertEqual(error.status_code, 403)

    def test_explicit_garbage_id_is_400(self) -> None:
        ids, error = resolve_patient_scope(self.patient, "abc")
        self.assertEqual(error.status_code, 400)

    def test_timeline_survives_a_garbage_limit(self) -> None:
        request = APIRequestFactory().get("/monitoring/timeline?limit=abc")
        force_authenticate(request, user=self.patient)
        self.assertEqual(MonitoringTimelineView.as_view()(request).status_code, 200)
```

Create `backend/django_app/documents/tests/test_upload_errors.py`:

```python
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from documents.models import MedicalDocument
from documents.views import DocumentListCreateView

User = get_user_model()


class UploadErrorTests(TestCase):
    def setUp(self) -> None:
        self.patient = User.objects.create_user(username="pat", password="x", role="patient")

    def _upload(self, content_type: str = "application/pdf"):
        request = APIRequestFactory().post(
            "/documents",
            {"patient_id": self.patient.pk, "file": SimpleUploadedFile("a.pdf", b"%PDF-1", content_type=content_type)},
            format="multipart",
        )
        force_authenticate(request, user=self.patient)
        return DocumentListCreateView.as_view()(request)

    def test_unsupported_type_is_400_and_leaves_no_record(self) -> None:
        response = self._upload(content_type="application/x-msdownload")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(MedicalDocument.objects.count(), 0)

    def test_unexpected_failure_hides_the_exception_text(self) -> None:
        with patch("documents.views.process_document_upload", side_effect=RuntimeError("db password is hunter2")):
            response = self._upload()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.data["detail"], "Upload failed.")
```

Run:

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.tests.test_access_helpers documents.tests.test_upload_errors)
```

Expected: ImportError for `parse_int` / `resolve_patient_scope`; upload tests FAIL (500 with the raw text; record left behind).

- [ ] **Step 2: Add the shared helpers**

In `backend/django_app/documents/access.py` add the imports

```python
from rest_framework import status
from rest_framework.response import Response

from users.doctor_scope import is_verified_doctor, patient_ids_for_doctor
```

(replacing the single-name import from Task 5) and append:

```python
def parse_int(raw: object, default: int) -> int:
    """Query and body numbers come from the client; garbage means the default, not a 500."""
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def resolve_patient_scope(user: User, raw_patient_id: str | None) -> tuple[list[int] | None, Response | None]:
    """Patient ids the user may read: the one asked for (if allowed), else everyone in their scope."""
    if raw_patient_id:
        patient_id = parse_patient_pk(raw_patient_id)
        if patient_id is None:
            return None, Response({"detail": "patient_id must be a positive integer"}, status=status.HTTP_400_BAD_REQUEST)
        if not can_access_patient_documents(user, patient_id):
            return None, Response({"detail": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)
        return [patient_id], None

    role = getattr(user, "role", None)
    if role == "patient":
        return [int(user.pk)], None
    if role == "doctor":
        return patient_ids_for_doctor(user), None
    if role == "caregiver":
        ids = list(
            PatientCaregiverLink.objects.filter(caregiver=user, status="accepted")
            .values_list("patient_id", flat=True)
            .distinct()
        )
        return ids, None
    return [], None
```

- [ ] **Step 3: Use them at every call site**

In each of `backend/django_app/carecircle/views.py`, `backend/django_app/monitoring/views.py` and `backend/django_app/nutrition/views.py`:
- delete the whole local `def _resolve_patient_scope(...)` function
- add the import `from documents.access import parse_int, resolve_patient_scope as _resolve_patient_scope`

Leave the files' other imports alone, even if one is now unused; the full test run in Step 4 proves the modules still load.

Replace the integer parsing:

`monitoring/views.py` — replace

```python
        limit = int(request.query_params.get("limit", "50"))
        limit = min(max(limit, 1), 200)
```

with

```python
        limit = min(max(parse_int(request.query_params.get("limit"), 50), 1), 200)
```

`nutrition/views.py` — replace `int(request.query_params.get("limit", "20"))` with `parse_int(request.query_params.get("limit"), 20)`; replace `int(request_data.get("sessions_per_week", 3))` with `parse_int(request_data.get("sessions_per_week"), 3)`; replace `int(request_data.get("minutes_per_session", 30))` with `parse_int(request_data.get("minutes_per_session"), 30)`.

`carecircle/views.py` — replace `int(request.data.get("slot_duration_min") or 30)` with `parse_int(request.data.get("slot_duration_min"), 30)`.

- [ ] **Step 4: Stop leaking exception text from document views**

In `backend/django_app/documents/views.py` add at the top:

```python
import logging

logger = logging.getLogger(__name__)
```

In `DocumentListCreateView.post`, add the line `doc = None` directly above `try:`, and replace the three `except` clauses at the end with:

```python
        except FileExistsError as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        except ValueError as e:
            # Raised by the pipeline for a bad type or size; the message is ours and safe to show.
            if doc is not None:
                doc.delete()
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Document upload failed")
            return Response({"detail": "Upload failed."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
```

Delete the now-unused `import logging` that sat inside the old `except Exception` branch.

In both `DocumentDownloadView.get` and `DocumentPreviewView.get`, replace

```python
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
```

with

```python
        except FileNotFoundError:
            return Response({"detail": "File not found."}, status=status.HTTP_404_NOT_FOUND)
        except Exception:
            logger.exception("Document read failed")
            return Response({"detail": "Could not read the document."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
```

Run:

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test)
```

Expected: full suite PASS.

- [ ] **Step 5: Commit the Django half**

```bash
git add backend/django_app
git commit -m "fix: shared patient-scope helper; bad integers and upload errors return clean 4xx/5xx"
```

- [ ] **Step 6: Write the failing FastAPI tests**

Create `backend/fastapi_ai/tests/conftest.py`:

```python
import pytest


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch):
    """The gateway pauses before its one retry; tests must not wait for it."""
    monkeypatch.setattr("core.llm._sleep", lambda _s: None)
```

Create `backend/fastapi_ai/tests/test_llm_retry_delay.py`:

```python
import httpx
import openai

from core import llm


def test_retry_pauses_before_the_second_attempt(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(llm, "_sleep", slept.append)
    attempts: list[int] = []

    def flaky(**_):
        attempts.append(1)
        if len(attempts) == 1:
            raise openai.APITimeoutError(request=httpx.Request("POST", "http://azure.test"))
        return "ok"

    assert llm._with_retry(flaky) == "ok"
    assert slept == [llm._RETRY_DELAY_S]


def test_no_pause_when_the_first_attempt_succeeds(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(llm, "_sleep", slept.append)
    assert llm._with_retry(lambda **_: "ok") == "ok"
    assert slept == []
```

Create `backend/fastapi_ai/tests/test_extraction_size_limit.py`:

```python
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from jose import jwt

from core.config import settings
from extraction import router as extraction_router_module

_REACHED_PIPELINE = 418  # the fake pipeline answers with this, so the test does not depend on the response schema


def _client(monkeypatch, calls: list[int]) -> TestClient:
    async def fake_extract(content, mime_type, **_):
        calls.append(len(content))
        raise HTTPException(status_code=_REACHED_PIPELINE)

    monkeypatch.setattr(extraction_router_module, "extract_document_payload", fake_extract)
    monkeypatch.setattr(settings, "upload_max_mb", 1)
    app = FastAPI()
    app.include_router(extraction_router_module.router)
    return TestClient(app)


def _auth() -> dict[str, str]:
    token = jwt.encode({"role": "patient", "user_id": 1}, settings.jwt_shared_secret, algorithm=settings.jwt_algorithm)
    return {"Authorization": f"Bearer {token}"}


def test_file_at_the_limit_is_accepted(monkeypatch):
    calls: list[int] = []
    body = b"x" * (1024 * 1024)
    response = _client(monkeypatch, calls).post(
        "/extraction/extract", files={"file": ("a.pdf", body, "application/pdf")}, headers=_auth()
    )
    assert response.status_code == _REACHED_PIPELINE
    assert calls == [1024 * 1024]


def test_file_one_byte_over_the_limit_is_413(monkeypatch):
    calls: list[int] = []
    body = b"x" * (1024 * 1024 + 1)
    response = _client(monkeypatch, calls).post(
        "/extraction/extract", files={"file": ("a.pdf", body, "application/pdf")}, headers=_auth()
    )
    assert response.status_code == 413
    assert calls == []
```

Run:

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_llm_retry_delay.py tests/test_extraction_size_limit.py -q)
```

Expected: errors — `core.llm` has no attribute `_sleep`; `settings` has no `upload_max_mb`.

- [ ] **Step 7: Implement the FastAPI half**

In `backend/fastapi_ai/core/llm.py`:
- add `from time import sleep as _sleep` to the imports (a module-level name, so tests can replace it without touching the global `time.sleep`)
- below `_EMBED_BATCH = 64` add:

```python
_RETRY_DELAY_S = 2.0  # a rate-limited deployment needs a moment; an instant retry just fails again
```

- in `_with_retry`, directly after the line `logger.info("Azure OpenAI transient error, retrying once: %s", exc)`, add at the same indentation:

```python
            _sleep(_RETRY_DELAY_S)
```

In `backend/fastapi_ai/core/config.py`, in `Settings`, below `internal_api_key`, add:

```python
    # Same env var Django reads (UPLOAD_MAX_MB), so both services reject the same files.
    upload_max_mb: int = 10
```

In `backend/fastapi_ai/extraction/router.py`, add `from core.config import settings` to the top-level imports, delete the local `from core.config import settings` inside `extraction_health`, and replace

```python
    content = await file.read()
```

with

```python
    max_bytes = settings.upload_max_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum size of {settings.upload_max_mb} MB",
        )
```

In `backend/fastapi_ai/nutrition/router.py`:
- add `import logging` and, below the `router = ...` line, `logger = logging.getLogger(__name__)`
- replace

```python
    except Exception as e:
        print(f"Pipeline error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Pipeline failure: {str(e)}")
```

with

```python
    except Exception:
        logger.exception("Meal analysis failed")
        raise HTTPException(status_code=500, detail="Meal analysis failed.")
```

In `backend/fastapi_ai/nutrition/pipeline_nutrition.py`:
- add `import logging` to the imports and, below the imports, `logger = logging.getLogger(__name__)`
- every `print(` in this file takes a single string argument; change each one to `logger.info(`:

```bash
sed -i 's/^\(\s*\)print(/\1logger.info(/' backend/fastapi_ai/nutrition/pipeline_nutrition.py
grep -c "print(" backend/fastapi_ai/nutrition/pipeline_nutrition.py
```

Expected: `0`.

- [ ] **Step 8: Run the FastAPI suite**

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q)
```

Expected: everything PASSES except `test_chunk_sanadi_kb_real_file_sections`, which Task 9 handles. The run must not be slower than before (the autouse fixture removes the retry pause).

- [ ] **Step 9: Commit**

```bash
git add backend/fastapi_ai
git commit -m "fix: extraction size limit, retry pause, no exception text in nutrition errors"
```

---

### Task 8: Django serves requests concurrently; pinned build tool

**Files:**
- Modify: `backend/django_app/Dockerfile`
- Modify: `backend/fastapi_ai/Dockerfile`

**Interfaces:** none.

- [ ] **Step 1: Change the Django server command**

In `backend/django_app/Dockerfile`, replace the `CMD` line with:

```dockerfile
# Threads, not one sync worker: a document upload waits on OCR for up to minutes and must not block the API.
CMD ["gunicorn", "core.wsgi:application", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--workers", "2", "--threads", "8", "--timeout", "600", "--graceful-timeout", "620"]
```

- [ ] **Step 2: Pin uv in both Dockerfiles**

In `backend/django_app/Dockerfile` and `backend/fastapi_ai/Dockerfile`, replace

```dockerfile
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
```

with

```dockerfile
COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /uvx /bin/
```

(0.9.17 is the version installed on the development machine.)

- [ ] **Step 3: Verify the Django image serves two requests at once**

```bash
docker compose up -d --build db django_app
docker compose exec django_app python manage.py migrate
docker compose logs django_app | grep -i "gthread"
```

Expected: a log line `Using worker: gthread`.

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/api/v1/users/me
docker compose stop django_app
```

Expected: `401`.

- [ ] **Step 4: Commit**

```bash
git add backend/django_app/Dockerfile backend/fastapi_ai/Dockerfile
git commit -m "fix: threaded gunicorn workers; pin uv image"
```

---

### Task 9: Clean tracked files, a test suite that passes on a fresh clone, CI

**Files:**
- Modify: `.gitignore`
- Modify: `backend/fastapi_ai/tests/test_sanadi_chunking.py`
- Modify: `backend/ARCHITECTURE.md`
- Create: `.github/workflows/ci.yml`
- Untrack: `backend/medicalprescription.jpeg`, `backend/fastapi_ai/tmp/`, `backend/fastapi_ai/.deepeval/`, `frontend/tsconfig.tsbuildinfo`

**Interfaces:** none.

- [ ] **Step 1: Stop tracking files that should not be in the repository**

```bash
git rm -r --cached --ignore-unmatch backend/medicalprescription.jpeg backend/fastapi_ai/tmp backend/fastapi_ai/.deepeval frontend/tsconfig.tsbuildinfo backend/fastapi_ai/.pytest_cache .pytest_cache
```

Append to `.gitignore`:

```
backend/medicalprescription.jpeg
backend/fastapi_ai/tmp/
.deepeval/
.pytest_cache/
*.tsbuildinfo
```

The files stay on disk. `backend/medicalprescription.jpeg` remains in earlier commits; removing it from history is the owner's decision and is not done here.

- [ ] **Step 2: Make the knowledge-base test skip when its private fixture is absent**

In `backend/fastapi_ai/tests/test_sanadi_chunking.py` add `import pytest` to the imports and, in `test_chunk_sanadi_kb_real_file_sections`, replace

```python
        raise AssertionError(f"fixture missing: {root}")
```

with

```python
        pytest.skip(f"private KB fixture not present: {root}")
```

Run:

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q)
```

Expected: 0 failed, 1 skipped.

- [ ] **Step 3: Correct the architecture document**

In `backend/ARCHITECTURE.md` section 2, replace the paragraph that begins `**FastAPI does not verify these tokens.**` with:

```markdown
**FastAPI verifies the same tokens.** `fastapi_ai/core/security.py` decodes the access token (header or `access_token` cookie) with the shared `HS256` secret; `core/rbac.py` checks the role; `core/patient_access.py` checks the patient link (and, for doctors, `DoctorProfile.is_verified`). Service-to-service routes carry no user token and are gated by `X-Internal-Key` (`core/internal_auth.py`).
```

In the same section, after the RBAC paragraph, add:

```markdown
**Doctor verification.** A doctor account is created unverified. An admin sets `DoctorProfile.is_verified` in the Django admin. Until then the doctor is not listed to patients, cannot be linked, and every patient-scoped read returns nothing.

**Cookies.** Auth cookies are `httpOnly`, `Secure`, `SameSite=Lax`. The frontend must reach the API through same-origin rewrites; a cross-site frontend origin is not supported.

**Files.** Medical documents are stored under `private_media/` and streamed only by the document views after an access check. `/media/` (profile pictures, kids assets) requires a session.
```

In section 7 ("Known simplifications"), delete the row that begins `| Shared `HS256` JWT secret between Django and FastAPI, and FastAPI doesn't verify tokens`.

- [ ] **Step 4: Type-check the frontend**

```bash
(cd frontend && pnpm exec tsc --noEmit; echo "exit=$?")
```

- If it prints `exit=0`: delete the block `typescript: { ignoreBuildErrors: true, },` from `frontend/next.config.mjs`.
- If it prints errors: leave `next.config.mjs` unchanged, do not add the type-check step to CI in Step 5, and list the error count in the final report to the owner. Fixing pre-existing type errors is outside this plan.

- [ ] **Step 5: Add CI**

Create `.github/workflows/ci.yml`:

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:

jobs:
  django:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16-alpine
        env:
          POSTGRES_USER: sanadi
          POSTGRES_PASSWORD: sanadi
          POSTGRES_DB: sanadi
        ports: ["5432:5432"]
        options: >-
          --health-cmd "pg_isready -U sanadi" --health-interval 5s --health-timeout 3s --health-retries 10
    env:
      DATABASE_URL: postgresql://sanadi:sanadi@localhost:5432/sanadi
      DJANGO_SECRET_KEY: ci-only
      JWT_SHARED_SECRET: ci-only
      INTERNAL_API_KEY: ci-only
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - run: pip install -r backend/django_app/requirements.txt
      - run: python manage.py test
        working-directory: backend/django_app

  fastapi:
    runs-on: ubuntu-latest
    env:
      JWT_SHARED_SECRET: ci-only
      INTERNAL_API_KEY: ci-only
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - run: pip install -r backend/fastapi_ai/requirements.txt pytest
      - run: python -m pytest -q
        working-directory: backend/fastapi_ai

  frontend:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: pnpm/action-setup@v4
        with:
          version: 9
      - uses: actions/setup-node@v4
        with:
          node-version: 22
          cache: pnpm
          cache-dependency-path: frontend/pnpm-lock.yaml
      - run: pnpm install --frozen-lockfile
        working-directory: frontend
      - run: pnpm exec tsc --noEmit
        working-directory: frontend
```

If Step 4 found type errors, delete the last `- run: pnpm exec tsc --noEmit` step and its `working-directory` line.

- [ ] **Step 6: Run everything once more locally**

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test)
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q)
git status --short
```

Expected: Django suite PASS; FastAPI 0 failed, 1 skipped; `git status` lists only the files this task changed.

- [ ] **Step 7: Commit**

```bash
git add .gitignore .github backend/fastapi_ai/tests/test_sanadi_chunking.py backend/ARCHITECTURE.md frontend/next.config.mjs
git commit -m "chore: untrack private and generated files; skip KB test without fixture; add CI; update architecture doc"
```


---

### Task 10: Rename every mention of "Glunova" to "Sanadi"

**Files:**
- Rename: `backend/fastapi_ai/monitoring/fusion_v11/glunova_predictor.py` → `sanadi_predictor.py`
- Rename: `backend/fastapi_ai/monitoring/fusion_v11/glunova_config.json` → `sanadi_config.json`
- Rename: `backend/fastapi_ai/monitoring/fusion_v11/glunova_api_schema.json` → `sanadi_api_schema.json`
- Rename: `frontend/public/glunova_logo.png` → `sanadi_logo.png`
- Rename: `frontend/public/glunova_dark_logo.png` → `sanadi_dark_logo.png`
- Modify: every tracked text file that contains the old name (about 50 files), except this plan file
- Test: `backend/fastapi_ai/tests/test_project_name.py`

**Interfaces:**
- Consumes: the finished state of Tasks 1–9. Run this task last.
- Produces: no tracked file other than this plan contains "glunova" in any letter case. Renamed identifiers that other code may reference:
  - Python: `GlunovaTokenObtainPairView` → `SanadiTokenObtainPairView`, `GlunovaTokenObtainPairSerializer` → `SanadiTokenObtainPairSerializer`, `GlunovaTokenRefreshView` → `SanadiTokenRefreshView`, `GlunovaSystem` → `SanadiSystem`, module `monitoring.fusion_v11.glunova_predictor` → `monitoring.fusion_v11.sanadi_predictor`
  - Frontend: translation key `nav.glunovaUser` → `nav.sanadiUser`; browser storage keys `glunova-font-size` → `sanadi-font-size`, `glunova-line-height` → `sanadi-line-height`
  - Defaults: database URL `postgresql://sanadi:sanadi@localhost:5432/sanadi` in `core/settings.py` and `core/config.py`

What this changes for people, and what it cannot change:

- A user's saved font size and line height reset once, because the browser storage keys change.
- The logo images contain no text, so only their file names change.
- **Names that live outside the repository are renamed in the files but not in the outside world.** After this task the deploy files point at things that do not exist yet: the domain `sanadi.duckdns.org` (`Caddyfile`), the images `ghcr.io/edamhakim/sanadi-django` and `sanadi-fastapi` (`docker-compose.prod.yml`), the Azure resource group `sanadi-rg` and VM `sanadi-vm`, and the VM folder `~/sanadi` (`deploy/*.sh`). Production deployment will not work until the owner creates or renames those. The owner has deferred production, so this is accepted; say so in the final report.
- Model checkpoint files (in the git-ignored `models/` folders) are not touched. Step 5 checks that the renamed predictor module still imports.

- [ ] **Step 1: Write the failing guard test**

Create `backend/fastapi_ai/tests/test_project_name.py`:

```python
import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
# The rename plan has to spell the old name to describe the rename.
_ALLOWED = "docs/superpowers/plans/2026-10-13-review-hardening.md"


def _git(*args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=_REPO, capture_output=True, text=True, encoding="utf-8")
    return [line for line in out.stdout.splitlines() if line]


def test_old_project_name_is_gone_from_file_contents():
    hits = _git("grep", "-Iil", "glunova", "--", ".", f":!{_ALLOWED}")
    assert hits == [], f"old project name still in: {hits}"


def test_old_project_name_is_gone_from_file_names():
    hits = [path for path in _git("ls-files") if "glunova" in path.lower()]
    assert hits == [], f"old project name still in file names: {hits}"
```

The guard runs with the FastAPI suite, so the `fastapi` job in `.github/workflows/ci.yml` (Task 9) enforces it on every push with no workflow change.

Run:

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_project_name.py -q)
```

Expected: 2 FAIL, listing about 50 files and 5 file names.

- [ ] **Step 2: Rename the five files**

```bash
git mv backend/fastapi_ai/monitoring/fusion_v11/glunova_predictor.py backend/fastapi_ai/monitoring/fusion_v11/sanadi_predictor.py
git mv backend/fastapi_ai/monitoring/fusion_v11/glunova_config.json backend/fastapi_ai/monitoring/fusion_v11/sanadi_config.json
git mv backend/fastapi_ai/monitoring/fusion_v11/glunova_api_schema.json backend/fastapi_ai/monitoring/fusion_v11/sanadi_api_schema.json
git mv frontend/public/glunova_logo.png frontend/public/sanadi_logo.png
git mv frontend/public/glunova_dark_logo.png frontend/public/sanadi_dark_logo.png
```

- [ ] **Step 3: Replace the name in every tracked text file**

`GlunovaSanadi` is replaced first so two user-agent strings do not become `SanadiSanadi`. `-I` skips binary files. This plan file is excluded.

```bash
PLAN=docs/superpowers/plans/2026-10-13-review-hardening.md
git grep -Iil glunova -- . ":!$PLAN" | while IFS= read -r f; do
  sed -i -e 's/GlunovaSanadi/Sanadi/g' -e 's/Glunova/Sanadi/g' -e 's/GLUNOVA/SANADI/g' -e 's/glunova/sanadi/g' "$f"
done
git grep -Iic glunova -- . ":!$PLAN"
```

Expected: the last command prints nothing.

- [ ] **Step 4: Review what the replacement touched**

```bash
git diff --stat | tail -3
git diff -- Caddyfile docker-compose.yml docker-compose.prod.yml deploy backend/django_app/core/settings.py backend/fastapi_ai/core/config.py frontend/messages
```

Check by eye:
- `frontend/messages/en.json`, `fr.json`, `ar.json`: the key is now `sanadiUser` and appears once per file; the Arabic text is intact (not garbled).
- `backend/django_app/core/settings.py` and `backend/fastapi_ai/core/config.py`: the default database URL is `sanadi:sanadi@localhost:5432/sanadi`.
- `docker-compose.yml`: unchanged by this step (Task 1 already used `sanadi`).

Confirm the only migration touched is a docstring:

```bash
git diff --name-only -- '*/migrations/*'
git diff -- backend/django_app/monitoring/migrations/0005_remove_moderate_tier.py
```

Expected: only `backend/django_app/monitoring/migrations/0005_remove_moderate_tier.py` is listed, and its diff is one docstring line. If any operation, dependency or `name=` argument changed, stop and report; a migration's behaviour must not change.

- [ ] **Step 5: Prove nothing broke**

```bash
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -c "from monitoring.fusion_v11 import sanadi_predictor as p; print(p.SanadiSystem.__name__)")
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -c "from monitoring.services import fusion_service; print(fusion_service.CONFIG_PATH.name, fusion_service.CONFIG_PATH.is_file())")
```

Expected: `SanadiSystem`, then `sanadi_config.json True`.

```bash
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run)
(cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test)
(cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q)
(cd frontend && pnpm exec tsc --noEmit; echo "exit=$?")
```

Expected: `No changes detected`; Django suite PASS; FastAPI 0 failed, 1 skipped, including the 2 guard tests; the type check ends the same way it did in Task 9 Step 4.

Then check the app by eye. Start the stack and open `http://localhost:3000/en/login`. Expected: the logo shows on the login page and in the sidebar after login, and the browser tab icon loads.

If model checkpoints are present under `backend/fastapi_ai/**/models/`, log in as a patient with HbA1c and glucose set and press the risk refresh on the monitoring page. Expected: a risk tier is returned. If the checkpoints are absent, say in the final report that the fusion predictor was import-checked only.

- [ ] **Step 6: Remove local leftovers with the old name**

These are on the development machine only and are not tracked:

```bash
docker rm -f glunova-django glunova-fastapi 2>/dev/null; docker image ls --format '{{.Repository}}' | grep -i glunova
```

Expected: the containers are removed if they existed. If the second command lists images, report them to the owner; do not delete images without being asked.

- [ ] **Step 7: Commit**

```bash
git add -A backend frontend deploy docs Caddyfile docker-compose.yml docker-compose.prod.yml Makefile README.md scripts
git status --short
git commit -m "chore: rename Glunova to Sanadi across code, config, file names and docs"
```

Before committing, read the `git status --short` output: it must list only renames and modifications from this task. If it lists a file you did not change, unstage it.

Do not push. Pushing and opening a pull request are the owner's call.
