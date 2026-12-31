# API de données : socle, comptes et authentification

Cette page décrit le **socle de l'API de données** (Issue #86, compétence C5 du bloc E1) : l'application FastAPI, l'accès à la base, les comptes, l'authentification par jetons JWT et le durcissement. Les endpoints de données (Issue #87) s'appuient sur ce socle et sont décrits dans trois pages :

- [Spécifications de l'API de données](specifications.md) : chaque endpoint, ses filtres, ses rôles et ses codes de réponse ;
- [Requêtes SQL et performances](requetes.md) : les requêtes, les index et les plans d'exécution mesurés ;
- [Accès direct à la base](acces-base.md) : lire la base avec le rôle `triage_readonly`.
- [Conteneur et supervision](conteneur-monitoring.md) : l'API dans Docker et sa surveillance par Uptime Kuma.

La description OpenAPI complète est publiée avec le site : [openapi.json](openapi.json) (elle est aussi servie par l'API elle-même, sur `/docs`).

**Périmètre** : l'API est en **lecture seule** pour les données métier (décision du 1ᵉʳ décembre 2026) ; leurs écritures viendront avec le classifieur (bloc E3) et l'application (bloc E4). Les **comptes** font exception depuis le 15 décembre 2026 : un administrateur les crée, les modifie et les désactive par l'API (Issue #114, [spécifications](specifications.md#administration-des-comptes)). Aucune inscription publique.

## Lancer l'API

Prérequis : la base PostgreSQL démarrée, le schéma à jour (les migrations sont jouées par `init_database.py`, voir [le modèle de données](../donnees/modele-donnees.md#migrations)) et le fichier `.env` rempli (voir ci-dessous).

```text
uv run python scripts/init_database.py
uv run python scripts/create_demo_users.py
uv run uvicorn src.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

1. La première commande joue les migrations qui manquent. Sur une base déjà remplie, elle ne touche pas aux données.
2. La deuxième crée les comptes de démonstration et **affiche une seule fois** leurs mots de passe, générés au hasard : les noter tout de suite. Ils ne sont écrits nulle part.
3. La troisième démarre l'API. La documentation interactive est sur `http://127.0.0.1:8000/docs` (OpenAPI : `/openapi.json`).

Pour créer un compte réel sans passer par l'API (en particulier **le premier administrateur**, à l'installation), sans écho du mot de passe :

```text
uv run python scripts/create_user.py --email prenom.nom@msp.example --name "Prénom Nom" --role technicien --team service_desk
uv run python scripts/create_user.py --email contact@client.example --name "Contact" --role client --client-id 12
```

Le mot de passe est demandé deux fois, **jamais passé en argument** (il resterait dans l'historique du terminal). L'option `--generate` en fabrique un et l'affiche une seule fois.

## Variables d'environnement

Toute la configuration passe par l'environnement (fichier `.env`, ignoré par Git ; modèle dans `.env.example`). L'API ne démarre pas si la clé de signature manque ou fait moins de 32 caractères.

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| `API_SECRET_KEY` | Clé qui signe les jetons (HS256), 32 caractères minimum. Générer : `uv run python -c "import secrets; print(secrets.token_urlsafe(48))"`. La perdre ou la changer déconnecte tout le monde, sans perte de données | Aucune (obligatoire) |
| `API_ACCESS_TOKEN_MINUTES` | Durée de vie du jeton d'accès | 15 |
| `API_REFRESH_TOKEN_DAYS` | Durée de vie du jeton de rafraîchissement | 7 |
| `API_CORS_ORIGIN` | Seule origine autorisée à appeler l'API depuis un navigateur (le front). Jamais `*` | `http://localhost:5173` |
| `API_LOGIN_RATE_LIMIT` | Tentatives de connexion, et de changement de mot de passe, par adresse IP | `5/minute` |
| `API_DOCS_ENABLED` | `false` en production : masque `/docs` et `/openapi.json` | `true` |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` | Adresse de la base | `127.0.0.1`, `5433` |
| `POSTGRES_APP_PASSWORD` | Mot de passe du rôle `triage_app`, avec lequel l'API se connecte (jamais le propriétaire ni le compte administrateur) | Aucune (obligatoire) |
| `DB_ENCRYPTION_KEY` | Clé AES-256 (64 caractères hexadécimaux) qui déchiffre l'identité des demandeurs, **la même que pour l'import**. Facultative : sans elle, seule la route d'identité répond 503 | Aucune |

En cas de valeur invalide, le message d'erreur **ne recopie pas la valeur** (une clé trop courte ne finit pas dans un journal).

## Comptes et rôles

Les comptes sont dans la table `utilisateur`. Il y a quatre rôles. Le rôle `client` sert de **démonstration d'OWASP API1** : un compte client ne voit que les données de son entreprise.

| Rôle | Rattachement | Tickets | Identités des demandeurs |
|---|---|---|---|
| `client` | Une entreprise (obligatoire) | Ceux de **son** entreprise seulement | Non |
| `technicien` | Une équipe (facultatif) | Tous | Non |
| `responsable` | Aucun | Tous | Oui, chaque lecture est journalisée |
| `administrateur` | Aucun | Tous | Oui, chaque lecture est journalisée |

Ces règles sont garanties **par la base** (contraintes `CHECK` de la migration 004), pas seulement par le code : une entreprise est obligatoire pour un client et interdite pour les autres, une équipe n'est permise qu'à un technicien.

Seul l'`administrateur` gère les comptes (`/api/v1/admin/utilisateurs`). Il reste toujours **au moins un administrateur actif** : le dernier ne peut ni se désactiver ni changer de rôle.

### Dépendances réutilisables

Le fichier `src/api/deps.py` fournit les trois briques que chaque route de données emploie (Issue #87) :

| Dépendance | Rôle |
|---|---|
| `get_current_user` | Qui appelle ? Vérifie le jeton d'accès, puis **relit le compte en base à chaque requête** : désactivation, rôle et entreprise s'appliquent tout de suite, sans attendre l'expiration du jeton. Refuse (`403`) tant que le mot de passe provisoire n'est pas changé |
| `require_roles(...)` | Exige un des rôles listés (sinon `403`) |
| `get_client_scope` et `restrict_to_client` | Pour un compte client, ajoutent `WHERE id_client = <son entreprise>` à la requête. Le filtre vient du **compte authentifié**, jamais d'un paramètre de l'appelant |

## Authentification

Le flux reprend le TP `Securite_JWT` (ateliers 3 à 5).

1. `POST /api/v1/auth/token` : formulaire OAuth2 (`username` = courriel professionnel, `password`). La réponse contient un **jeton d'accès** (JWT signé HS256, 15 minutes) et un **jeton de rafraîchissement** (JWT, 7 jours, à usage unique).
2. Chaque requête protégée envoie `Authorization: Bearer <jeton d'accès>`.
3. Quand le jeton d'accès expire : `POST /api/v1/auth/refresh` avec le jeton de rafraîchissement. On reçoit une **nouvelle paire** et l'ancien jeton de rafraîchissement est marqué « utilisé » (**rotation**).
4. Si un jeton de rafraîchissement **déjà utilisé** revient, c'est qu'il a fuité (le voleur et la victime ne peuvent pas être distingués) : **toute la session est révoquée**, y compris le jeton le plus récent. La personne doit se reconnecter.
5. `POST /api/v1/auth/logout` révoque la session du jeton présenté.

Les jetons de rafraîchissement vivent **en base** (table `jeton_rafraichissement`) : seule l'**empreinte SHA-256** de leur identifiant est stockée, jamais le jeton. Une fuite de la table ne donne donc aucun jeton utilisable, et le rôle de lecture seule n'a aucun accès à cette table.

### Mot de passe provisoire

Un compte créé par l'API reçoit un mot de passe tiré au hasard (128 bits), **renvoyé une seule fois** à l'administrateur ; la base n'en garde que le haché Argon2id. La colonne `utilisateur.doit_changer_mot_de_passe` reste vraie tant que la personne ne l'a pas changé :

- la connexion réussit et la réponse porte `"doit_changer_mot_de_passe": true` ;
- **toute route protégée** répond `403`, `/auth/me` compris ;
- le **renouvellement du jeton** répond `403` ;
- seule `POST /api/v1/auth/mot-de-passe` est ouverte (la déconnexion reste possible).

Le contrôle est fait dans la dépendance commune à toutes les routes protégées, à partir de la base et non d'une information inscrite dans le jeton. Un test parcourt **toutes** les routes de l'OpenAPI : une route ajoutée plus tard est vérifiée sans rien modifier. Après le changement, toutes les sessions sont révoquées et la personne se reconnecte.

Les comptes créés avant la migration 007, ou par les scripts, ne sont pas concernés.

## Les endpoints du socle

Les 20 endpoints de données (tickets, clients, référentiels, statistiques, identité d'un demandeur) sont listés dans [les spécifications](specifications.md). Ceux du socle :

| Méthode et chemin | Accès | Rôle | Réponses |
|---|---|---|---|
| `GET /api/v1/health` | Public | État de l'API et de la base, sans donnée | 200, 503 si la base est injoignable |
| `POST /api/v1/auth/token` | Public, limité par IP | Se connecter | 200, 401, 422, 429 |
| `POST /api/v1/auth/refresh` | Jeton de rafraîchissement | Renouveler la paire de jetons | 200, 401, 403 |
| `POST /api/v1/auth/logout` | Jeton de rafraîchissement | Révoquer la session | 204, 401 |
| `GET /api/v1/auth/me` | Jeton d'accès | Compte connecté (sans le haché du mot de passe) | 200, 401, 403 |
| `POST /api/v1/auth/mot-de-passe` | Jeton d'accès, limité par IP | Changer son mot de passe | 204, 401, 422, 429 |

Les règles d'authentification sont décrites dans la description de l'API (`/docs`), les codes de réponse sont documentés sur chaque endpoint, et le bouton « Authorize » de `/docs` utilise le formulaire OAuth2. Toutes les routes sont sous le préfixe versionné `/api/v1`.

## Durcissement (OWASP API Security Top 10, 2023)

| Risque | Mesure dans le socle | Où le voir |
|---|---|---|
| **API1** autorisation au niveau de l'objet | Un compte client est limité à son entreprise par le filtre `restrict_to_client`, tiré du compte et non d'un paramètre. Un ticket, un client ou une statistique d'une autre entreprise répond **404**, identique à un objet absent | `src/api/deps.py`, tests `test_client_b_gets_404_on_a_ticket_of_company_a`, `test_client_b_gets_404_on_company_a`, `test_client_gets_404_for_statistics_of_another_company` |
| **API2** authentification défaillante | Argon2id ; jeton signé avec liste d'algorithmes **fixée** (`alg: none` et HS512 refusés) ; jeton d'accès court ; rotation et détection de réutilisation ; compte désactivé refusé tout de suite ; même réponse et durée comparable pour un compte inconnu, un mauvais mot de passe et un compte désactivé (le haché « leurre » est vérifié quand le compte n'existe pas) | `src/api/security.py`, `src/api/sessions.py`, tests de refus |
| **API3** exposition de propriétés | Les réponses sont décrites par des modèles qui **listent** les champs autorisés : ni haché, ni pseudonyme, ni valeur chiffrée, ni clé de corrélation n'en font partie (testé sur toutes les routes, pour chaque rôle) | `src/api/schemas.py`, `src/api/data_schemas.py`, test `test_no_response_contains_a_forbidden_field_or_value`. Pour les comptes, les corps de requête **refusent tout champ non prévu** (affectation de masse : `actif`, `mot_de_passe_hache`, `id_utilisateur` donnent `422`), et aucune réponse ne contient de haché (`test_refused_updates_422_change_nothing`, `test_no_response_exposes_a_password_or_hash`) |
| **API4** consommation de ressources | 5 tentatives par minute et par adresse IP sur `/auth/token` (`429` avec `Retry-After`) ; mot de passe de plus de 256 caractères refusé sans calcul Argon2 ; tailles de corps bornées ; **listes paginées à 100 éléments au plus** (`page_size` > 100 ramené à 100 et signalé par l'en-tête `X-Page-Size-Adjusted`), page ≤ 10 000, **période des statistiques ≤ 1 100 jours** (réglable : `STATS_MAX_PERIOD_DAYS`), regroupement par client coupé à 100 lignes | `test_login_rate_limit`, `test_a_page_never_exceeds_100_items`, `test_statistics_validate_period_and_grouping` |
| **API5** autorisation au niveau de la fonction | `require_roles(...)` : un rôle insuffisant reçoit `403`. L'identité d'un demandeur est réservée aux rôles responsable et administrateur ; chaque lecture est inscrite dans `journal_acces_identite`. L'administration des comptes est réservée à l'administrateur ; chaque action est inscrite dans `journal_administration` | `test_other_roles_403_and_nothing_changes`, `test_required_role`, `test_other_roles_cannot_read_identities_and_leave_no_trace`, `test_manager_and_admin_read_identity_and_each_read_is_logged` |
| **API8** mauvaise configuration | CORS limité à une origine et aux méthodes `GET`, `POST`, `PATCH` ; en-têtes de sécurité (`X-Content-Type-Options`, `X-Frame-Options`, `Cache-Control: no-store`, CSP stricte hors `/docs`, HSTS) ; erreurs `422` sans recopier les valeurs reçues (un mot de passe ne revient pas) ; `/docs` désactivable | `src/api/main.py`, tests dédiés |
| **API9** inventaire | Un préfixe de version, un OpenAPI généré **et publié** avec la documentation (`docs/api/openapi.json`, à jour grâce à un test), des pages de spécification | Cette page, `tests/test_openapi_export.py` |

**Journaux** : aucun mot de passe, jeton, courriel ni texte de ticket. Un échec de connexion écrit seulement l'adresse IP (pour repérer une attaque). SQLAlchemy est configuré avec `hide_parameters=True` : une requête en erreur n'affiche pas ses paramètres. Une réutilisation de jeton écrit l'identifiant de session et de compte, jamais le jeton. Un changement de mot de passe refusé écrit seulement l'identifiant du compte.

## Choix et alternatives écartées

| Choix | Raison | Alternative écartée |
|---|---|---|
| **JWT** (jeton d'accès court + jeton de rafraîchissement) | Standard, vu en formation, sans état côté lecture ; le front pourra s'en servir | **Clé d'API** : une clé statique ne s'éteint pas seule et ne distingue pas les personnes ; adaptée à des échanges entre machines, pas à des comptes nominatifs avec rôles |
| **HS256** (clé partagée) | Une seule application signe et vérifie : une clé secrète suffit | **RS256** (clé publique et privée) : utile quand plusieurs services doivent vérifier sans pouvoir signer, ce qui n'est pas le cas ; on verrait en plus les clés à gérer |
| **SQLAlchemy 2.0 (ORM)** pour lire la base | Requêtes paramétrées (pas d'injection), code lisible, le filtre client s'ajoute à une requête en une ligne | **SQL écrit à la main** : plus long et plus sujet aux erreurs de filtrage ; **ORM qui crée les tables** : deux sources de vérité pour le schéma |
| Schéma créé par les **scripts SQL**, classes ORM qui le **décrivent** | Une seule source de vérité, déjà documentée (Merise) ; un test compare classes et base | `create_all` de SQLAlchemy ; Alembic (outil de plus, fichiers générés) |
| **Argon2id** (`pwdlib`) | Choix acté du projet, résistant aux attaques par GPU, paramètres sûrs par défaut | bcrypt (utilisé dans le TP) : correct mais plus ancien |
| Jetons de rafraîchissement **en base** | Survivent à un redémarrage, partagés entre processus | État en mémoire : perdu au redémarrage ; Redis : un service de plus |
| **Pas d'inscription publique** | Ensemble de comptes restreint, créés par un administrateur | Inscription libre : surface d'attaque inutile |
| **Désactiver**, jamais supprimer (pas de `DELETE`) | Les décisions et les actions journalisées restent rattachées à leur auteur ; la désactivation coupe l'accès tout de suite et la purge anonymise un an après (RGPD) | `DELETE` : casse la traçabilité (les clés étrangères l'interdisent d'ailleurs) ou efface l'historique en cascade |
| **Verrouillage des administrateurs actifs** (`SELECT ... FOR NO KEY UPDATE`) avant de modifier ou désactiver un compte | Deux demandes simultanées ne peuvent pas retirer les deux derniers administrateurs : la seconde attend et relit (testé avec deux sessions en parallèle) | Compter sans verrou : les deux demandes voient « 2 » et passent toutes les deux ; niveau d'isolation `SERIALIZABLE` : impose de rejouer les transactions en échec |
| Mot de passe provisoire contrôlé **en base** à chaque requête | S'applique à toutes les routes et à tous les jetons déjà émis | Information écrite dans le jeton : restante jusqu'à son expiration après le changement |
| Journal d'administration avec les **noms** des champs seulement | Dit qui a fait quoi sans recopier de donnée personnelle ni de secret ; une contrainte `CHECK` l'impose | Anciennes et nouvelles valeurs : plus précis pour un audit, mais recopie courriels et noms dans une seconde table à purger |
| Réponse **identique** pour compte inconnu, mauvais mot de passe et compte désactivé | Ne pas révéler quels comptes existent | Messages distincts : plus clairs pour l'utilisateur, mais ils permettent de lister les comptes |

## Limites connues

- **Limitation de débit en mémoire**, par processus : avec plusieurs processus, chacun compte ses essais. Pour la pré-production (un seul processus), c'est suffisant ; une limite partagée (Redis) serait une évolution.
- **Adresse IP derrière un proxy** : l'API lit l'adresse de l'appelant direct. Derrière un reverse proxy, cette adresse serait celle du proxy et la limite s'appliquerait à tout le monde ; il faudra lire l'en-tête `X-Forwarded-For` d'un proxy de confiance (point à traiter avec l'hébergeur, décision encore ouverte).
- **HTTPS** : l'API ne chiffre pas elle-même le trafic. L'en-tête HSTS n'a d'effet que derrière HTTPS ; en local, le trafic reste sur la machine.
- **Pas de verrouillage de compte** après des échecs répétés : la limite par IP freine le brute-force, mais un attaquant qui change d'adresse n'est pas bloqué. Une évolution possible, à peser contre le risque de bloquer un vrai utilisateur.
- **Écritures** : limitées aux comptes et à l'authentification (les routes de données répondent 405 à toute autre méthode que `GET`). Pas de protection CSRF spécifique : les jetons sont dans l'en-tête, pas dans un cookie.
- **Pas de réactivation** d'un compte désactivé, ni de réinitialisation par l'administrateur d'un mot de passe oublié : hors du périmètre de l'Issue #114. Le courriel d'un compte désactivé reste pris jusqu'à son anonymisation.
- **Après un changement de mot de passe**, un jeton d'accès déjà émis reste valable jusqu'à son expiration (15 minutes au plus) ; les jetons de rafraîchissement, eux, sont révoqués.
- **Clé de déchiffrement** : l'identité d'un demandeur exige `DB_ENCRYPTION_KEY` dans l'environnement de l'API ; sans elle, cette seule route répond 503. En pré-production, la clé suivra la même règle que les autres secrets (variables de l'hébergeur).
- **Pas de limite de débit sur les routes de données** : seule la connexion est limitée par adresse IP. La pagination et les périodes bornées plafonnent le coût de chaque requête ; une limite par compte reste une évolution possible.

## Tests

Les tests de l'API sont dans `tests/test_api.py` (socle, refus compris), `tests/test_api_admin.py` (administration des comptes et mot de passe provisoire), `tests/test_api_data.py` (endpoints de données : réponses sur un petit jeu fictif aux chiffres connus, filtres, pagination, refus pour chaque rôle non autorisé, 404 entre deux entreprises, identité journalisée, aucune donnée interdite dans les réponses), `tests/test_api_models.py` (classes ORM et tables), `tests/test_openapi_export.py` (le `openapi.json` publié est à jour) et `tests/test_migrations.py` (migrations). Ils ont besoin d'un serveur PostgreSQL de test jetable, comme décrit dans [le modèle de données](../donnees/modele-donnees.md#tests) ; en CI, le job `postgres-tests` les lance. Les clés, mots de passe et comptes de test sont créés en mémoire.

Cas couverts (socle) : sans jeton, jeton expiré, jeton falsifié, mauvais algorithme (`none` et HS512), jeton de rafraîchissement utilisé comme jeton d'accès (et l'inverse), jeton de rafraîchissement réutilisé, déconnexion, compte désactivé, compte anonymisé, limitation de débit, CORS, en-têtes de sécurité, absence de mot de passe et de courriel dans les journaux et dans les erreurs `422`, rôle exigé, filtre client, configuration invalide.
