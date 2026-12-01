# Import des données agrégées dans PostgreSQL

Ce document décrit comment charger le jeu de données agrégé dans la base PostgreSQL de l'application, avec le script `scripts/import_aggregated.py` (Issue #82, compétence C4). Il se suit dans l'ordre sur un poste neuf. Le modèle de la base est décrit dans [le modèle de données](docs/donnees/modele-donnees.md), l'agrégation dans [la page de l'agrégation](docs/donnees/agregation.md).

## En bref

| Question | Réponse |
|---|---|
| Que fait le script ? | Lit `data/processed/aggregated/tickets.parquet` et `products.parquet`, puis remplit les référentiels, les clients, les demandeurs et les tickets |
| Avec quel compte ? | `triage_app` (lecture et écriture), jamais le compte administrateur |
| Peut-on le relancer ? | Oui : aucun doublon (clé `reference_origine`, unique en base depuis la migration 003), un import interrompu reprend où il s'est arrêté |
| Peut-on l'essayer sans risque ? | Oui : `--dry-run` exécute tout puis annule |
| Que contient le rapport ? | Des compteurs, la durée et la mémoire au plus haut. Jamais de texte de ticket ni d'identité |

## Ce qui est importé, et ce qui ne l'est pas

| Donnée | Importée ? | Raison |
|---|---|---|
| Historique big data (379 317 tickets), générateur (1 906 tickets et 1 500 alertes), GLPI (300 tickets) : environ 383 000 lignes | Oui | Ce sont les tickets « du MSP » : ils ont une date et un client |
| Jeux publics (8 930 tickets) | **Non** | Sans date ni client, ils restent un corpus d'entraînement en fichiers (décision du 1ᵉʳ décembre 2026) |
| Produits, versions, avis du CERT-FR, problèmes connus de Windows (767 lignes de référentiel) | Oui | Référentiels du modèle |
| Clients et demandeurs | Oui, **fictifs** | Voir « Clients fictifs » et « Identités fictives chiffrées » |

## Prérequis

