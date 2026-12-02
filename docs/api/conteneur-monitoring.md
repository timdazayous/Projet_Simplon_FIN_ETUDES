# Conteneurisation de l'API et supervision avec Uptime Kuma

Cette page décrit comment l'API de données tourne dans un conteneur Docker et comment sa disponibilité est surveillée par Uptime Kuma (Issue #102, compétence C5 du bloc E1 ; elle prépare le build de conteneurs de C19 et le monitoring applicatif de C20). Elle suit le plan demandé par le template du rapport E1 : construction et lancement, variables, sondes et seuils, limites.

**En deux phrases** : l'API et Uptime Kuma sont deux services ajoutés au `docker-compose.yml` de PostgreSQL, sur le même réseau Docker. La base n'est ni modifiée ni redémarrée par ce lancement.

## Vue d'ensemble

| Élément | Image | Port sur le poste | Rôle |
|---|---|---|---|
| `db` (existant) | `postgres:18.6` | `127.0.0.1:5433` | Base de données, inchangée |
| `api` | `triage-api:local`, construite depuis le `Dockerfile` | `127.0.0.1:8000` | API de données (FastAPI) |
| `uptime-kuma` | `louislam/uptime-kuma:2.5.12-slim` | `127.0.0.1:3001` | Supervision : sondes HTTP et TCP |

Dans le réseau Docker, les services se trouvent par leur nom : l'API joint la base sur `db:5432`, Uptime Kuma joint l'API sur `api:8000`. Les ports publiés sur le poste sont liés à `127.0.0.1` : rien n'est joignable depuis le réseau local.

## Construire et lancer

