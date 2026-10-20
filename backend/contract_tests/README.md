# Contract tests

Django and FastAPI share one Postgres database and several rules (patient access, audit rows, JWTs, Celery task names). Each service's own tests cannot see where the two meet; these tests do. Background: [ARCHITECTURE.md §7](../ARCHITECTURE.md#7-shared-database-contract-tests).

## What each test guards

| Test | Guards |
|---|---|
| [test_sql_schema_contract.py](test_sql_schema_contract.py) | Every literal SQL statement in FastAPI plans (nothing runs) against the schema Django migrated. A renamed or dropped column fails here, not in production. Non-literal SQL must be listed in `DYNAMIC_SQL`, which is empty; keep it that way. |
| [test_patient_access_parity.py](test_patient_access_parity.py) | Django's `users/access.py` and FastAPI's `core/patient_access.py` give the same allow/deny for every actor/patient pair in the matrix. |
| [test_audit_parity.py](test_audit_parity.py) | Both services write the same audit rows for the same actor/patient pair. |
| [test_jwt_compat.py](test_jwt_compat.py) | A token Django mints verifies in FastAPI, and the retired JWT library stays retired. |
| [test_task_names.py](test_task_names.py) | Every task FastAPI publishes, and every task beat schedules, is registered by the Django worker. |
| [test_vector_kb.py](test_vector_kb.py), [test_vector_memory.py](test_vector_memory.py) | FastAPI's pgvector knowledge base and patient memory work against the migrated Django tables. |
| [test_guard.py](test_guard.py) | The suite refuses to start unless `DATABASE_URL` names a database ending in `_contract`. |

## Running

From the repository root, with Docker Desktop running and the `sanadi-db` container up (`make db-up`):

```bash
make contract
```

It creates the throwaway database `sanadi_contract` if missing, migrates it, then runs `pytest contract_tests`. The dev database is never migrated or read. Some tests commit real rows (FastAPI uses its own connections), which is why the `_contract` guard has no exception, in CI either.

## Adding a relationship type

A new role, link table or link status changes the access rule in both services. Follow the steps in the docstring of [test_patient_access_parity.py](test_patient_access_parity.py): seed the new actors, add a matrix row for every allowed and denied case, and change both services together.
