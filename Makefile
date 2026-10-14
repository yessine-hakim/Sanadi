.PHONY: backend-up backend-down backend-logs backend-rebuild backend-local backend-local-unix db-up test contract

backend-up:
	docker compose up django_app fastapi_ai

backend-down:
	docker compose down

backend-logs:
	docker compose logs -f django_app fastapi_ai

backend-rebuild:
	docker compose up --build -d django_app fastapi_ai

backend-local:
	scripts\\start_backends_local.bat

db-up:
	docker compose up -d --wait db litellm

test:
	cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test
	cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q
	$(MAKE) contract

# Throwaway database: the dev database is never migrated or read by these tests.
CONTRACT_DB_URL = postgresql://sanadi:sanadi@localhost:5432/sanadi_contract

contract:
	-docker exec sanadi-db psql -U sanadi -c "CREATE DATABASE sanadi_contract"
	cd backend/django_app && DATABASE_URL=$(CONTRACT_DB_URL) ../../.venv/Scripts/python.exe manage.py migrate --noinput
	cd backend && DATABASE_URL=$(CONTRACT_DB_URL) ../.venv/Scripts/python.exe -m pytest contract_tests -q
