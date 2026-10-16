.PHONY: backend-up backend-down backend-logs backend-rebuild backend-local backend-local-unix db-up test contract api-schema jwt-keys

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
	docker compose up -d --wait db litellm redis

test:
	cd backend/django_app && ../.venv/Scripts/python.exe manage.py test
	cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q
	$(MAKE) contract

# Throwaway database: the dev database is never migrated or read by these tests.
DB_CONTAINER ?= sanadi-db
CONTRACT_DB_URL = postgresql://sanadi:sanadi@localhost:5432/sanadi_contract

contract:
	-docker exec $(DB_CONTAINER) psql -U sanadi -c "CREATE DATABASE sanadi_contract"
	cd backend/django_app && DATABASE_URL=$(CONTRACT_DB_URL) ../.venv/Scripts/python.exe manage.py migrate --noinput
	cd backend && DATABASE_URL=$(CONTRACT_DB_URL) .venv/Scripts/python.exe -m pytest contract_tests -q

api-schema:
	cd backend/django_app && ../.venv/Scripts/python.exe manage.py spectacular --format openapi-json --file ../../frontend/lib/api/schema/django.json --validate --fail-on-warn
	cd backend/fastapi_ai && ../.venv/Scripts/python.exe scripts/dump_openapi.py ../../frontend/lib/api/schema/fastapi.json
	cd frontend && pnpm gen:api-types

jwt-keys:
	backend/.venv/Scripts/python.exe scripts/gen_jwt_keys.py
