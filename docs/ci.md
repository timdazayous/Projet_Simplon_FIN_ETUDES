# Intégration continue (CI)

## Objectif

À chaque modification du code, une chaîne automatique vérifie que le projet reste propre et que les tests passent. Elle détecte les erreurs avant la fusion d'une Pull Request (PR). Elle est volontairement minimale et grandira avec le projet (tests de données, entraînement, build de conteneurs).

## Outil choisi : GitHub Actions

- **Intégré au dépôt** : le dépôt est déjà sur GitHub, il n'y a rien à héberger ni à connecter.
- **Gratuit** pour un dépôt public, ce qui respecte la contrainte « zéro budget ».
- **Configuration versionnée** : le fichier `.github/workflows/ci.yml` vit dans le dépôt, relu comme du code.

**Alternative écartée** : GitLab CI. Elle obligerait à migrer le dépôt vers GitLab, sans gain pour ce projet.

## Déclencheurs

| Événement | Quand |
|---|---|
| `push` | À chaque envoi de commits sur la branche `main` |
| `pull_request` | À l'ouverture et à chaque mise à jour d'une PR |

## Étapes

Le workflow `ci.yml` exécute trois jobs indépendants sur une machine Ubuntu. Le job `lint-and-test` enchaîne :

1. **Checkout** : récupération du code.
2. **Installation de uv** : gestionnaire de dépendances Python du projet (action `astral-sh/setup-uv`, avec cache).
3. **`uv sync --locked --group ner`** : installation de Python 3.12 et des dépendances, à partir de `pyproject.toml` et `uv.lock`. L'option `--locked` fait échouer la chaîne si `uv.lock` n'est plus à jour, ce qui garantit que la CI teste exactement les versions verrouillées.
4. **`uv run ruff check`** : analyse statique (erreurs, imports, bugs probables).
5. **`uv run ruff format --check`** : vérifie le formatage sans modifier les fichiers.
6. **`uv run pytest`** : exécute tous les tests et mesure la couverture.

Si une étape échoue, les suivantes ne sont pas exécutées et la CI est rouge.

Le job `valider-compose-glpi` exécute `docker compose -f infra/glpi/docker-compose.yml config -q` avec des mots de passe factices passés par variables d'environnement. Il vérifie la syntaxe et l'interpolation du fichier sans démarrer de conteneur ni télécharger d'image : il dure quelques secondes (compétence C15, configuration d'environnement versionnée et validée).


Le job `build-api-image` construit l'image Docker de l'API (`docker build`, sans publication, Issue #102) puis vérifie que le processus ne tourne pas en root et que l'image ne contient ni `.env` ni `data/`. Il détecte un `Dockerfile` cassé avant la fusion (compétences C5 et C19). Voir [le conteneur de l'API](api/conteneur-monitoring.md).

Le job `spark-tests` exécute les 11 tests Spark (`tests/test_bigdata_spark.py` : requêtes Spark SQL et extraction, compétences C1 et C2) :

1. **`actions/setup-java@v5`** : Java 21, distribution `temurin`, comme l'image `spark:4.1.1-java21-python3` de la stack locale.
2. **`uv sync --locked --group bigdata`** : installe `pyspark==4.1.1` (version épinglée, identique à l'image) et ses dépendances. Le groupe `bigdata` est installé seul, sans `ner` : le job reste léger.
3. **`uv run pytest tests/test_bigdata_spark.py -o addopts= -rs -v`** : `-o addopts=` retire la couverture (inutile ici), `-v` liste chaque test et `-rs` affiche la raison de tout test sauté. Le journal doit se terminer par `11 passed` et ne contenir aucune ligne `SKIPPED`.

Mesures sur la PR #70 (GitHub Actions, `ubuntu-latest`) :

| Job | Durée |
|---|---|
| `lint-and-test` | 25 s |
| `spark-tests` | 40 s (installation des dépendances 16 s, tests 16 s) |
| `valider-compose-glpi` | 4 s |

Les jobs s'exécutent en parallèle : la CI dure donc environ 40 s, pas la somme. Le cache uv (`enable-cache`, clé fondée sur `uv.lock`) était déjà présent lors de cette mesure ; il ne contient que de petits fichiers (environ 2,6 Ko) : les roues de pyspark sont retéléchargées à chaque exécution (16 s).

**Choix : un job séparé.** `lint-and-test` reste rapide (25 s) et ne télécharge pas pyspark ; une panne de Spark ou de Java est isolée dans son propre job, lisible directement dans la liste des vérifications de la PR.

**Alternative écartée : un conteneur Spark en CI** (`docker compose` de `infra/spark/`). Il tirerait l'image Spark (plusieurs centaines de Mo) et monterait la stack pour 11 tests qui tournent en 16 s avec Java installé par `setup-java`.

**Filtre `paths` écarté.** Un job conditionné par `paths` n'est pas exécuté sur une PR de documentation ; s'il devenait une vérification obligatoire de la protection de branche, la PR resterait bloquée en attente. Le job coûte 40 s et tourne en parallèle : l'économie ne justifie pas ce risque ni la complexité.

## Sécurité de la chaîne

Le workflow déclare `permissions: contents: read` : le jeton GitHub de la CI ne peut que lire le code (principe du moindre privilège, bonne pratique de sécurité de la chaîne d'approvisionnement).

## Exécuter les mêmes commandes en local

```bash
uv sync --locked --group ner
uv run ruff check
uv run ruff format --check
uv run pytest
```

Pour corriger automatiquement le formatage : `uv run ruff format`. Pour corriger les erreurs de lint corrigeables : `uv run ruff check --fix`.

## Lire un échec

1. Sur la PR, cliquer sur **Details** à côté de la vérification `CI` en échec (ou ouvrir l'onglet **Actions**).
2. Repérer l'étape marquée en rouge et la déplier.
3. Lire le message : `ruff check` indique fichier, ligne et règle ; `ruff format --check` liste les fichiers à reformater ; `pytest` affiche le test en échec et l'assertion.
4. Reproduire en local avec la commande correspondante, corriger, puis pousser un nouveau commit : la CI se relance.

## Tester la chaîne

Pour vérifier que la CI détecte bien les problèmes, introduire volontairement une erreur (par exemple un `assert False` dans `tests/test_smoke.py`) dans une branche jetable et constater que la CI passe au rouge.
