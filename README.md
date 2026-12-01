# Triage IA des tickets et alertes MSP

Projet de fin de formation **Développeur en intelligence artificielle (Simplon)**.

## Problème

Un MSP (prestataire d'infogérance) reçoit des centaines de tickets et d'alertes par jour dans une file unique. Le tri (catégorie, urgence, équipe, recherche de cas similaires) est manuel, lent et source d'erreurs de routage.

## Solution

Pour chaque ticket entrant, l'application :

1. **classe** le ticket (catégorie, urgence, équipe) avec un modèle entraîné dans le projet ;
2. **réévalue la priorité** des tickets ouverts via un LLM, quand un message du client signale une urgence, une échéance ou un impact métier (proposition soumise à la revue de priorité) ;
3. **apprend des corrections** des techniciens (boucle de feedback, ré-entraînement).

Aucune action n'est exécutée sur les systèmes des clients : les tickets sont créés et classés automatiquement quand la confiance est suffisante, et les cas incertains sont soumis à un technicien.

> Commanditaire fictif : un MSP d'une trentaine de personnes gérant une soixantaine de PME clientes.

## Avancement

| Bloc | État au 30 novembre 2026 |
|---|---|
| **E1** Données | Les 5 sources sont extraites et agrégées, le corpus d'entraînement est assemblé. En cours : modèle de données Merise et base PostgreSQL, puis API de données. |
| **E2** Service IA | Service LLM choisi (Groq, repli Ollama), preuve de concept faite. Veille outillée : agrégateur FreshRSS et brouillon de synthèse par un LLM local. |
| **E3** Modèle | À venir : classifieur TF-IDF + régression logistique, ré-entraîné par la CI. |
| **E4** Application | À venir : API et interface React. |
| **E5** Production | À venir : monitoring, alertes, incident. |

Le backlog et les sprints sont suivis dans le [GitHub Project](https://github.com/users/timdazayous/projects/2).

## Sources de données

| Type exigé | Source | Script | Documentation |
|---|---|---|---|
| Fichier | Jeux publics de tickets, traduits en français | `scripts/fetch_public_datasets.py`, `scripts/translate_all.py` | [jeux-publics.md](docs/donnees/jeux-publics.md) |
| API REST | endoflife.date (fins de support), CERT-FR (avis de sécurité) | `scripts/fetch_eol.py`, `scripts/fetch_certfr.py` | [endoflife.md](docs/donnees/endoflife.md), [certfr.md](docs/donnees/certfr.md) |
| Base de données | MariaDB de GLPI, en SQL direct, compte en lecture seule | `scripts/extract_glpi_sql.py` | [glpi-extraction-sql.md](docs/donnees/glpi-extraction-sql.md) |
| Scraping | Problèmes connus de Windows | `scripts/fetch_windows_issues.py` | [windows-known-issues.md](docs/donnees/windows-known-issues.md) |
| Big data | Historique d'environ 500 000 tickets en Parquet, lu par Spark | `scripts/build_history.py`, `scripts/extract_bigdata.py` | [bigdata.md](docs/donnees/bigdata.md) |

`scripts/aggregate.py` réunit ensuite les sources en un seul jeu ([agregation.md](docs/donnees/agregation.md)). Les noms de personnes sont masqués avant tout traitement ([masquage-noms.md](docs/donnees/masquage-noms.md)). `scripts/import_aggregated.py` charge ce jeu dans PostgreSQL, avec des identités fictives chiffrées : voir [IMPORT.md](IMPORT.md). Aucune donnée n'est versionnée dans Git.

## Structure du dépôt

| Dossier | Contenu |
|---|---|
| `src/data/` | Extraction des sources, nettoyage, masquage, agrégation, générateur de tickets fictifs |
| `src/bigdata/` | Extraction, requêtes Spark SQL et benchmark sur l'historique Parquet |
| `src/llm/` | Abstraction LLM (Groq / Ollama) |
| `src/veille/` | Brouillon de synthèse de veille à partir de FreshRSS |
| `src/api/`, `src/classifier/` | API REST (FastAPI) et classifieur : à venir |
| `scripts/` | Points de lancement des traitements (un script par étape) |
| `sql/` | Requêtes SQL versionnées (GLPI, Spark SQL) |
| `config/` | Taxonomie, règles de routage, listes de produits et de sources |
| `infra/` | Services Docker : GLPI + MariaDB, Spark |
| `tools/` | Outils annexes : agrégateur de veille FreshRSS |
| `tests/` | Tests pytest |
| `docs/` | Documentation destinée au jury (site Zensical) |
| `data/`, `models/` | Données et modèles locaux, non versionnés dans Git |

## Démarrage

```bash
cp .env.example .env   # puis renseigner les valeurs
```

Les secrets restent uniquement dans `.env` (ignoré par Git).

## Développement

Prérequis : [uv](https://docs.astral.sh/uv/). Les commandes ci-dessous sont celles exécutées par la CI à chaque push et PR (voir [docs/ci.md](docs/ci.md)).

```bash
uv sync --locked --group ner   # Python 3.12 et dépendances, avec spaCy pour le masquage des noms (échoue si uv.lock est périmé)
uv run ruff check     # lint
uv run ruff format --check   # vérifie le formatage
uv run pytest      # tests et couverture
```

Les tests Spark sont sautés sous Windows natif : ils tournent dans un job séparé de la CI et dans le conteneur Spark (voir [bigdata.md](docs/donnees/bigdata.md)).

## Outils locaux (Docker)

| Outil | Rôle | Démarrage | Procédure |
|---|---|---|---|
| GLPI 11 + MariaDB | Outil de ticketing, source SQL | `docker compose --env-file .env -f infra/glpi/docker-compose.yml up -d` | [glpi.md](docs/glpi.md) |
| Spark 4.1 | Traitement de l'historique Parquet | `docker compose -f infra/spark/docker-compose.yml run --rm extract` | [bigdata.md](docs/donnees/bigdata.md) |
| FreshRSS | Agrégateur de veille | `tools/freshrss/docker-compose.yml` | [veille](docs/veille/index.md) |
| Ollama | LLM local (secours de Groq, synthèse de veille) | installé sur le poste | [service-llm.md](docs/service-llm.md) |

## Documentation

Site de documentation (HTML accessible, publié par la CI) : <https://timdazayous.github.io/Projet_Simplon_FIN_ETUDES/>. Détails dans [docs/documentation.md](docs/documentation.md).

```bash
uv sync --group docs          # installe Zensical
uv run zensical serve        # site local sur http://127.0.0.1:8000
uv run zensical build --clean --strict  # build identique à celui de la CI
```

## Contraintes

- Zéro budget : outils gratuits ou open source.
- Pas de GPU : entraînement sur CPU, compatible runner GitHub Actions.
- RGPD : données pseudonymisées avant tout traitement et avant tout envoi à un service externe.

## Suivi

Les décisions, bugs et incidents sont consignés dans [JOURNAL.md](JOURNAL.md). Les comptes rendus de sprint sont dans [docs/sprints/](docs/sprints/).

Ce projet est développé avec l'assistance de Claude (Anthropic) : planification, relecture et code, sous la décision et la relecture du développeur.
