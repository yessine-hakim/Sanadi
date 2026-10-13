# Sanadi Evaluation

This package runs offline evaluation for the psychology module with:
- RAGAS (retrieval/grounding)
- DeepEval (quality/safety)

## Run

From `backend/fastapi_ai`:

`python scripts/run_sanadi_evaluation.py`

### Setup and judge model

- Install the evaluation packages: `pip install -r requirements-eval.txt` (they are not in `requirements.txt`).
- Set the `AZURE_OPENAI_*` values in `backend/.env`. Both the RAGAS and DeepEval judges use the
  `AZURE_OPENAI_DEPLOYMENT_LARGE` deployment; without them the run falls back to lexical scoring and says why.

Optional flags:
- `--dataset <path>` custom JSONL dataset
- `--output-dir <path>` report output directory
- `--strict` fail on thresholds

## Outputs

Reports are written to `backend/fastapi_ai/tmp/sanadi_eval_reports/`:
- `<run_id>.json` full machine-readable report
- `<run_id>.md` summary report
