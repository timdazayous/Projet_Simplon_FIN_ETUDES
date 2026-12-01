"""Point de santé, sans authentification (supervision, sondes de conteneur)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.api.deps import DbDep
from src.api.schemas import HealthResponse

router = APIRouter(tags=["Supervision"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="État de l'API",
    description="Répond 200 si l'API et la base répondent, 503 sinon. Aucune donnée n'est exposée.",
    responses={503: {"model": HealthResponse, "description": "Base injoignable"}},
)
def health(db: DbDep):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503, content=HealthResponse(status="degraded", database="down").model_dump()
        )
    return HealthResponse(status="ok", database="ok")
