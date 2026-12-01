"""Application FastAPI : ``uv run uvicorn src.api.main:create_app --factory``.

``create_app`` est une fonction (et non une variable globale) pour que les tests fabriquent une
application avec leurs propres réglages et leur propre base.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import Engine

from src.api.config import Settings, get_settings
from src.api.database import engine_from_settings, make_session_factory
from src.api.routers import auth, health

API_PREFIX = "/api/v1"

DESCRIPTION = """
API de données du projet de triage IA des tickets d'un MSP.

## Authentification

1. `POST /api/v1/auth/token` (formulaire OAuth2) renvoie un **jeton d'accès** (JWT, 15 minutes par
   défaut) et un **jeton de rafraîchissement** (7 jours par défaut, à usage unique).
2. Chaque requête protégée envoie `Authorization: Bearer <jeton d'accès>`.
3. `POST /api/v1/auth/refresh` échange le jeton de rafraîchissement contre une nouvelle paire.
   Un jeton déjà utilisé qui revient révoque toute la session.
4. `POST /api/v1/auth/logout` révoque la session.

## Rôles

| Rôle | Accès |
|---|---|
| `client` | Uniquement les données de **son** entreprise |
| `technicien` | Toutes les entreprises, sans les identités des demandeurs |
| `responsable` | Comme le technicien, plus les identités (chaque lecture est journalisée) |
| `administrateur` | Tous les droits |

Réponses d'erreur : `401` jeton absent, invalide ou expiré ; `403` droits insuffisants ;
`429` trop de tentatives de connexion (5 par minute et par adresse IP).
Aucune inscription publique : les comptes sont créés par un administrateur.
"""

LOGGER = logging.getLogger("triage.api")

# /docs charge un script externe et du code en ligne : la CSP stricte le casserait
DOC_PATHS = ("/docs", "/redoc", "/openapi.json")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = engine or engine_from_settings(settings)

    app = FastAPI(
        title="API de données — Triage IA des tickets MSP",
        description=DESCRIPTION,
        version="0.1.0",
        docs_url="/docs" if settings.api_docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.api_docs_enabled else None,
    )
    app.state.settings = settings
    app.state.session_factory = make_session_factory(engine)

    # Limitation de débit par adresse IP. Derrière un reverse proxy, il faudra lui faire lire
    # l'adresse transmise (X-Forwarded-For) d'un proxy de confiance : voir docs/api/index.md.
    limiter = Limiter(key_func=get_remote_address)
    app.state.limiter = limiter

    @app.exception_handler(RateLimitExceeded)
    def too_many_requests(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"detail": "Trop de tentatives, réessayez dans une minute"},
            headers={"Retry-After": "60"},
        )

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI recopie par défaut la valeur reçue (« input ») dans l'erreur 422 : pour un
        # formulaire de connexion, ce serait le mot de passe. On ne garde que le champ et le motif.
        errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.api_cors_origin],
        allow_credentials=False,  # jetons dans l'en-tête Authorization, pas de cookie
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if request.url.path not in DOC_PATHS:
            response.headers["Content-Security-Policy"] = API_CSP
        return response

    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(
        auth.build_auth_router(limiter, settings.api_login_rate_limit), prefix=API_PREFIX
    )
    return app
