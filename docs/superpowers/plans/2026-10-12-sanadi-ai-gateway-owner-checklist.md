# AI gateway: owner checklist (needs Azure credentials / real services)

Nothing below was run by the implementation agents.

## 1. Configure
- [ ] In `backend/.env` set `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT_SMALL`, `AZURE_OPENAI_DEPLOYMENT_LARGE`, `AZURE_OPENAI_DEPLOYMENT_EMBEDDING` (= `text-embedding-3-small`). Deployment names, not model ids. `docker-compose*.yml` use `env_file: ./backend/.env`, so no compose change is needed.
- [ ] Django test DB: a leftover `test_postgres` exists; run Django tests with `--keepdb` (or drop it).

## 2. Rebuild vector stores (size 384 -> 1536; deletes data, so run deliberately)
From `backend/fastapi_ai`:
1. `python scripts/clear_patient_memory_qdrant.py --yes` (wipes ALL episodic memory)
2. `python scripts/embed_psychology_qdrant.py`
3. Confirm both collections report size 1536 and the KB point count matches `tmp/psychology_embed_audit.json`.
4. Arabic retrieval check via the companion KB search; note top passage titles in the PR: `كيفاش نخفض السكر`, two more Arabic diabetes questions, `3andi stress barcha`, one more Tunisian-Latin diabetes question.

## 3. Docker image
- [ ] In a built fastapi image: `tesseract --list-langs` shows `eng`, `fra`, `ara`; `pytesseract` is now in requirements.txt.

## 4. Extraction evaluation (before/after)
- [ ] `scripts/run_extraction_evaluation.py` needs `--dataset` and a judge key. The only sample dataset points at a missing `medicalprescription.jpeg`, so no baseline exists. Provide a labelled set, run it on the pre-migration commit (`main`) and on `ai-gateway`, and compare. If a metric drops, move that call to the `"large"` tier.

## 5. Live end-to-end (one per feature), then confirm usage rows
Upload a prescription (extraction + medication tie-break/OCR correction); companion message in English and in Arabic; end a session (consolidation + translate); change a risk tier (alert text + risk reasoner); submit a meal photo; generate a wellness plan.
```sql
SELECT feature, tier, count(*), sum(prompt_tokens+completion_tokens)
FROM monitoring_aiusage GROUP BY 1,2;
```
Expected features: extraction, medication_tiebreak, medication_ocr_correction, companion, memory_consolidation, memory_translate, alert, risk_reasoner, meal_vision, meal_nutrition, wellness_plan, kb_embed. Small tier: extraction, medication_*, alert, memory_*; large: companion, risk_reasoner, meal_*, wellness_plan.

## 6. Cap check
- [ ] Set `AI_DAILY_TOKEN_CAP_PER_USER=1` in `backend/.env`, restart FastAPI, make any capped call (e.g. companion message) as a test user: expect HTTP 429 `{"detail": "Daily AI usage limit reached. Try again tomorrow."}`. Restore `200000` and restart.

## 7. Known follow-ups (not blocking)
- `ChatResult.text` is `""` when the model returns no content (content filter); callers may want to treat that as a failure.
- Django views do not map upstream FastAPI 429/503 to user-facing messages.
- Standalone `nutrition/app.py` has no auth/user_id and fails at startup when Azure is unconfigured.
- `backend/Psychology Architecture.md` and `fastapi_ai/agent/agent_architecture.md` still describe Groq models / 384-dim embeddings.
- Patient-memory search against a 384-dim collection logs a warning and falls back to recency until step 2 is done.
- Speech (`voice_service.py`) and `kids/views.py` still use Groq (weeks 7-8 / flagged off), so `GROQ_API_KEY` and `groq` in requirements.txt stay.
