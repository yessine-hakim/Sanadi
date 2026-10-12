from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.llm import AIQuotaExceeded, AIUnavailable


def register_ai_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AIQuotaExceeded)
    async def _quota(_: Request, __: AIQuotaExceeded) -> JSONResponse:
        return JSONResponse(
            {"detail": "Daily AI usage limit reached. Try again tomorrow."}, status_code=429
        )

    @app.exception_handler(AIUnavailable)
    async def _unavailable(_: Request, __: AIUnavailable) -> JSONResponse:
        return JSONResponse({"detail": "AI service temporarily unavailable."}, status_code=503)
