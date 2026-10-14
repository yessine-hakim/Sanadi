Tests that need both services and a migrated Postgres. Run from the repo root with `make contract`.
It creates and migrates a throwaway `sanadi_contract` database; the dev database is never touched.
Each run refuses to start unless `DATABASE_URL` names a database ending in `_contract` (or `CI` is set).
