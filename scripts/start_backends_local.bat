@echo off
setlocal

cd /d "%~dp0\.."
set "ROOT=%cd%"

if not exist backend\.env (
  echo Missing backend\.env file.
  exit /b 1
)

if not exist backend\jwt-private.env (
  echo Warning: backend\jwt-private.env is missing. With DJANGO_DEBUG=true Django uses a throwaway key and FastAPI rejects its tokens until you run make jwt-keys.
)

echo [1/3] Installing backend dependencies into backend\.venv ...
pushd backend
uv sync --all-packages --group dev
set "SYNC_ERR=%errorlevel%"
popd
if not "%SYNC_ERR%"=="0" goto :fail

set "PY=%ROOT%\backend\.venv\Scripts\python.exe"

docker compose up -d --wait db litellm
if errorlevel 1 goto :fail

echo [2/3] Running Django migrations...
"%PY%" backend\django_app\manage.py makemigrations
"%PY%" backend\django_app\manage.py migrate
if errorlevel 1 goto :fail

echo [3/3] Starting Django and FastAPI in separate windows...
start "Sanadi Django" /D "%ROOT%" "%PY%" backend\django_app\manage.py runserver 0.0.0.0:8000
start "Sanadi FastAPI" /D "%ROOT%" "%PY%" -m uvicorn --app-dir backend/fastapi_ai main:app --host 0.0.0.0 --port 8001 --reload

echo Backends started:
echo - Django: http://localhost:8000
echo - FastAPI: http://localhost:8001
echo - FastAPI Docs: http://localhost:8001/docs
exit /b 0

:fail
echo Failed to start local backends.
exit /b 1
