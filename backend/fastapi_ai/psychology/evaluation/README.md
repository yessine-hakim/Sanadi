# Sanadi Evaluation

This package runs offline evaluation for the psychology module with:
- RAGAS (retrieval/grounding)
- DeepEval (quality/safety)

## Run

From `backend/fastapi_ai`:

`python scripts/run_sanadi_evaluation.py`

### Setup and judge model

- Install the evaluation packages: `uv sync --all-packages --group dev --group eval`, run in `backend/` (they are not in the default install).
- Set `LLM_BASE_URL` and `LLM_API_KEY` in `backend/.env` and run the LiteLLM proxy (`docker compose up litellm`). Both the RAGAS and DeepEval judges use the
  `large` alias (`LLM_MODEL_LARGE`); without them the run falls back to lexical scoring and says why.

Optional flags:
- `--dataset <path>` custom JSONL dataset
- `--output-dir <path>` report output directory
- `--strict` fail on thresholds

## Outputs

Reports are written to `backend/fastapi_ai/tmp/sanadi_eval_reports/`:
- `<run_id>.json` full machine-readable report
- `<run_id>.md` summary report