- [uv](https://docs.astral.sh/uv/), Docker avec Compose, Python 3.12 (installé par uv) ;
- `uv sync` : installe les dépendances, dont `cryptography` (AES-GCM), `psycopg2-binary` (PostgreSQL), `pyarrow` et `psutil` (mesure de la mémoire), qui sont dans le groupe `dev`, installé par défaut ;
- la base démarrée, le schéma créé et la taxonomie chargée, **dans cet ordre** :

```text
docker compose --env-file .env -f infra/postgres/docker-compose.yml up -d
uv run python scripts/init_database.py
uv run python scripts/load_taxonomy.py
```

Sur une base **déjà créée** avant les migrations 003 et 004, relancer `init_database.py` suffit : il ne joue que les migrations manquantes, sans toucher aux données (voir [Migrations](docs/donnees/modele-donnees.md#migrations)). La migration 003 refuse de s'appliquer s'il existe des références en double.

- le jeu agrégé, produit par `uv run python scripts/aggregate.py` (environ 8 minutes). Un agrégat produit avant l'Issue #82 n'a pas les colonnes `client_ref`, `status` et `resolved_at` : le script le refuse (code de sortie 5) et demande de relancer l'agrégation.

## Variables d'environnement

Elles sont lues dans `.env` (ignoré par Git). Voir `.env.example`.

| Variable | Rôle |
|---|---|
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` | Adresse et nom de la base |
| `POSTGRES_APP_PASSWORD` | Mot de passe du rôle `triage_app` |
| `PSEUDONYMIZATION_KEY` | Clé du HMAC qui fabrique les pseudonymes des demandeurs (la même que pour l'extraction de GLPI) |
| `DB_ENCRYPTION_KEY` | Clé AES-256 qui chiffre les identités, **64 caractères hexadécimaux** |

Pour fabriquer `DB_ENCRYPTION_KEY`, une seule fois :

```text
uv run python -c "import secrets; print(secrets.token_hex(32))"
```

Copier le résultat dans `.env` et le sauvegarder dans le gestionnaire de mots de passe. **Perdre cette clé rend les identités chiffrées illisibles** ; la changer après un import oblige à tout recharger (voir « Remise à zéro »).

## Commandes

Depuis la racine du dépôt :

```text
uv run python scripts/import_aggregated.py --dry-run --limit 5000
uv run python scripts/import_aggregated.py
uv run python scripts/show_encrypted_identity.py
```

1. Un essai sur 5 000 tickets : tout est exécuté puis annulé, la base ne change pas.
2. L'import complet.
3. La preuve : une identité fictive vue chiffrée en base, puis déchiffrée par l'application.

| Option | Effet |
|---|---|
| `--dry-run` | Exécute toutes les requêtes dans une seule transaction, puis l'annule. Les compteurs sont exacts. Seuls les compteurs d'identifiants générés avancent |
| `--limit N` | Ne traite que les N premiers tickets importables |
| `--input-dir` | Dossier de l'agrégat (par défaut `data/processed/aggregated`) |
| `--env-file` | Fichier d'environnement (par défaut `.env`) |
| `--seed` | Graine des clients fictifs (42, la même que le générateur : ne pas la changer) |
| `--report` | Écrit le rapport (compteurs) en JSON |

Codes de sortie : 0 réussi, 2 configuration invalide (clé absente), 3 base injoignable, 4 erreur SQL (seul le code est affiché, jamais la valeur fautive), 5 fichier d'entrée absent ou périmé, 6 un autre import est en cours (verrou consultatif PostgreSQL).

## Ordre des opérations

| Étape | Tables | Transaction |
|---|---|---|
| 1. Référentiels | `produit`, `version_produit`, `avis_securite`, `probleme_connu`, `probleme_version` | Une, validée avant les tickets |
| 2. Clients | `client` | Même transaction |
| 3. Demandeurs | `demandeur`, `identite_demandeur` | Même transaction |
| 4. Tickets, par lots de 20 000 | `ticket`, `evenement`, `ticket_produit` | Une transaction **par lot** |

Un import interrompu à l'étape 4 laisse un nombre entier de lots. Le relancer reprend après le dernier lot validé : les références déjà en base sont comptées sous `deja_presents` et ignorées.

## Correspondances

### Clients fictifs

Les 60 clients sont fabriqués par `build_clients` de `src/data/fictive.py` avec la graine 42, comme le générateur, l'historique et l'injection dans GLPI. **`C001` est la première entreprise du tirage, `C060` la dernière** ; le ticket porte `C007`, la base porte la raison sociale. Les entités GLPI portent le nom de l'entreprise : le script les retrouve par ce nom. Les autres informations viennent de :

| Colonne | Origine |
|---|---|
| `raison_sociale` | Nom fictif du générateur (ex. « Pharmacie Fournilune ») |
| `secteur` | Déduit du type d'entreprise du nom (Santé, Commerce, Services...), table `SECTOR_BY_KIND` de `src/db/importer.py` |
| `date_souscription` | Date tirée au hasard (graine fixe) entre le 1ᵉʳ janvier 2015 et le 30 novembre 2023, avant le début de l'historique |
| `code_contrat` | Niveau de l'historique (`clients_table`) : essentiel, standard ou premium |

### Statuts

| Source | Statut d'origine | Statut en base | Dates |
|---|---|---|---|
| GLPI | 1 Nouveau | `nouveau` | |
| GLPI | 2 Attribué, 3 Planifié | `en_cours` | |
| GLPI | 4 En attente | `en_attente` | |
| GLPI | 5 Résolu | `resolu` | `date_resolution` = `resolved_at` si elle existe |
| GLPI | 6 Clos | `clos` | `date_resolution` et `date_cloture` |
| Historique | `open` | `en_cours` | |
| Historique | `resolved` | `clos` | `date_resolution` et `date_cloture` = `resolved_at` |
| Générateur (tickets et alertes) | aucun | `nouveau` | |

Un ticket historique résolu est classé `clos` plutôt que `resolu` : la source ne distingue pas les deux, et la [purge RGPD](docs/donnees/modele-donnees.md) ne compte que les tickets clos. Une date de résolution antérieure à l'ouverture est ignorée (comptée). Les statuts GLPI actuels sont tous « Nouveau » : les autres lignes de la table sont prêtes pour les prochaines extractions.

### Tickets, événements, échéance

- Un ticket de la base = une ligne de l'agrégat. `reference_origine` = l'identifiant de l'agrégat (`GLPI-301`, `GEN-T-000005`, `GEN-H-0000001`...).
- Chaque ticket reçoit **un premier événement** daté de l'ouverture : `message_client` avec le corps du texte, ou `alerte` pour une alerte (`nature = alerte` aussi sur le ticket). `evenement_original` reste **vide** : l'agrégat ne contient que des textes masqués, l'original n'est jamais stocké.
- **Échéance** = date d'ouverture + délai de résolution du SLA du contrat du client pour la priorité du ticket (`config/contracts.yaml`). Heures calendaires, sans tenir compte des heures de couverture : simplification assumée. Sans priorité, pas d'échéance.
- Un code d'étiquette ou un canal inconnu de la base devient vide et est compté (`categorie_inconnu_vide`...). Un ticket sans client connu est écarté et compté (`ecarte_client_inconnu`).
- `ticket_produit` : les produits cités dans le texte, sans doublon, limités aux produits du référentiel.
- Les alertes n'ont pas de demandeur. Les champs propres aux alertes (`outil_supervision`, `gravite_origine`, `etat_alerte`, `cle_correlation`) restent vides : l'agrégat ne les porte pas.

### Référentiels

| Table | Source | Remarque |
|---|---|---|
| `produit`, `version_produit` | endoflife.date | La fin de support de l'agrégat va dans `fin_support_securite` ; `fin_support_actif` reste vide (l'agrégat ne distingue pas les deux) |
| `avis_securite` | CERT-FR | Un avis qui vise plusieurs produits n'est qu'une ligne |
| `probleme_connu` | Microsoft Learn | |
| `probleme_version` | Libellé de la version de Windows | « Windows 11, version 24H2 » est relié à `11-24h2` et à ses éditions (`11-24h2-e`, `11-24h2-w`...). Un libellé qui ne correspond à aucune version est compté (`probleme_version_non_relie`) |
| `cve`, `avis_cve`, `avis_version` | | **Non remplies** : l'agrégat ne porte ni les CVE ni les versions visées par un avis |

## Identités fictives chiffrées

Chaque client reçoit ses six employés fictifs (`src/data/fictive.py` : courriels en `.test`, téléphones des plages réservées à la fiction, noms inventés). Pour chacun :

| Donnée | Traitement | Où |
|---|---|---|
| Pseudonyme | HMAC-SHA256 à clé (`PSEUDONYMIZATION_KEY`) du courriel en minuscules | `demandeur.pseudonyme`, en clair |
| Nom, prénom, courriel, téléphone | **AES-256-GCM**, clé `DB_ENCRYPTION_KEY`, nonce aléatoire de 12 octets stocké avec le chiffré | `identite_demandeur`, colonnes `BYTEA`, **table séparée** |

Un ticket est rattaché à un demandeur de son client de façon **déterministe** (empreinte SHA-256 de l'identifiant du ticket modulo le nombre de demandeurs) : relancer l'import donne le même rattachement. Ces identités sont **fictives et reconnaissables** : le domaine `.test` est réservé par la norme RFC 2606 et ne se résout jamais.

Le chiffrement est dans `src/db/crypto.py`. Le texte chiffré est lié à son emplacement par des « données associées » (colonne et pseudonyme) : recopier un chiffré dans une autre ligne fait échouer le déchiffrement. Le rôle `triage_readonly` n'a aucun accès à `identite_demandeur`.

## Choix et alternatives écartées

| Question | Choix | Alternative écartée |
|---|---|---|
| Insertion en masse | `COPY` par lots de 20 000 lignes (CSV en mémoire) | `execute_values` (INSERT multiples) : 25 % plus lent sur 60 000 lignes, voir les mesures. `COPY` ne renvoie pas les identifiants générés : on les relit par référence (une requête par lot) |
| Où chiffrer | Dans l'application (AES-GCM, bibliothèque `cryptography`) | `pgcrypto` dans PostgreSQL : la clé et le texte en clair passeraient dans les requêtes SQL, donc dans les journaux du serveur |
| Mode de chiffrement | AES-GCM : confidentialité et intégrité (une valeur modifiée est refusée) | AES-CBC : sans authentification, une altération passe inaperçue |
| Rejouabilité | Clé `reference_origine`, références déjà en base lues une fois en mémoire (environ 40 Mo pour 383 000) | `ON CONFLICT DO NOTHING` seul : `COPY` ne sait pas le faire, il faut une table temporaire, et le lot neuf est plus lent (2,7 s contre 2,1 s pour 100 000 lignes, [mesures](docs/donnees/modele-donnees.md#migrations)). La contrainte `UNIQUE (reference_origine)` (migration 003, Issue #84) reste le filet de sécurité de la base ; un verrou consultatif empêche en plus deux imports simultanés |
| Table temporaire de transit | Aucune | Le rôle `triage_app` n'a pas le droit `TEMP` (la base n'est ouverte à personne d'autre que `CONNECT`) |
| Jeux publics | Hors base, corpus d'entraînement en fichiers | Les importer avec une date et un client inventés : cela falsifierait les statistiques |

## Mesures

Mesurées le 1ᵉʳ décembre 2026 sur le poste de développement, PostgreSQL 18.6 en Docker (512 Mo), sur **60 000 tickets** (les 300 de GLPI, les 3 406 du générateur et 56 294 de l'historique) dans une base de test jetable :

| Méthode | Durée | Mémoire du script au plus haut |
|---|---|---|
| `COPY` (retenue) | 8,5 s (environ 7 000 tickets par seconde) | 151 Mo |
| `execute_values`, pages de 1 000 | 11,3 s (environ 5 300 tickets par seconde) | 155 Mo |
| Rejeu (tout est déjà en base) | 1,2 s | |

La durée comprend les référentiels, les clients, les demandeurs et le chiffrement des 360 identités. La mémoire est plate : seuls un lot de 20 000 lignes et l'ensemble des références existantes sont en mémoire. ### Import complet

Mesuré le 1ᵉʳ décembre 2026 sur la base `triage` du poste (conteneur `triage-postgres`, 512 Mo), lancé par le développeur après l'agrégation avec les champs `client_ref`, `status` et `resolved_at` :

| Étape | Durée | Mémoire du script au plus haut |
|---|---|---|
| Essai à blanc, `--dry-run --limit 5000` | 1,0 s | 181 Mo |
| Import complet, 383 023 tickets | 41,4 s (environ 9 250 tickets par seconde) | 312 Mo |

| Table | Lignes importées |
|---|---|
| `ticket` et `evenement` | 383 023 chacune (379 317 de l'historique, 3 406 du générateur, 300 de GLPI) |
| `ticket_produit` | 17 213 |
| `produit`, `version_produit` | 23 et 524 |
| `avis_securite` | 226 (237 lignes dans l'agrégat : un avis qui touche deux produits y figure deux fois) |
| `probleme_connu`, `probleme_version` | 6 et 14 (l'agrégat ne garde que les problèmes encore ouverts : 6 sur les 17 lus) |
| `client`, `demandeur`, `identite_demandeur` | 60, 360, 360 (identités fictives, chiffrées) |

Le débit est meilleur que sur l'échantillon, car le coût fixe (référentiels, clients, chiffrement des identités) est réparti sur plus de lignes. Les 8 930 tickets des jeux publics ne sont pas importés (décision du 1ᵉʳ décembre 2026 : ils restent un corpus d'entraînement).

La preuve du chiffrement (`scripts/show_encrypted_identity.py`) affiche, pour un demandeur fictif, les octets chiffrés lus en base puis les valeurs déchiffrées par l'application avec la clé de `.env`.

## Remise à zéro

Pour réimporter depuis le début (par exemple après un changement de `DB_ENCRYPTION_KEY`), avec le compte **administrateur** du conteneur. Attention : `CASCADE` vide aussi les tables qui référencent celles-ci (prédictions, décisions...), ce qui ne pose pas de problème tant que l'application n'a pas écrit de données.

```text
TRUNCATE ticket_produit, evenement_original, evenement, ticket, identite_demandeur, demandeur,
  client, probleme_version, probleme_connu, avis_securite, version_produit, produit
  RESTART IDENTITY CASCADE;
```

La taxonomie (`categorie`, `priorite`, `equipe`, contrats, SLA) n'est pas touchée. Pour tout supprimer, y compris la base : voir « Pour repartir de zéro » dans [le modèle de données](docs/donnees/modele-donnees.md).

## Tests

```text
uv run pytest tests/test_import.py -o addopts=
```

Les tests de chiffrement et de correspondance tournent partout. Ceux qui touchent la base sont **sautés** sans serveur de test jetable (variables `TEST_POSTGRES_*`, voir `tests/conftest.py` ; ne jamais les pointer vers la base qui porte les vraies données). Ils couvrent : import d'un petit jeu (statuts, dates, échéance, jeux publics absents), rejeu sans doublon, `--dry-run` sans effet, `--limit`, lot en échec qui ne laisse rien, chiffrement et déchiffrement (mauvaise clé, mauvais contexte, valeur modifiée), rôle de lecture seule refusé sur les identités, rapport sans texte. En CI, le job `postgres-tests` les exécute.
