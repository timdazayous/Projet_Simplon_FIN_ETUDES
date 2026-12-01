# Source big data : historique de tickets en Parquet et Spark SQL

Cette page décrit la 5ᵉ source du projet, de type **big data** : un historique d'environ **500 000 tickets** (3 ans, de décembre 2023 à novembre 2026) stocké en Parquet partitionné et lu par PySpark dans Docker. Elle documente la génération, l'extraction (compétence C1), les requêtes Spark SQL et leurs optimisations (compétence C2). Le contexte d'ensemble est dans les [spécifications de l'extraction](specifications-extraction.md).

**Mesures : à lire d'abord.** Les mesures ont d'abord été prises sur un **petit volume de 20 000 tickets** pendant le développement, puis sur l'**historique complet de 500 000 tickets** le 30 novembre 2026, avec le développeur. Toutes ont été relevées sur son poste (Windows, 15 Go de RAM dont une grande partie déjà occupée, pas de GPU). Les deux colonnes sont gardées côte à côte : elles montrent ce que le volume change. Aucun chiffre n'est estimé.

**Période** : la génération couvre les 36 derniers mois pleins, **du 1ᵉʳ décembre 2023 au 30 novembre 2026**. Une première génération allait jusqu'au 31 décembre 2026, ce qui créait environ 16 700 tickets datés dans le futur. Elle a été refaite sur la bonne période (une minute). Des mois pourront être ajoutés au fil du temps.

## Décision sur le volume

Décision du développeur du 30 novembre 2026 : **environ 500 000 tickets**, soit 3 ans à environ 450 tickets par jour, ce qui correspond aux « centaines de tickets par jour » du commanditaire.

| Option | Raison du choix ou du rejet |
|---|---|
| **500 000 tickets (retenu)** | Assez gros pour que le partitionnement et la projection de colonnes aient un effet mesurable ; la génération reste faisable sur le poste |
| 100 000 tickets | Les optimisations seraient difficiles à mesurer : l'argument « big data » serait faible |
| 2 millions de tickets | Génération longue ; mémoire tendue avec la VM Docker (environ 4 Go) |

