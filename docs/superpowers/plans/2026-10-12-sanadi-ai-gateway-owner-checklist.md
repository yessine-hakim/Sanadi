# AI gateway: owner checklist (needs Azure credentials / real services)

Nothing below was run by the implementation agents.

## Prerequisites (Azure portal)
- [ ] `AZURE_OPENAI_DEPLOYMENT_SMALL` and `_LARGE` must be NON-reasoning chat models (gpt-4o / gpt-4.1 class) on api-version `2024-10-21`. The gateway always sends `max_tokens` and often `temperature`; reasoning deployments (o-series, gpt-5 family) reject both with HTTP 400 and every feature silently degrades. The small deployment must accept image input (extraction vision).
- [ ] Azure's default content filter blocks self-harm content at medium severity on prompts AND completions, which would blank companion replies to distressed patients. On the companion (large) deployment, relax the self-harm filter (e.g. block only at high severity).

## 1. Configure
- [ ] FIRST, from `backend/django_app`: `python manage.py migrate` (creates `monitoring_aiusage`, migration `monitoring.0008_aiusage`). No Dockerfile, compose file or `deploy/` script runs migrations. Without it every usage write fails with a warning and the cap check fails open: no metering and no cap.
- [ ] In `backend/.env` set `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT_SMALL`, `AZURE_OPENAI_DEPLOYMENT_LARGE`, `AZURE_OPENAI_DEPLOYMENT_EMBEDDING` (= `text-embedding-3-small`). Deployment names, not model ids. `docker-compose*.yml` use `env_file: ./backend/.env`, so no compose change is needed.
- [ ] Django test DB: a leftover `test_postgres` exists; run Django tests with `--keepdb` (or drop it).

## 2. Rebuild vector stores (size 384 -> 1536; deletes data, so run deliberately)
From `backend/fastapi_ai`:
0. Probe Azure embeddings FIRST, because `embed_psychology_qdrant.py` deletes the KB collection before embedding: `python -c "from core import llm; print(len(llm.embed(['probe'], user_id=None, feature='probe')[0]))"` must print `1536`.
1. `python scripts/clear_patient_memory_qdrant.py --yes` (wipes ALL episodic memory)
2. `python scripts/embed_psychology_qdrant.py`
3. Confirm both collections report size 1536 and the KB point count matches `tmp/psychology_embed_audit.json`.
4. Arabic retrieval check via the companion KB search; note top passage titles in the PR: `كيفاش نخفض السكر`, two more Arabic diabetes questions, `3andi stress barcha`, one more Tunisian-Latin diabetes question.
5. [ ] For each check also record `retrieval_quality` and `anomaly_flags` from the companion response. `MIN_RETRIEVAL_SCORE = 0.16` (`psychology/service.py`) and the rerank weights (`PSYCHOLOGY_KB_RERANK_*`) were calibrated for MiniLM; if retrieval is rejected (`retrieval_*` flags), retune them for `text-embedding-3-small`.

## 3. Docker image
- [ ] In a built fastapi image: `tesseract --list-langs` shows `eng`, `fra`, `ara`; `pytesseract` is now in requirements.txt.

## 4. Extraction evaluation (before/after)
- [ ] `scripts/run_extraction_evaluation.py` needs `--dataset` and a judge key. The only sample dataset points at a missing `medicalprescription.jpeg`, so no baseline exists. Provide a labelled set, run it on the pre-migration commit (`main`) and on `ai-gateway`, and compare. If a metric drops, move that call to the `"large"` tier.

## 5. Live end-to-end (one per feature), then confirm usage rows
Upload a prescription (extraction + medication tie-break/OCR correction); companion message in English and in Arabic; a distress-phrased (non-crisis) companion message in English and in Arabic, e.g. "I feel sad and exhausted all the time lately" / "أشعر بالحزن والتعب طوال الوقت" (expect a real reply, not an empty one or a content-filter error); end a session (consolidation + translate); change a risk tier (alert text + risk reasoner); submit a meal photo; generate a wellness plan.
```sql
SELECT feature, tier, count(*), sum(prompt_tokens+completion_tokens)
FROM monitoring_aiusage GROUP BY 1,2;
```
Expected features: extraction, medication_tiebreak, medication_ocr_correction, companion, memory_consolidation, memory_translate, alert, risk_reasoner, meal_vision, meal_nutrition, wellness_plan, kb_embed. Small tier: extraction, medication_*, alert, memory_*; large: companion, risk_reasoner, meal_*, wellness_plan.

## 6. Cap check
- [ ] Set `AI_DAILY_TOKEN_CAP_PER_USER=1` in `backend/.env`, restart FastAPI, make any capped call (e.g. companion message) as a test user: expect HTTP 429 `{"detail": "Daily AI usage limit reached. Try again tomorrow."}`. Restore `200000` and restart.

## 7. Known follow-ups (not blocking)
- `ChatResult.text` is `""` when the model returns no content (content filter); callers may want to treat that as a failure.
- Django wellness-plan views now pass FastAPI's 429/503 through and document extraction stores the readable detail; the document upload view's own status codes are unchanged.
- Standalone `nutrition/app.py` has no auth/user_id and fails at startup when Azure is unconfigured.
- `backend/Psychology Architecture.md` and `fastapi_ai/agent/agent_architecture.md` still describe Groq models / 384-dim embeddings.
- Patient-memory search against a 384-dim collection logs a warning and falls back to recency until step 2 is done.
- Speech (`voice_service.py`) and `kids/views.py` still use Groq (weeks 7-8 / flagged off), so `GROQ_API_KEY` and `groq` in requirements.txt stay.
