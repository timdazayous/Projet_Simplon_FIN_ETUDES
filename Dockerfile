# Image de l'API de données (Issue #102, docs/api/conteneur-monitoring.md).
# Aucun secret ici : toute la configuration arrive par variables d'environnement au démarrage.
# Construction (depuis la racine du dépôt) : docker build -t triage-api:dev .

# Étape 1 : installer les dépendances avec uv dans un environnement virtuel.
# Tags précis, tous publiés depuis plus de deux semaines au 2026-12-02 :
#   python 3.12.15-slim-bookworm (Docker Hub, 2026-10-21), uv 0.13.9 (2026-11-17).
FROM python:3.12.15-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Les fichiers de dépendances d'abord : cette couche est réutilisée tant qu'ils ne changent pas
COPY pyproject.toml uv.lock ./
# --frozen : exactement les versions de uv.lock ; --no-dev : sans pytest ni ruff ;
# --no-install-project : le projet n'est pas un paquet, son code est copié à l'étape suivante
RUN uv sync --frozen --no-dev --no-install-project

# Étape 2 : image finale, sans uv ni outils de construction.
FROM python:3.12.15-slim-bookworm
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Utilisateur sans droits particuliers : une faille de l'API ne donne pas root dans le conteneur
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
# Seulement ce que l'API lit : le code, la taxonomie et les contrats, les scripts SQL du schéma
COPY src ./src
COPY config ./config
COPY sql ./sql
USER app
EXPOSE 8000
# Sonde du conteneur : urlopen lève une erreur sur un 503 (base injoignable), donc « unhealthy »
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"]
CMD ["uvicorn", "src.api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