Le périmètre se limite aux **tickets**. Les alertes de supervision pourront être ajoutées plus tard par le même mécanisme (générateur d'alertes, dossier `alerts/` à côté de `tickets/`).

## Vue d'ensemble

| Étape | Fichier | Rôle |
|---|---|---|
| Génération par lots | `scripts/build_history.py`, `src/data/history.py` | Un mois à la fois, écrit aussitôt en Parquet |
| Service Spark | `infra/spark/docker-compose.yml` | Image `spark:4.1.1-java21-python3`, code et données montés en lecture seule |
| Extraction | `scripts/extract_bigdata.py`, `src/bigdata/extraction.py` | Lecture Spark, filtre de période, schéma commun |
| Requêtes Spark SQL | `sql/bigdata/*.sql`, `scripts/run_bigdata_queries.py` | Statistiques de tri |
| Mesures | `scripts/benchmark_bigdata.py`, `src/bigdata/benchmark.py` | Avant et après chaque optimisation |
| Tests | `tests/test_history.py`, `tests/test_bigdata.py`, `tests/test_bigdata_spark.py` | Génération, erreurs, requêtes |

Le code qui tourne dans le conteneur est dans `src/bigdata/` (bibliothèque standard et pyspark seulement), séparé de `src/data/` : l'image fournit Python 3.10 sans aucune dépendance du projet.

## Installation et commandes

Prérequis : Docker Desktop, et `uv` pour la génération. Depuis la racine du dépôt :

```bash
# 1. Génération de l'historique (dossier data/bigdata/, ignoré par Git)
uv sync --group bigdata
uv run --group bigdata python scripts/build_history.py --seed 42 --tickets 500000 \
    --start 2023-12-01 --end 2026-11-30
#    petit essai : --tickets 20000 --overwrite

# 2. Extraction vers data/raw/bigdata/ (schéma commun)
docker compose -f infra/spark/docker-compose.yml run --rm extract
#    une période : ... run --rm extract python3 scripts/extract_bigdata.py --since 2026-01-01 --until 2026-04-01

# 3. Requêtes Spark SQL : résultats (JSON) et plans (texte) dans data/raw/bigdata/
docker compose -f infra/spark/docker-compose.yml run --rm queries

# 4. Mesures avant / après
docker compose -f infra/spark/docker-compose.yml run --rm benchmark

# 5. Tests Spark (dans le conteneur ; la CI les exécute dans le job spark-tests)
docker compose -f infra/spark/docker-compose.yml run --rm --entrypoint sh extract -c \
  "pip install -q --user pytest && python3 -m pytest -o addopts= tests/test_bigdata_spark.py tests/test_bigdata.py"
```

`--since` est inclus, `--until` est exclu (dates UTC). La génération refuse d'écraser un historique existant sans `--overwrite`.

Codes de sortie de l'extraction : 0 réussite, 2 option invalide, 3 dossier absent ou aucune partition avec des données (ou aucune sur la période), 4 Spark ne démarre pas (Java ou pyspark absent, mémoire), 5 échec de Spark, 6 compteurs différents du rapport de génération.

### Versions épinglées

| Composant | Version | Remarque |
|---|---|---|
| Image Docker | `spark:4.1.1-java21-python3` | Celle du TP de formation (`Tuto_PySpark`) ; Spark 4.1.1, Java 21, Python 3.10 |
| `pyspark` (poste, groupe `bigdata`) | `==4.1.1` | Même version que l'image, vérifiée sur PyPI ; sert à écrire et tester le code en local |
| `py4j` | 0.10.9.9 | Livré avec Spark ; le compose pointe vers `py4j-0.10.9.9-src.zip` de l'image |
| `pyarrow` | `>=18` | Écriture du Parquet pendant la génération |

L'image ne contient pas le module `pyspark` installé par `pip` : le compose ajoute `/opt/spark/python` au `PYTHONPATH`, ce qui évite d'installer quoi que ce soit au démarrage.

### Mémoire et sécurité du conteneur

| Réglage | Valeur | Raison | Alternative écartée |
|---|---|---|---|
| `mem_limit` du conteneur | 3 Go | La VM Docker dispose d'environ 4 Go, et les conteneurs GLPI y tournent déjà | Pas de limite : Spark pourrait priver GLPI de mémoire |
| `spark.driver.memory` | 2 Go | Laisse 1 Go au système du conteneur (hors tas Java) | 1 Go : risque de manquer de mémoire sur 500 000 tickets avec les textes |
| `master` | `local[2]`, `cpus: 2` | Un seul processus, deux cœurs : poste sans GPU, autres programmes en cours | Cluster Spark : inutile sur une machine, plus lourd |
| `spark.sql.shuffle.partitions` | 8 | La valeur par défaut (200) crée 200 petites tâches pour quelques groupes | 200 (défaut) |
| `spark.sql.session.timeZone` | UTC | Les dates sont en UTC partout dans le projet | Fuseau du poste : résultats différents selon la machine |
| Montages | `src`, `scripts`, `sql`, `tests`, `data/bigdata` en **lecture seule** ; `data/raw/bigdata` inscriptible | Moindre privilège : l'extraction ne peut modifier ni le code ni l'historique | Montage de tout le dépôt en écriture |

## Génération par lots (`scripts/build_history.py`)

Le générateur du projet (`src/data/generator.py`) est appelé **mois par mois**. Chaque lot (environ 12 000 à 17 000 tickets) devient une table Arrow, est écrit dans `data/bigdata/tickets/month=AAAA-MM/part-0.parquet`, puis libéré avant le lot suivant : les 500 000 tickets ne sont **jamais** en mémoire en même temps.

- **Reproductible** : même graine et mêmes options donnent les mêmes lignes. Le rapport `history_report.json` contient l'empreinte SHA-256 de chaque mois ; le test `test_same_seed_gives_same_rows` la compare entre deux générations.
- **Une graine par mois** (dérivée de la graine générale et du mois) : sans cela, chaque mois répéterait exactement les mêmes tirages.
- **Volume par mois** proportionnel au nombre de jours, avec une croissance de **1 % par mois** (option `--growth`) : le volume n'est pas plat, donc la requête d'évolution mensuelle a quelque chose à montrer. Mesuré sur 500 000 tickets : 11 820 tickets en décembre 2023, 16 204 en novembre 2026 (de 11 279 à 16 578 selon les mois).
- **Identifiants** `GEN-H-0000001` à `GEN-H-0500000` : le préfixe `GEN-H` (historique) ne se confond pas avec `GEN-T` du corpus d'entraînement.
- **Aucun nom fictif en clair** : sujets et corps passent par la convention de balises de `src/data/tags.py` (`[NAME]`, `[COMPANY]`, `[EMAIL]`…), comme le corpus (Issue #54). Les clients sont identifiés par `C001` à `C060` seulement. Un test vérifie qu'aucun prénom ni nom du générateur ne subsiste et qu'aucun `@` n'apparaît.
- **Date de résolution synthétique** : le générateur n'en produit pas. Elle est tirée selon une loi log-normale dont la médiane dépend de la priorité (P1 : 2 h, P2 : 6 h, P3 : 24 h, P4 : 72 h) et du type (demande de service : × 1,5 ; information : × 0,5). 3 % des tickets restent ouverts. Ces délais sont **inventés** : la requête sur le délai médian sert à démontrer la technique, pas à décrire un vrai MSP.
- **Table de référence** `data/bigdata/clients/clients.parquet` : niveau de contrat (essential, standard, premium) et nombre de postes par client, tirés avec la graine. Elle sert à la requête avec jointure.

### Schéma de la table `tickets`

| Colonne | Type Parquet | Contenu |
|---|---|---|
| `id` | chaîne | `GEN-H-0000001`… unique sur tout l'historique |
| `created_at` | horodatage (µs, UTC) | Création |
| `resolved_at` | horodatage (µs, UTC), nul si ouvert | Résolution (synthétique) |
| `client_id` | chaîne | `C001`… `C060`, sans nom d'entreprise |
| `channel` | chaîne | Canal d'entrée de la taxonomie |
| `category`, `type`, `priority`, `team` | chaînes | Étiquettes de `config/taxonomy.yaml` |
| `status` | chaîne | `resolved` ou `open` |
| `priority_escalation` | booléen | Message client signalant une urgence |
| `subject`, `body` | chaînes | Texte français, balises de la convention |
| `month` | chaîne, **colonne de partition** | `AAAA-MM`, lue dans le nom du dossier, non stockée dans les fichiers |

### Choix de stockage

| Choix | Raison | Alternative écartée |
|---|---|---|
| **Parquet** | Colonnaire : une requête sur 3 colonnes ne lit que ces colonnes ; schéma typé ; format de référence de Spark | CSV : tout relire à chaque requête, pas de types (mesure ci-dessous) ; JSONL : idem, plus gros |
| **Partition par mois** (`month=AAAA-MM`) | Les statistiques de tri portent sur des périodes : un filtre sur le mois évite de lire les autres dossiers. 36 partitions : ni trop peu (aucun effet) ni trop (millions de petits fichiers) | Partition par jour (1 096 dossiers de 450 lignes : trop de petits fichiers) ; par catégorie (les requêtes filtrent par période, pas par catégorie) |
| **Compression ZSTD** | Meilleur taux mesuré, lecture rapide, prise en charge native par Spark 4 | Snappy (défaut de Spark : 60 % plus gros sur les mêmes données, voir ci-dessous) ; gzip (taux proche, décompression plus lente) ; aucune |
| **Groupes de lignes de 10 000** | Un fichier mensuel compte 1 à 2 groupes ; les statistiques min / max de chaque groupe permettent d'en ignorer un | Un seul groupe par fichier : le filtre poussé ne pourrait rien ignorer |
| **Lignes triées par date de création** | Les statistiques min / max de `created_at` deviennent sélectives | Ordre aléatoire : chaque groupe couvrirait tout le mois |

### Mesures de génération

| Mesure | Résultat sur 20 000 tickets | Sur 500 000 tickets |
|---|---|---|
| Durée de génération (36 mois) | 3,0 s, 3,2 s et 3,7 s sur trois exécutions (interne au script, hors démarrage de `uv`) | 59,8 s et 59,9 s sur deux exécutions (de 1,3 à 2 s par mois) ; 1 min 01 s avec le démarrage de `uv` |
| Taille totale, ZSTD | 1 377 593 octets | **22 647 286 octets (22,6 Mo)**, environ 45 octets par ticket |
| Taille par partition, ZSTD | 33 690 à 43 205 octets (473 à 670 tickets) | 513 541 à 749 246 octets (11 279 à 16 578 tickets) |
| Taille totale, Snappy | 2 212 637 octets | 46 148 843 octets (2 fois ZSTD), 63,3 s |
| Taille totale, gzip | 1 379 517 octets | 25 506 427 octets (13 % de plus que ZSTD), 70,9 s : plus lent pour un fichier plus gros |
| Taille totale, sans compression | 6 469 746 octets | 150 253 010 octets (6,6 fois ZSTD), 63,8 s |
| Mémoire du processus de génération (psutil, pic échantillonné après chaque mois) | environ 48 Mo | **112,9 Mo** : un mois à la fois, la mémoire ne suit pas le volume total |
| RAM libre du poste avant / après | 1,71 Go / 1,70 Go (aucune consommation notable) | 3,81 Go / 3,81 Go |
| Identifiants en double | 0 | 0 |

Lecture : à ces tailles, les textes très répétitifs (modèles de phrases du générateur) se compressent fortement ; le taux d'un vrai historique serait plus faible. Sur 500 000 tickets, ZSTD reste le meilleur compromis : le plus petit fichier et la génération la plus rapide.

## Extraction Spark (`scripts/extract_bigdata.py`)

Structure du script (C1) :

| Étape | Où | Détail |
|---|---|---|
| Lancement | `scripts/extract_bigdata.py` | Options `--input`, `--output`, `--since`, `--until` ; vérification de la période (`--until` après `--since`), sinon code 2 |
| Initialisation | `discover_partitions` | Liste les dossiers `month=AAAA-MM` **sans Spark** ; compte les partitions vides ; dossier absent ou sans donnée : code 3, avant tout coût Spark |
| Session Spark | `create_session` | `pyspark` ou Java absent, mémoire insuffisante : code 4 |
| Traitement | `run_sql("extract_common_schema")` | Filtre de période, colonnes du schéma commun ; comptage des lignes et des doublons d'identifiant |
| Gestion des erreurs | `run_extraction` | Toute erreur Spark est interceptée : le journal ne contient que **le nom de la classe d'exception** (jamais le message, qui pourrait citer des données), code 5 |
| Fin et sauvegarde | `_save_report` | Écriture Parquet dans `data/raw/bigdata/tickets/`, relecture pour compter les lignes écrites, rapport `extraction_report.json` (écrit même en cas d'échec) |

Le **schéma commun** reprend celui des autres sources : `id`, `source` (`bigdata`), `origin_id`, `created_at`, `resolved_at`, `channel`, `subject`, `body`, `language_source` (`fr`), `category`, `type`, `priority`, `team`, `label_origin` (`generator`), `client_id`, `status` et `month`. Les dates restent des horodatages Parquet en UTC (pas de conversion en texte : Parquet les type déjà). Le résultat est écrit en un seul fichier (`coalesce(1)`) : à ce volume, un fichier de quelques dizaines de Mo est plus simple à agréger que 36 fichiers.

### Compteurs et cohérence

Le rapport `extraction_report.json` ne contient que des compteurs :

| Compteur | Sens |
|---|---|
| `partitions_found`, `partitions_empty`, `partitions_in_period` | Dossiers trouvés, vides (comptés et ignorés), dans la période |
| `rows_read`, `rows_written`, `duplicate_ids` | Lignes après filtre, lignes relues dans le résultat, doublons d'identifiant |
| `expected_rows`, `consistent` | Nombre écrit par la génération (`history_report.json`) et égalité `rows_read == expected_rows == rows_written` sans doublon. Calculé seulement sans période : avec une période, aucune référence n'existe |
| `spark_seconds_*`, `duration_seconds` | Durées de démarrage, de lecture et d'écriture |

Un écart donne le code 6.

### Mesures d'extraction

| Mesure | Résultat sur 20 000 tickets | Sur 500 000 tickets |
|---|---|---|
| Partitions lues / trouvées | 36 / 36, 0 vide | 36 / 36, 0 vide |
| Lignes lues, écrites, doublons | 20 000, 20 000, 0 ; cohérent avec la génération | 500 000, 500 000, 0 ; cohérent avec la génération |
| Durée totale | 31,7 s, dont démarrage de Spark 11,0 s, lecture et comptages 7,3 s, écriture 5,4 s | 23,7 s, dont démarrage de Spark 6,5 s, lecture et comptages 5,2 s, écriture 7,8 s (25,2 s à la seconde exécution) |
| RAM libre du poste, minimum pendant l'extraction | 1,43 Go (départ : 1,82 Go) | 2,64 Go (départ : 3,81 Go) |
| RAM du conteneur | Limite de 3 Go, jamais atteinte (aucune erreur de mémoire) ; pic non relevé | Pic de **796 Mo** (`docker stats`, une mesure par seconde), loin de la limite de 3 Go |

À 20 000 tickets, la durée est dominée par le démarrage de Spark. À 500 000 tickets, elle reste du même ordre (les écarts de démarrage viennent de la charge du poste) : 25 fois plus de lignes ne coûtent que quelques secondes de lecture et d'écriture.

## Requêtes Spark SQL (`sql/bigdata/`)

Les requêtes sont des fichiers versionnés, exécutés par `spark.sql` (`run_sql`) avec des **paramètres nommés** (`:first_month`, `:since`…) : les valeurs voyagent séparément du texte SQL, aucune injection n'est possible (OWASP). Un test vérifie que chaque fichier n'utilise que des marqueurs nommés. Les historiques sont exposés sous les noms de vues `tickets` et `clients`.

| Fichier | Besoin du tri | Techniques |
|---|---|---|
| `monthly_volume.sql` | Charge par catégorie et par type, mois par mois | Agrégation, filtre de partition |
| `top_clients.sql` | Les 10 clients les plus demandeurs d'une période, avec la répartition des priorités | `SUM(CASE …)`, `ORDER BY … LIMIT` |
| `resolution_median.sql` | Délai de résolution médian par équipe et par priorité | `percentile_approx`, condition `resolved_at IS NOT NULL` |
| `load_by_contract.sql` | Charge par niveau de contrat (tickets par poste) | **Jointure** avec `clients`, indice `BROADCAST` |
| `monthly_trend.sql` | Évolution d'un mois à l'autre, par catégorie | **Fenêtre** `LAG … OVER (PARTITION BY category ORDER BY month)` |
| `extract_common_schema.sql` | Extraction (voir plus haut) | Projection, filtres de partition et de date |

### Choix de sélection, filtres, conditions et jointure

| Requête | Colonnes lues | Filtres et conditions | Choix | Alternative écartée |
|---|---|---|---|---|
| `monthly_volume` | `category`, `type`, `month` (3 sur 14) | `month BETWEEN :first_month AND :last_month` | Le filtre porte sur la colonne de partition : seuls les dossiers de la période sont lus | Filtrer sur `created_at` : n'élaguerait aucun dossier |
| `top_clients` | `client_id`, `priority`, `created_at` | Période : `month` (élagage) **et** `created_at` (précision à la seconde) | Les quatre priorités en colonnes par `SUM(CASE …)` : une seule passe | Quatre requêtes `COUNT` filtrées : quatre lectures |
| | | `ORDER BY tickets DESC, client_id` | Second critère de tri : résultat déterministe en cas d'égalité | Tri sur le seul nombre de tickets : ordre arbitraire des ex æquo |
| `resolution_median` | `team`, `priority`, `created_at`, `resolved_at` | `resolved_at IS NOT NULL` | Un ticket ouvert n'a pas de délai : il fausserait la médiane ; il reste compté dans les autres requêtes | Compter les ouverts avec un délai jusqu'à « maintenant » : mélange deux notions |
| | | `percentile_approx(…, 0.5)` | Médiane approchée (précision 10 000, soit une erreur relative de rang d'au plus 1/10 000) : mémoire bornée | `percentile` exact : trie toutes les valeurs de chaque groupe ; moyenne : écrasée par les très longs délais |
| `load_by_contract` | `client_id`, `month`, puis `contract`, `seats` | Jointure interne sur `client_id` | On agrège **d'abord** par client (60 lignes), puis on joint : la jointure ne porte plus sur 500 000 tickets. `INNER JOIN` suffisant : chaque ticket a un client connu | Joindre chaque ticket puis agréger : 500 000 jointures. `LEFT JOIN` : masquerait un client absent de la table au lieu de le révéler |
| `monthly_trend` | `category`, `month` | Aucun filtre hors période | Agrégation par (catégorie, mois) **avant** la fenêtre : `LAG` ne porte que sur quelques centaines de lignes. Le premier mois d'une catégorie vaut `NULL`, pas 0 | Fenêtre sur les tickets : trie 500 000 lignes pour rien ; remplacer `NULL` par 0 : fausse information |

### Plans d'exécution (`explain("formatted")`)

Commande : `docker compose -f infra/spark/docker-compose.yml run --rm queries` écrit un plan par requête dans `data/raw/bigdata/explain/`. **Plans relevés le 30 novembre 2026 sur l'historique de 20 000 tickets** (extraits de l'étape `Scan parquet`) :

*`monthly_volume`, historique entier : 3 colonnes lues sur 14, un filtre de partition (sans borne utile ici).*

```text
Output [3]: [category#5, type#6, month#13]
PartitionFilters: [isnotnull(month#13), (month#13 >= 0000-01), (month#13 <= 9999-12)]
ReadSchema: struct<category:string,type:string>
```

*`top_clients` pour juin 2026 (`--since 2026-06-01 --until 2026-07-01`) : élagage de la partition, filtres de date poussés dans Parquet, 3 colonnes lues.*

```text
PartitionFilters: [isnotnull(month#13), (month#13 >= 2026-06), (month#13 <= 2026-06)]
PushedFilters: [IsNotNull(created_at), GreaterThanOrEqual(created_at,2026-06-01 00:00:00.0), LessThan(created_at,2026-07-01 00:00:00.0)]
ReadSchema: struct<created_at:timestamp,client_id:string,priority:string>
```

*`resolution_median` : la condition `resolved_at IS NOT NULL` est aussi poussée.*

```text
PushedFilters: [IsNotNull(resolved_at)]
ReadSchema: struct<created_at:timestamp,resolved_at:timestamp,priority:string,team:string>
```

*`load_by_contract` : la petite table est diffusée à chaque tâche, les tickets ne sont pas mélangés.*

```text
BroadcastHashJoin Inner BuildRight
 :- HashAggregate  (agrégation par client)  <- Scan parquet : ReadSchema struct<client_id:string>
 +- BroadcastExchange <- Filter <- Scan parquet clients (client_id, contract, seats)
```

*`monthly_trend`* : l'étape `Window` est précédée d'un `Exchange` et d'un `Sort` sur l'agrégat par (catégorie, mois), pas sur les tickets ; le scan ne lit que `category` (le mois vient du nom du dossier).

### Résultats de référence (20 000 tickets)

Aperçu, pour vérifier que les requêtes répondent à leur besoin (valeurs de l'historique synthétique) :

| Requête | Résultat |
|---|---|
| `monthly_volume` | 1 296 lignes (36 mois, 12 catégories, 3 types) |
| `top_clients` | 10 lignes ; le premier client compte 365 tickets (P1 : 14, P2 : 71, P3 : 174, P4 : 106) |
| `resolution_median` | 22 lignes (équipe × priorité), médianes proches des médianes de génération (par exemple P1 : 1,7 à 2,1 h) |
| `load_by_contract` | 3 lignes : essential 7,49, standard 8,4 et premium 6,9 tickets par poste |
| `monthly_trend` | 432 lignes (12 catégories × 36 mois), premier mois à `NULL` |

Sur 500 000 tickets (30 novembre 2026), chaque requête dure entre **1,1 et 3,4 s** :

| Requête | Lignes | Durée | Aperçu |
|---|---|---|---|
| `monthly_volume` | 1 296 | 1,10 s | 36 mois × 12 catégories × 3 types |
| `top_clients` | 10 | 1,13 s | Le premier client (C019) compte 8 558 tickets (P1 : 446, P2 : 1 704, P3 : 3 987, P4 : 2 421) |
| `resolution_median` | 22 | 3,36 s | Médianes P1 de 1,9 à 2,0 h selon l'équipe |
| `load_by_contract` | 3 | 2,99 s | essential 189,6, premium 170,9 et standard 207,8 tickets par poste sur 3 ans |
| `monthly_trend` | 432 | 1,83 s | 12 catégories × 36 mois |

## Optimisations mesurées

`scripts/benchmark_bigdata.py` exécute chaque variante 3 fois et garde la **médiane** des durées (la première exécution, plus lente, est comprise). « Tâches » est le nombre de tâches Spark de la dernière exécution : il reflète le nombre de fichiers ou de blocs lus.

### Mesures sur 20 000 tickets

| Optimisation | Avant | Après | Constat |
|---|---|---|---|
| **Élagage des partitions** : `WHERE month = '2026-06'` contre `date_format(created_at,'yyyy-MM') = '2026-06'` (une fonction sur la colonne interdit l'élagage) | 1,38 s, 5 tâches | 0,35 s, 3 tâches | Gain mesurable : 4 fois plus rapide, le plan montre `PartitionFilters` sur `month` |
| **Projection** : 3 colonnes (`category`, `priority`, `client_id`) contre les 14 colonnes, vers un puits `noop` qui décode tout | 1,01 s (toutes) | 1,07 s (3 colonnes) | **Aucun gain visible** à ce volume : 20 000 lignes se lisent en quelques millisecondes, la durée est celle de Spark. Le plan montre bien `ReadSchema` à 3 colonnes |
| **Filtres poussés** : `spark.sql.parquet.filterPushdown` désactivé contre activé, requête sur une journée | 1,41 s | 1,44 s | **Aucun gain visible** à ce volume (fichiers de 500 lignes, un seul groupe de lignes) : le plan montre `PushedFilters` |
| **Parquet contre CSV**, extrait de 3 mois (1 834 lignes) : taille | 782 804 octets (CSV) | 122 896 octets (Parquet) | Parquet 6,4 fois plus petit |
| Parquet contre CSV : agrégat par catégorie | 0,56 s (CSV, médiane) | 0,60 s (Parquet) | Équivalent : trop peu de données pour distinguer |

RAM libre minimale pendant ce benchmark : **0,88 Go**, sous le seuil de 1 Go fixé pour les traitements lourds (d'autres programmes, dont deux autres agents de développement, occupaient le poste). Le benchmark est court (une minute environ) et n'a provoqué aucune erreur ; il n'a pas été relancé.

**À retenir honnêtement** : à 20 000 tickets, seul l'élagage des partitions donne un gain mesurable, parce qu'il évite d'ouvrir des fichiers. La projection et les filtres poussés agissent sur le volume décodé : leur effet n'apparaîtra que sur 500 000 tickets, d'où l'intérêt du volume décidé.

### Mesures sur 500 000 tickets (30 novembre 2026)

| Optimisation | Avant | Après | Constat |
|---|---|---|---|
| **Élagage des partitions** (un mois) | 1,03 s, 5 tâches | 0,26 s, 3 tâches | **4 fois plus rapide** : seul le dossier du mois est ouvert |
| **Projection** : 3 colonnes contre les 14 | 1,17 s | 0,67 s | **Gain visible : 1,7 fois plus rapide**, absent à 20 000 tickets. Les textes (`subject`, `body`) ne sont plus décodés |
| **Filtres poussés** : désactivés contre activés, une journée | 0,72 s | 0,68 s | **Gain faible** (environ 5 %) : un fichier mensuel ne compte que 2 groupes de 10 000 lignes, donc il y a peu à ignorer. Des groupes plus petits augmenteraient le gain, mais aussi les métadonnées : le choix est gardé |
| **Parquet contre CSV**, extrait de 3 mois (46 304 lignes) : taille | 19 790 246 octets (CSV) | 2 102 678 octets (Parquet) | **Parquet 9,4 fois plus petit** |
| Parquet contre CSV : agrégat par catégorie | 1,23 s (CSV) | 0,36 s (Parquet) | **3,4 fois plus rapide**, alors que c'était équivalent à 20 000 tickets |

RAM libre minimale pendant le benchmark : **2,62 Go**, au-dessus du seuil de 1 Go. Un garde-fou arrêtait les conteneurs Spark si la RAM libre passait sous 0,95 Go : il ne s'est pas déclenché.

**À retenir** : le volume de 500 000 tickets rend visibles les gains de la projection et du format Parquet, invisibles à 20 000. Celui des filtres poussés reste faible avec des fichiers mensuels de cette taille, et c'est dit tel quel.

### Résumé des optimisations

| Optimisation | Mécanisme | Où le voir |
|---|---|---|
| Élagage des partitions | Le filtre sur `month` limite les dossiers lus | `PartitionFilters` dans le plan |
| Projection de colonnes | Seules les colonnes utiles sont lues et décodées | `ReadSchema` dans le plan |
| Filtres poussés | Les conditions sur `created_at` et `resolved_at` sont évaluées par le lecteur Parquet, qui ignore les groupes de lignes hors plage (statistiques min / max) | `PushedFilters` dans le plan |
| Agrégation avant jointure et avant fenêtre | La jointure et la fenêtre portent sur des dizaines ou centaines de lignes | Plans de `load_by_contract` et `monthly_trend` |
| Diffusion de la petite table | `BroadcastHashJoin` : pas de mélange des tickets | Plan de `load_by_contract` |
| `shuffle.partitions = 8` | Moins de tâches vides | Configuration de la session |

## Tests

| Fichier | Contenu | Où il s'exécute |
|---|---|---|
| `tests/test_history.py` | Plan des mois, répartition exacte du total, partitions, schéma, unicité des identifiants, dates cohérentes, absence de nom en clair, déterminisme, refus d'écraser | Partout, CI comprise |
| `tests/test_bigdata.py` | Dossier absent, partition vide, période sans partition, Spark indisponible, échec Spark sans fuite de contenu, paramètres des requêtes | Partout, CI comprise (aucun Spark) |
| `tests/test_bigdata_spark.py` | 12 tickets écrits à la main : chaque requête, la période (jour `until` exclu), les plans, l'extraction et ses compteurs, le code 6 | Conteneur Spark **et** job `spark-tests` de la CI |

Les tests Spark tournent dans la CI, dans un job séparé `spark-tests` (Java 21 Temurin et `pyspark==4.1.1`, comme l'image `spark:4.1.1-java21-python3` ; voir `docs/ci.md`). Le job `lint-and-test` n'installe pas pyspark (environ 400 Mo) : le module y serait sauté avec `pytest.importorskip`. Les tests sont aussi sautés sous Windows natif (Spark y exige `winutils`) et tournent dans le conteneur (11 tests, environ 30 s).

Les valeurs attendues sont calculées à la main à partir du tableau `ROWS` du test (par exemple, médiane de `service_desk` P3 : délais de 4 h, 6 h et 7 h, donc 6 h).

## RGPD et sécurité

- Aucune donnée réelle : tout est généré, et les noms fictifs sont remplacés par des balises avant l'écriture.
- Aucun contenu de ticket dans les journaux ni les rapports : seulement des compteurs, des durées et des noms de classes d'exception.
- `data/bigdata/` et `data/raw/bigdata/` sont ignorés par Git ; l'historique est monté en lecture seule dans le conteneur.
- Paramètres SQL liés, jamais concaténés.
- Le benchmark crée une copie CSV temporaire d'un extrait de textes, supprimée à la fin de l'exécution.

## Limites

- Résolution et volumes **synthétiques** : les statistiques décrivent le générateur, pas un vrai MSP.
- Le texte des tickets est très répétitif (modèles de phrases) : les taux de compression sont meilleurs que sur de vrais textes.
- Pas de saisonnalité (week-ends, heures de bureau) : la création est uniforme sur le mois.
- Les alertes de supervision ne sont pas dans l'historique (extension possible par le même mécanisme).
