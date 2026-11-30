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

## Structure du dépôt

| Dossier | Contenu |
|---|---|
| `src/api/` | API REST (FastAPI) |
| `src/classifier/` | Classifieur entraîné dans le projet |
| `src/llm/` | Abstraction LLM (Groq / Ollama) |
| `src/data/` | Extraction, nettoyage, pseudonymisation |
| `tests/` | Tests pytest |
| `docs/` | Documentation destinée au jury |
| `data/` | Données locales (non versionnées dans Git) |
| `models/` | Modèles entraînés (non versionnés dans Git) |
| `scripts/` | Scripts utilitaires |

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

Les décisions, bugs et incidents sont consignés dans [JOURNAL.md](JOURNAL.md).