Prérequis : Docker, la base démarrée et initialisée (voir [le modèle de données](../donnees/modele-donnees.md#migrations)), et le fichier `.env` rempli (modèle : `.env.example`). Depuis la racine du dépôt :

```text
docker compose --env-file .env -f infra/postgres/docker-compose.yml up -d --build api uptime-kuma
```

1. `--env-file .env` : Compose y lit les valeurs à injecter (les mots de passe ne sont jamais écrits dans le fichier compose).
2. `up -d api uptime-kuma` : ne démarre que ces deux services. Le service `db` n'est pas recréé tant que sa définition ne change pas, et les données restent dans le volume `pg_data`.
3. `--build` construit l'image de l'API à partir du `Dockerfile` à la racine.

Vérifications :

```text
docker compose --env-file .env -f infra/postgres/docker-compose.yml ps
curl http://127.0.0.1:8000/api/v1/health
```

La colonne d'état doit afficher `healthy` pour `db`, `api` et `uptime-kuma`. La réponse de santé est `{"status":"ok","database":"ok"}`. La documentation interactive est sur `http://127.0.0.1:8000/docs`.

Pour arrêter l'API et la supervision sans toucher à la base : `docker compose --env-file .env -f infra/postgres/docker-compose.yml stop api uptime-kuma`.

## L'image de l'API

| Choix | Raison | Alternative écartée |
|---|---|---|
| `python:3.12.15-slim-bookworm`, tag précis (publié le 2026-10-21) | Même version de Python que le projet (3.12), image réduite, reproductible : un tag comme `3.12` change sans prévenir. La 3.12.16 (2026-11-24) est trop récente selon la règle des deux semaines | `python:3.12-slim` (tag mouvant) ; **Alpine** : sa bibliothèque C différente (musl) oblige à compiler certains paquets (`psycopg2`, `argon2`) et alourdit la construction |
| Construction en **deux étapes** (*multi-stage*) | Les dépendances sont installées dans la première étape ; l'image finale ne contient ni `uv` ni outils de construction (367 Mo mesurés) | Une seule étape : plus simple, mais l'image embarque des outils inutiles |
| `uv sync --frozen --no-dev` | Les versions de `uv.lock` exactement (mêmes versions que les tests), sans pytest ni ruff. Les fichiers de dépendances sont copiés avant le code : tant qu'ils ne changent pas, Docker réutilise la couche | `pip install -r requirements.txt` : un second fichier de versions à maintenir |
| `uv` copié depuis `ghcr.io/astral-sh/uv:0.13.9` (publié le 2026-11-17) | Même outil qu'en développement, tag précis | `latest` : version non reproductible |
| **Utilisateur non root** (`app`, identifiant 10001) | Une faille dans l'API ne donne pas les droits root dans le conteneur (OWASP, moindre privilège) | Laisser root, par défaut dans l'image |
| **Aucun secret dans l'image** | Elle pourrait être partagée ou publiée plus tard. Tout vient de variables d'environnement au démarrage | `COPY .env` : les secrets resteraient dans les couches de l'image |
| `.dockerignore` | Exclut `.env`, `data/`, `media/`, `referentiel/`, `.git`, `docs/`, `tests/`… du contexte de construction : plus rapide, et ce qui n'est pas envoyé ne peut pas fuiter | Dépendre du seul `COPY` ciblé |
| Un seul processus `uvicorn` | La limitation de débit de la connexion est en mémoire, par processus (voir [les limites de l'API](index.md#limites-connues)) | `gunicorn` avec plusieurs travailleurs : chacun compterait ses propres essais |

L'image ne contient que `src/`, `config/` et `sql/` (le code, la taxonomie et les contrats, les scripts du schéma). Elle n'est **pas publiée** sur un registre : le projet n'en a pas besoin à ce stade.

Contrôles faits sur l'image construite :

```text
docker run --rm triage-api:local id
docker run --rm --entrypoint sh triage-api:local -c "ls -a /app"
```

Le premier affiche `uid=10001(app)` (pas `root`). Le second liste `.venv`, `config`, `sql`, `src` : ni `.env`, ni `data`. La CI refait ces deux contrôles à chaque PR.

## Variables d'environnement du conteneur

Le service `api` ne reçoit **que** les variables dont l'API a besoin, lues dans le `.env` passé à `--env-file`. Il ne reçoit pas `POSTGRES_PASSWORD` (compte administrateur de la base) ni les mots de passe des autres rôles : c'est le principe du moindre privilège. **Alternative écartée** : `env_file: ../../.env`, qui aurait copié tout le fichier dans le conteneur.

| Variable | Valeur dans le conteneur | Origine |
|---|---|---|
| `POSTGRES_HOST` | `db` (nom du service) | Fixée par le compose : le `127.0.0.1` du `.env` désignerait le conteneur lui-même |
| `POSTGRES_PORT` | `5432` (port interne de la base) | Fixée par le compose : `5433` n'existe que sur le poste |
| `POSTGRES_DB`, `POSTGRES_APP_PASSWORD` | Base et mot de passe du rôle `triage_app` | `.env` (obligatoires) |
| `API_SECRET_KEY` | Clé de signature des jetons | `.env` (obligatoire) |
| `DB_ENCRYPTION_KEY` | Clé de déchiffrement des identités des demandeurs | `.env` (obligatoire dans le compose, facultative pour l'API seule) |
| `API_CORS_ORIGIN`, `API_ACCESS_TOKEN_MINUTES`, `API_REFRESH_TOKEN_DAYS`, `API_LOGIN_RATE_LIMIT`, `API_DOCS_ENABLED`, `STATS_MAX_PERIOD_DAYS` | Réglages de l'API | `.env`, valeur par défaut sinon |
| `API_PORT`, `UPTIME_KUMA_PORT` | Ports publiés sur `127.0.0.1` (8000 et 3001 par défaut) | `.env`, facultatives |

Le détail de chaque réglage de l'API est dans [le socle de l'API](index.md#variables-denvironnement). Si une variable obligatoire manque, `docker compose` s'arrête avec un message qui nomme la variable, sans afficher de valeur.

## La sonde de santé du conteneur

Docker interroge `/api/v1/health` toutes les 30 secondes, depuis l'intérieur du conteneur, avec Python (l'image ne contient pas `curl`). L'état `healthy` exige que l'API **et la base** répondent : la route renvoie 503 si la base est injoignable, et Docker passe alors le conteneur en `unhealthy`. Après un démarrage, Docker laisse 15 secondes avant de compter les échecs. Cette sonde est interne et ne remplace pas la supervision d'Uptime Kuma, qui interroge le service par le réseau, comme le ferait un client.

## Uptime Kuma : choix

| Choix | Raison | Alternative écartée |
|---|---|---|
| **Uptime Kuma** | Vu en formation (`uptime_kuma_init`), interface simple, gratuit, sondes HTTP et TCP sans code | Prometheus + Grafana seuls : plus complets mais plus lourds pour une simple question « le service répond-il ? » ; ils viennent ensuite (voir les limites) |
| Tag `2.5.12-slim` (publié le 2026-11-17) | Tag précis, publié depuis plus de deux semaines (la 2.5.13 date du 2026-12-01 : trop récente). Variante `slim` : sans navigateur intégré, inutile pour des sondes HTTP et TCP | Branche 1.x (utilisée en formation) : ancienne branche ; `latest` : non reproductible ; variante `rootless` : l'écriture dans le volume demande des réglages de droits en plus |
| `UPTIME_KUMA_DB_TYPE=sqlite` | Base interne dans le volume `uptime_kuma_data` : aucun service de base supplémentaire | MariaDB : un conteneur de plus pour quelques sondes |
| Port `127.0.0.1:3001` | L'interface d'administration ne doit pas être visible du réseau | `3001:3001` (formation) : exposé à toutes les interfaces |
| Pas de montage de `/var/run/docker.sock` | Un accès à ce fichier équivaut à un accès root à l'hôte ; les sondes réseau n'en ont pas besoin | Surveillance des conteneurs par le socket Docker |

## Configurer les sondes pas à pas

1. Ouvrir `http://127.0.0.1:3001`. Au premier démarrage, Uptime Kuma demande de créer un compte administrateur : choisir un identifiant et un mot de passe longs et uniques, et les noter dans le gestionnaire de mots de passe (comme les autres secrets du projet).
2. Cliquer sur **Ajouter une sonde** (*Add New Monitor*).
3. Première sonde, l'API :

    | Champ | Valeur |
    |---|---|
    | Type de sonde (*Monitor Type*) | HTTP(s) |
    | Nom (*Friendly Name*) | `API de données : santé` |
    | URL | `http://api:8000/api/v1/health` |
    | Intervalle (*Heartbeat Interval*) | 60 (secondes) |
    | Tentatives (*Retries*) | 2 |
    | Intervalle entre tentatives (*Heartbeat Retry Interval*) | 60 (secondes) |
    | Codes d'état acceptés (*Accepted Status Codes*) | 200-299 |

    Cliquer sur **Enregistrer** (*Save*). L'URL utilise le nom de service `api`, pas `127.0.0.1` : Uptime Kuma est dans un conteneur, et `127.0.0.1` y désigne ce conteneur.

4. Deuxième sonde, la base :

    | Champ | Valeur |
    |---|---|
    | Type de sonde | TCP Port |
    | Nom | `PostgreSQL : port ouvert` |
    | Nom d'hôte (*Hostname*) | `db` |
    | Port | 5432 (port interne de la base, pas 5433) |
    | Intervalle | 60 (secondes) |
    | Tentatives | 2 |

    Cette sonde vérifie que le port répond, pas que la base accepte les requêtes (c'est le rôle de `/api/v1/health`, qui exécute un `SELECT 1`).

5. Les deux sondes affichent **En service** (*Up*) en vert après la première vérification.

**Seuils.** Les vérifications ont lieu toutes les 60 secondes. Avec 2 tentatives, la première et la deuxième défaillance consécutives mettent la sonde en attente (*Pending*), la troisième la passe en panne (*Down*) : l'alerte est déclenchée **après 3 échecs de suite**, soit environ 2 à 3 minutes après la panne. Un échec isolé (redémarrage rapide, pic de charge) ne déclenche donc rien. **Vérifié le 2 décembre 2026** par un test de panne sur le poste (`docker stop triage-api`) : deux vérifications en attente (orange), puis « Hors ligne » au troisième échec (message `connect EHOSTUNREACH`), et retour « En ligne » (200 OK) à la première vérification après `docker start triage-api`. Un seuil plus court donnerait des fausses alertes, un seuil plus long retarderait la détection d'une vraie panne.

**Notifications.** Pour être prévenu hors de l'interface, ajouter un canal dans **Paramètres, Notifications** (courriel, Discord, etc.) et l'associer aux deux sondes. Le projet n'en configure pas à ce stade : le canal d'alerte réel sera choisi avec le monitoring de production (E5).

## Test de panne (preuve pour C5)

1. Vérifier que les deux sondes sont **En service**, puis faire une capture de la liste des sondes.
2. Arrêter l'API : `docker stop triage-api`.
3. Attendre 3 minutes environ : la sonde `API de données : santé` passe en attente, puis **En panne**. La sonde PostgreSQL reste **En service** (la base n'est pas concernée). Faire une capture.
4. Redémarrer l'API : `docker start triage-api`. Après une à deux minutes (démarrage et première vérification), la sonde repasse **En service**. Faire une capture.

Le journal des événements d'Uptime Kuma conserve les dates de la panne et du retour : il sert de trace de l'incident simulé.

## Limites

- **Surveillance externe seulement** : Uptime Kuma répond à la question « le service répond-il ? », pas à « pourquoi est-il lent ? ». Il ne mesure ni le temps de réponse par route, ni les erreurs par endpoint, ni la mémoire. Ces métriques viendront avec **Prometheus et Grafana** (monitoring du modèle en E3, monitoring de production et seuils d'alerte en E5), qui reprendront aussi les alertes.
- **Un seul point de surveillance, sur le même poste** : si Docker s'arrête, la supervision s'arrête avec lui. En pré-production, la sonde devra tourner ailleurs que sur le service surveillé.
- **Pas de HTTPS** : le trafic reste sur le poste. HTTPS dépendra de l'hébergeur de pré-production (décision ouverte).
- **Données d'Uptime Kuma** dans le volume `uptime_kuma_data` : compte administrateur et historique. Elles ne sont pas sauvegardées automatiquement ; leur perte oblige à recréer le compte et les deux sondes (procédure ci-dessus).
- **`/docs` actif par défaut** : en pré-production, mettre `API_DOCS_ENABLED=false`.
- **Image non publiée** : la construction est vérifiée par la CI (job `build-api-image`, sans publication). Le déploiement par la CD viendra avec le POC en pré-production (C19).
- **Mémoire** : l'API est plafonnée à 384 Mo et Uptime Kuma à 512 Mo, pour ménager le poste de développement.
