# Agrégation des sources en un jeu de données brutes unique

**Issue** : #71 · **Compétence** : C3 (agréger, nettoyer et homogénéiser des données de plusieurs sources) · **Date** : 30 novembre 2026, mise à jour le 25 décembre 2026

Cette page décrit le script qui rassemble les sources du projet en **un seul jeu de données brutes**, nettoyé et homogénéisé. Ce jeu alimentera la base de données (C4) et l'API de données (C5). Il n'est **pas** le corpus d'entraînement : celui-ci est produit par `scripts/assemble_corpus.py`, avec son propre découpage et ses propres règles de sélection (voir [Corpus](corpus.md)). La spécification de départ est dans les [spécifications de l'extraction](specifications-extraction.md), section « Agrégation ».

## Résumé

- Passage complet du 1er décembre 2026 : **513 139 enregistrements lus, 391 953 gardés**, en moins de 5 minutes, avec les cinq types de sources.
- Un script, `scripts/aggregate.py`, lit les sept fichiers de tickets et d'alertes et les trois fichiers de référentiel de produits, puis écrit deux tables Parquet : `tickets.parquet` et `products.parquet`.
- Une source absente est **signalée et comptée**, sans arrêter le traitement. L'option `--require-all` exige les cinq types de sources de la spécification.
- Une source dont l'extraction a échoué est **traitée comme absente** (voir « Source en échec » plus bas).
- Chaque écart est **compté par motif** dans `aggregation_report.json` : entrées écartées, formats corrigés, étiquettes vidées, éléments masqués.
- Le masquage des données personnelles est **rejoué sur tous les textes** avant l'écriture. Aucun texte de ticket n'apparaît dans les journaux ni dans le rapport.
- Les produits cités dans les tickets sont reconnus, puis rattachés à leur fin de support, aux avis récents du CERT-FR et aux problèmes connus de Windows.
- Les 47 tests (`tests/test_aggregate.py`) utilisent des fixtures écrites à la main.

## Entrées et sorties

Les entrées sont dans `data/raw/` (ignoré par Git). Le script ne modifie jamais ses entrées.

| Ensemble | Source (type) | Fichier | Rôle dans l'agrégat |
|---|---|---|---|
| Tickets et alertes | GLPI (base de données) | `glpi/tickets.jsonl` | Tickets, priorité 1 |
| Tickets et alertes | Jeux publics traduits (fichier) | `public/customer_support_fr.jsonl`, `public/it_support_fr.jsonl`, `public/support_urgency_fr.jsonl` | Tickets, priorité 2 |
| Tickets et alertes | Générateur (extra, jamais exigé) | `synthetic_tickets.jsonl`, `synthetic_alerts.jsonl` | Tickets puis alertes, priorité 3 |
| Tickets et alertes | Historique big data (Parquet, Spark) | `bigdata/tickets/` (sortie de `scripts/extract_bigdata.py`) | Tickets, priorité 4 |
| Référentiel des produits | endoflife.date (API) | `eol/products.jsonl` | Versions et fins de support |
| Référentiel des produits | CERT-FR (API) | `certfr/avis.jsonl` | Avis de sécurité récents |
| Référentiel des produits | Problèmes connus de Windows (scraping) | `windows_known_issues/issues.jsonl` | Problèmes ouverts |

Sorties, dans `data/processed/aggregated/` (ignoré par Git) :

| Fichier | Contenu |
|---|---|
| `tickets.parquet` | Un enregistrement par ticket ou alerte, au schéma commun (voir plus bas) |
| `products.parquet` | Le référentiel : une ligne par version de produit (`eol`), par avis du CERT-FR rattaché à un produit suivi (`advisory`) et par problème connu non résolu (`known_issue`) |
| `aggregation_report.json` | Rapport d'exécution : compteurs par source et par motif (aucun texte) |

## Dépendances et installation

| Dépendance | Rôle | Installation |
|---|---|---|
| `pyarrow` | Lecture de l'historique Parquet et écriture des deux tables | Groupe `dev` de `uv`, présent par défaut (aussi dans les groupes `data` et `bigdata`) |
| `pyyaml` | Taxonomie et alias de produits | Dépendance principale |
| `spacy` et `fr-core-news-sm` | Masquage des noms absents du système source (#59) | `uv sync --group ner`. Sans ce groupe, utiliser `--names rules` (rappel plus bas, voir [Masquage des noms](masquage-noms.md)) |

Aucune clé n'est nécessaire : l'agrégat ne contient aucun pseudonyme (voir « RGPD »). Le script ne lit pas `.env`.

## Commandes

```bash
uv sync --group ner                       # une fois, pour le masquage des noms
uv run python scripts/aggregate.py        # sources présentes, signale les absentes
uv run python scripts/aggregate.py --require-all
uv run python scripts/aggregate.py --limit 1000 --names rules   # essai rapide
```

| Option | Rôle |
|---|---|
| `--data-dir DOSSIER` | Dossier qui contient `raw/` (par défaut `data/` à la racine du dépôt) |
| `--output DOSSIER` | Dossier de sortie (par défaut `data/processed/aggregated`) |
| `--require-all` | Échoue (code 4, rien n'est écrit) si l'un des cinq types de sources manque : fichier, API, base de données, scraping, big data |
| `--limit N` | Lit au plus N enregistrements par source de tickets (essai) |
| `--names full\|rules` | `full` : règles, prénoms et modèle spaCy ; `rules` : sans le modèle (rappel plus bas) |
| `--as-of AAAA-MM-JJ` | Date de référence des tickets sans date (aujourd'hui par défaut) |

Codes de sortie :

| Code | Signification |
|---|---|
| 0 | Réussite, toutes les sources présentes |
| 1 | Terminé, mais au moins un fichier d'entrée est absent ou en échec (listé dans le rapport) |
| 2 | Option ou configuration invalide (dont modèle spaCy manquant avec `--names full`) |
| 3 | Aucune source de tickets, ou rien de valide à écrire |
| 4 | `--require-all` et un type de source absent : rien n'est écrit |
| 5 | Écriture ou lecture impossible |

## Enchaînement de l'algorithme

```mermaid
flowchart TD
    A[Initialisation : lister les entrées, compter les absentes] --> B{--require-all et un type absent ?}
    B -- oui --> X[Arrêt code 4, rien n'est écrit]
    B -- non --> C[Charger le référentiel : endoflife.date, CERT-FR, problèmes Windows]
    C --> D[Lire les sources de tickets dans l'ordre de priorité, en flux]
    D --> E{Ligne lisible ? UTF-8 et JSON valides}
    E -- non --> R1[Écarter et compter : invalid_encoding, invalid_json]
    E -- oui --> F{Copie injectée dans GLPI, texte vide, date illisible ou absente ?}
    F -- oui --> R2[Écarter et compter par motif]
    F -- non --> G[Normaliser le texte, convention de balises, masquage RGPD]
    G --> H{Identifiant ou texte déjà vu ?}
    H -- oui --> R3[Écarter : duplicate_id, duplicate_text]
    H -- non --> I[Étiquettes ramenées à la taxonomie, équipe déduite]
    I --> J[Détecter les produits, rattacher fin de support, avis, problèmes connus]
    J --> K[Écrire par lots dans tickets.parquet]
    K --> D
    K --> L[Écrire products.parquet et aggregation_report.json]
```

**Description du schéma.** Le script commence par lister les fichiers d'entrée. Si l'option `--require-all` est active et qu'un type de source manque, il s'arrête sans rien écrire. Sinon il charge le référentiel de produits, puis lit les sources de tickets l'une après l'autre, ligne par ligne. Une ligne illisible est écartée et comptée. Une ligne lisible est écartée si c'est une copie d'un ticket déjà injecté dans GLPI, si son texte est vide ou si sa date est illisible ou absente (sauf pour les jeux publics, qui n'ont pas de date). Les autres sont nettoyées : texte normalisé, balises de la convention, masquage des données personnelles. Un identifiant ou un texte déjà vu est écarté comme doublon. Les étiquettes sont ramenées à la taxonomie, les produits sont détectés et rattachés à leurs données de référence. L'enregistrement part dans un lot ; chaque lot est écrit dans `tickets.parquet` avant de passer au suivant. À la fin, le script écrit `products.parquet` et le rapport.

La mémoire reste constante : les lignes sont lues une à une (ou par lots de 20 000 pour Parquet) et écrites par lots. Seuls les empreintes des textes déjà vus (16 octets chacune) et les identifiants restent en mémoire pour détecter les doublons.

## Schéma commun

| Champ | Description |
|---|---|
| `id`, `source`, `origin_id` | Identifiant unique (préfixé par la source : `PUB-`, `GLPI-`, `GEN-`), source d'origine (`public`, `glpi`, `generator`, `bigdata`), identifiant dans la source |
| `kind` | `ticket` ou `alert` (ajouté à la spécification : le générateur produit les deux) |
| `created_at` | Date UTC (type Parquet `timestamp[us, UTC]`, qui s'affiche en ISO 8601) ; vide pour les jeux publics, qui n'ont pas de date |
| `channel` | Canal d'entrée de la taxonomie ; vide si la source ne le fournit pas (GLPI, jeux publics) |
| `subject`, `body` | Texte en français, normalisé et sans donnée personnelle |
| `language_source` | Langue d'origine avant traduction ; vide pour les alertes d'outils de supervision |
| `category`, `type`, `priority`, `team` | Étiquettes de `config/taxonomy.yaml`, ou vides |
| `label_origin` | Origine de l'étiquette : `generator`, `mapping_rule` (règle de correspondance des jeux publics), `glpi_input` (saisie dans GLPI) |
| `products` | Produits cités : liste de `{product, version}` |
| `product_eol` | Pour chaque produit avec une version reconnue : `{product, version, end_of_support, eol_reached}` |
| `security_advisories` | Références des avis récents du CERT-FR (au plus 5) |
| `known_issues` | Identifiants des problèmes connus de Windows encore ouverts (au plus 5) |
| `client_ref` | Client du ticket, **tel que la source le donne** : `C001` à `C060` (historique, générateur) ou nom de l'entité GLPI ; vide pour les jeux publics (Issue #82) |
| `status` | Statut d'origine, **non converti** : `open` ou `resolved` (historique), numéro du statut GLPI en texte (`"1"` = nouveau) ; vide pour le générateur et les jeux publics (Issue #82) |
| `resolved_at` | Date UTC de résolution ; vide si le ticket est ouvert ou si la source ne la fournit pas (historique seulement ; Issue #82) |

Les trois derniers champs sont facultatifs et servent à l'import en base ([IMPORT.md](https://github.com/timdazayous/Projet_Simplon_FIN_ETUDES/blob/main/IMPORT.md)). L'agrégat les copie sans les interpréter : la correspondance avec la liste fixe des statuts de la base et avec les clients est faite par l'import, qui connaît la base. Une date de résolution illisible devient vide et est comptée dans le rapport (`resolved_at_invalid_date`). Un agrégat produit avant l'Issue #82 n'a pas ces colonnes : l'import le refuse et demande de relancer l'agrégation.

## Rattachement des produits

**Dictionnaire de noms.** Il est construit à partir d'endoflife.date : pour chaque produit suivi, l'identifiant (`windows-server`), le libellé (« Microsoft Windows Server ») et les écritures ajoutées dans `config/product_aliases.yaml` (« serveur windows », « postgres », « fortigate »). Tout est comparé sans accent ni majuscule, entre deux limites de mot. Le nom le plus long l'emporte : « Windows Server 2019 » ne donne pas aussi « Windows ».

**Version.** Le nombre qui suit le nom (« Windows 10 », « Ubuntu 22.04.3 ») est rattaché à la ou aux versions d'endoflife.date qui le contiennent (`10-22h2-w` et `10-22h2-e` pour « 10 »). Un nombre qui ne correspond à aucune version connue n'est **pas** retenu (compté dans `version_unresolved`) : le produit est gardé sans version.

**Fin de support.** Date de fin du support de sécurité (à défaut, du support actif). Quand plusieurs variantes correspondent, on retient la date la plus tardive : `eol_reached` est vrai seulement si aucune variante n'est plus supportée. Le support payant prolongé (ESU, ESM) est ignoré. `eol_reached` se calcule à la **date du ticket** (ou à `--as-of` si le ticket n'a pas de date), pas à la date du jour : le résultat ne change pas d'un jour à l'autre.

**Avis du CERT-FR.** Les avis dont un système concerné porte l'un des `product_slug` déclarés pour le produit dans `config/product_aliases.yaml`, publiés au plus 90 jours avant le ticket et jamais après lui. Les 5 plus récents sont gardés. Les avis des produits non suivis ne sont pas dans `products.parquet`.

### Quand l'identifiant du CERT-FR est vide

Pour beaucoup de systèmes concernés, le CERT-FR ne remplit pas le `product_slug` : seul l'éditeur est renseigné, et le nom du produit n'est que dans le texte de description. C'est le cas de tous les systèmes Exchange et SQL Server des avis extraits (Issue #110, repérée lors de la [veille du 7 décembre](../veille/2026-12-07.md)).

**Règle**, appliquée **seulement** quand le `product_slug` d'un système est vide :

- les motifs sont déclarés par produit dans `config/product_aliases.yaml` (clé `certfr_description`) ;
- la comparaison ignore les accents et les majuscules ; les espaces acceptent aussi `-` et `_` ;
- le motif doit se trouver **au début** de la description et se terminer à une limite de mot ;
- un motif compte au moins **deux mots** : « exchange » ou « office » seuls sont refusés au chargement de la configuration ;
- quand le `product_slug` est renseigné, rien ne change, même s'il ne correspond à aucun produit suivi.

| Produit | Motifs |
|---|---|
| `windows-server` | windows server |
| `windows` | windows 10 version, windows 11 version |
| `rhel` | red hat enterprise linux |
| `msexchange` | microsoft exchange server, exchange server |
| `mssqlserver` | microsoft sql server suivi de l'année (2012, 2014, 2016, 2017, 2019, 2022, 2025) |
| `office` | microsoft office |
| `nginx` | nginx open source |

**Alternative écartée** : chercher le motif n'importe où dans la description. Cela rattacherait « pilotes Data Center Graphics pour VMware ESXi » (un pilote d'Intel) à ESXi, « Microsoft JDBC Driver pour SQL Server » au serveur SQL, ou « .NET installé sur Windows » à Windows. Les noms de tickets (`aliases`) ne sont pas réutilisés pour la même raison : ils sont volontairement courts (« veeam », « docker »).

**Compteurs** : `aggregation_report.json` donne `advisory_by_slug` et `advisory_by_description`. L'unité est le **couple (avis, produit)**, soit une ligne `advisory` de `products.parquet`. Un couple trouvé par les deux méthodes est compté une seule fois, dans `advisory_by_slug`. Leur somme est donc le nombre de lignes `advisory`. Aucun texte n'est écrit.

**Mesure du 25 décembre 2026**, sur le fichier des avis du poste (1 738 avis, 15 614 systèmes, dont 4 905 sans `product_slug`), sans relancer l'agrégation :

| Produit | Systèmes sans identifiant rattachés | Avis rattachés avant | Avis rattachés après |
|---|---|---|---|
| `rhel` | 1 171 | 26 | 51 |
| `windows` | 189 | 11 | 18 |
| `windows-server` | 132 | 11 | 18 |
| `office` | 91 | 11 | 20 |
| `mssqlserver` | 70 | 0 | 8 |
| `msexchange` | 37 | 0 | 10 |
| `nginx` | 1 | 5 | 6 |
| **Total** (tous produits suivis) | **1 691** (34 % des 4 905) | **237** | **304** (237 par identifiant, 67 par description) |

Le total des deux dernières colonnes comprend aussi les produits que la règle ne change pas. La mesure porte sur le référentiel. L'effet sur les tickets (« avec au moins un avis récent ») ne sera connu qu'au prochain passage complet : **le jeu agrégé ne change qu'à ce moment-là**, et les chiffres du passage du 1er décembre ci-dessous restent ceux d'avant la règle.

**Limites** :

- **Aucun rapprochement par description** pour `ubuntu`, `debian`, `macos`, `esxi`, `proxmox-ve`, `veeam-backup-and-replication`, `fortios`, `postgresql`, `mariadb`, `mysql`, `php`, `python`, `grafana`, `docker-engine`, `nodejs` et `redis` : aucune description sans identifiant ne les désigne de façon sûre dans les avis extraits. Les quelques mentions sont des paquets ou des composants d'un autre éditeur (PHP de Synology, paquets « azl3 » et « cbl2 » de la distribution Linux de Microsoft, pilotes Intel).
- `esxi`, `proxmox-ve`, `mariadb`, `grafana` et `redis` n'ont toujours **aucun avis**. Pour `esxi`, `mariadb`, `grafana` et `redis`, le CERT-FR a pourtant des identifiants (`vsphere-esxi`, `mariadb`, `grafana`, `redis-server`) qui ne sont pas déclarés dans la clé `certfr` : c'est un sujet à part, non traité ici.
- Le rattachement se fait au **produit**, pas à la version : un ticket qui cite Exchange Server 2016 reçoit aussi les avis sur la version « Subscription Edition ».
- Les avis sur Office comprennent ceux d'Office pour Mac et pour Android.
- Un éditeur qui écrit une description autrement (nouvelle tournure, autre année de SQL Server) n'est pas rattaché : la règle préfère manquer un avis plutôt qu'en rattacher un faux.
- L'avis CERTFR-2026-AVI-1684, à l'origine de l'Issue, n'est pas dans le fichier mesuré, extrait avant le 7 décembre : relancer `scripts/fetch_certfr.py` avant le prochain passage.

**Problèmes connus de Windows.** Les problèmes non résolus de la page de la version citée (« Windows 11 » donne les pages « Windows 11, version 24H2 », etc.). Une page ne donnant que l'état du jour, ce rattachement est un instantané, sans lien avec la date du ticket. Sans version, rien n'est rattaché : tous les problèmes de Windows correspondraient.

## Nettoyage : règles, motifs et alternatives écartées

Chaque règle est comptée par motif dans le rapport. Les compteurs `discarded` comptent des enregistrements écartés ; `normalized` et `labels` comptent des enregistrements corrigés ou étiquettes vidées, avant détection des doublons pour les premiers.

### Entrées écartées

| Motif (`discarded`) | Cas |
|---|---|
| `invalid_encoding` | Ligne qui n'est pas de l'UTF-8 valide |
| `invalid_json` | JSON invalide, ou valeur qui n'est pas un objet (dont la dernière ligne coupée d'un fichier encore en écriture) |
| `missing_id` | Identifiant vide |
| `empty_text` | Sujet et corps vides après nettoyage |
| `invalid_date` | Date présente mais illisible |
| `missing` | Date absente alors que la source la fournit toujours (tout sauf les jeux publics) |
| `date_out_of_range` | Année avant 2000 ou après 2100 (valeur de remplissage, corruption) |
| `injected_copy_in_glpi` | Ticket du générateur déjà injecté dans GLPI (l'identifiant figure dans `external_ref` d'un ticket GLPI gardé) |
| `duplicate_id` | Identifiant déjà vu |
| `duplicate_text` | Même texte normalisé que celui d'une source plus prioritaire (ou plus ancienne dans la même source) |

*Alternative écartée* : corriger les entrées corrompues. On ne sait pas ce qu'une date illisible voulait dire ; une date devinée fausserait les statistiques par période. On écarte et on compte.

### Formats homogénéisés

| Règle (`normalized`) | Effet |
|---|---|
| `newlines_normalized` | `\r\n` et `\r` deviennent `\n` |
| `control_chars_removed` | Caractères de contrôle supprimés (sauf retour à la ligne et tabulation) |
| `unicode_nfc` | Accents composés dans une seule forme (NFC) |
| `replacement_char_found` | Information seule : le texte contient le caractère « � » ; il est gardé |
| `date_naive_taken_as_utc` | Date sans fuseau, prise pour de l'UTC (le générateur écrit de l'UTC sans décalage) |
| `date_converted_to_utc` | Date avec décalage (GLPI), convertie en UTC |
| `date_absent_in_source` | Information seule : jeu public sans date, `created_at` reste vide |

Le texte est encodé en UTF-8 par construction (Parquet). La langue est une écriture à deux lettres en minuscules, sinon vidée et comptée (`unknown_language`).

*Alternative écartée* : donner aux tickets des jeux publics une date fictive (par exemple la date de traduction). Une date inventée pollue les requêtes par période de la base ; une date vide dit la vérité.

### Étiquettes

Canal, catégorie, type, priorité et équipe doivent figurer dans `config/taxonomy.yaml`. Sinon l'étiquette est vidée et comptée (`unknown_category`, `unknown_priority`, `unknown_channel`...). Les étiquettes simplement absentes sont comptées `empty_category`, etc. L'équipe est **déduite** des règles de routage de la taxonomie quand la catégorie, le type et la priorité sont connus (`team_routed_from_rules`) : l'équipe n'est jamais prédite, elle se calcule.

Pour les jeux publics, les étiquettes sont recalculées avec `config/public_label_mapping.yaml`, comme le fait l'assemblage du corpus. Un ticket exclu par une règle (« trop vague ») garde son texte mais reste sans étiquette (`excluded_by_mapping_rule`).

### Doublons

Deux textes sont identiques si leur sujet et leur corps sont égaux après mise en minuscules et réduction des espaces. Les chiffres et les balises sont **conservés**. La source de priorité la plus haute est gardée, dans cet ordre : **GLPI, jeux publics, générateur (tickets puis alertes), historique big data**. Raison : GLPI est un vrai système de tickets ; les jeux publics sont de vrais textes ; le générateur et l'historique sont synthétiques, et l'historique est le plus volumineux et le plus répétitif.

*Alternative écartée* : la clé `normalise_key` du corpus (lettres seules, balises ignorées). Elle sert à éviter les fuites entre entraînement et test, et regroupe donc volontairement les textes qui ne diffèrent que par un nombre. Ici, « Alerte sur MOR-SRV-SQL03 » et « Alerte sur MOR-SRV-SQL04 » sont deux alertes différentes. Mesure sur les 1 500 alertes du poste : 1 500 textes distincts avec notre clé, 1 496 avec `normalise_key` (4 alertes fusionnées à tort). L'écart est petit sur ce fichier ; l'écart sur l'historique de 500 000 tickets n'est pas mesuré.

**Doublons dans l'historique.** Sur l'historique de 500 000 tickets, **120 683 (24 %)** sont écartés comme doublons de texte, car le générateur réutilise des modèles de phrases. L'historique sert aux statistiques et au big data (volumes, délais, répartition dans le temps), pas à la diversité des textes.

### Source en échec

Un script d'extraction écrit son rapport même quand il s'arrête, et il peut laisser un fichier de données **partiel**. Constaté le 1er décembre 2026 (Issue #73) : le scraping arrêté avec le statut `format_changed` avait laissé 1 problème sur 7 pages suivies, et l'agrégation l'avait lu comme une source valide.

**Règle** : pour les trois sources de référentiel (`eol`, `certfr`, `windows_known_issues`), l'agrégation lit le fichier `report.json` placé à côté des données. Si son champ `status` existe et vaut autre chose que `ok` (par exemple `format_changed`, `network_error`, `partial`), la source est traitée comme **absente** :

- son fichier n'est pas lu, et son type de source compte comme manquant ;
- elle est ajoutée à `missing_sources` et à `failed_sources` (nom de la source et statut du rapport) dans `aggregation_report.json`, et le script l'affiche : `ABSENTE (extraction en échec : format_changed)` ;
- sans `--require-all`, le code de sortie est 1 ; avec `--require-all`, le script s'arrête (code 4, rien n'est écrit), comme pour une source manquante.

Une source sans rapport, avec un rapport illisible ou sans champ `status` garde le comportement précédent : le fichier est lu. C'est le cas du rapport de `endoflife.date`, qui n'a pas de champ de statut.

*Alternative écartée* : faire écrire le scraper seulement en cas de succès. Le fichier est cumulatif (les problèmes déjà vus sont conservés d'un passage à l'autre) : ne rien écrire en cas d'échec obligerait à écrire dans un fichier temporaire puis à le renommer, et ne protégerait pas contre un fichier laissé par une version précédente du script. La vérification côté agrégation couvre toutes les sources et tous les cas.

*Limite* : le statut `partial` (une page en échec, les autres lues) est aussi traité comme un échec, par prudence. Le fichier est alors ignoré jusqu'au prochain passage complet.

## RGPD

Chaque texte passe par les mêmes étapes avant d'être écrit :

1. la **convention de balises** (`src/data/tags.py`) : anciennes écritures (`<name>`, `<br>`) remplacées ; pour le générateur seulement, les données fictives écrites en clair (noms, entreprises, numéros, adresses IP, secrets) deviennent des balises ;
2. le **masquage** (`Pseudonymizer.mask_text`) : adresses e-mail, numéros de téléphone, secrets et clés ;
3. pour les sources d'origine réelle (GLPI, jeux publics), le **détecteur de noms** (`build_detector`, règles, prénoms, modèle spaCy) : noms absents du système source, signatures. Pour le générateur et l'historique, les noms sont des balises par construction : le détecteur n'est pas lancé (coût et faux positifs).

Le `Pseudonymizer` est créé avec une clé aléatoire jetable, jamais stockée : l'agrégat ne contient aucun pseudonyme (ni demandeur, ni client), donc aucune clé de l'environnement n'est utile. Le rapport compte ce que le masquage a encore trouvé (`masked`) : c'est un indicateur de **résidu**, car la convention a déjà remplacé l'essentiel. Un texte qui garde une balise hors convention (par exemple `[Ticket #12345]`, `[Zabbix]`) est compté dans `non_convention_tag_texts` pour examen : ce n'est pas forcément une donnée personnelle.

Aucun texte n'est journalisé : les journaux et le rapport contiennent des compteurs, des identifiants de règle et des noms de classe d'exception.

*Alternative écartée* : se fier aux sources (« GLPI masque déjà »). L'essai ci-dessous le montre : le fichier GLPI du poste date d'avant le masquage des noms (#59) et le détecteur a encore trouvé 308 noms.

## Choix de conception

| Choix | Alternative écartée | Raison |
|---|---|---|
| Lecture en flux, écriture par lots de 20 000 lignes | Tout charger en mémoire (pandas) | 500 000 tickets d'historique plus les autres sources dépasseraient la RAM du poste partagé ; l'empreinte des doublons suffit |
| Parquet (`zstd`) | CSV ou JSON Lines | Types conservés (dates, listes de structures), lecture par colonnes, compression ; la base (C4) et Spark le lisent directement |
| Une table de tickets, un référentiel de produits séparé | Tout dans une table | Les produits se répètent sur des milliers de tickets ; le rattachement par clé (`product`, `version`) évite de recopier les dates |
| Lecture de l'historique par `pyarrow`, sans Spark | Relancer Spark pour agréger | Spark a déjà filtré et écrit le schéma commun (#62) ; l'agrégation n'a besoin que de lire du Parquet, sans Docker |
| Écriture dans un fichier temporaire, puis remplacement | Écrire en place | Un échec ne laisse jamais un fichier à moitié écrit |
| Alias de produits dans `config/product_aliases.yaml` | Alias dans le code | Versionné et relisible sans lire le code ; un alias ambigu se corrige par une PR |

## Passage complet du 1er décembre 2026

C'est le passage de référence : les **cinq types de sources** sont présents, et son résultat a été importé en base ([IMPORT.md](https://github.com/timdazayous/Projet_Simplon_FIN_ETUDES/blob/main/IMPORT.md)). Commande : `uv run python scripts/aggregate.py --require-all`, avec le modèle spaCy. Tous les chiffres viennent de `aggregation_report.json`, sauf mention contraire.

| Mesure | Valeur |
|---|---:|
| Enregistrements lus | 513 139 |
| Enregistrements écartés | 121 186 |
| Enregistrements gardés | **391 953** (390 453 tickets, 1 500 alertes) |
| Durée | 292,5 s |
| Taille de `tickets.parquet` | 20,8 Mo |
| Code de sortie | 0 |

| Source | Lus | Gardés | Écartés | Motifs d'écart |
|---|---:|---:|---:|---|
| `glpi` | 300 | 300 | 0 | - |
| `public_customer_support` | 7 682 | 7 677 | 5 | 5 `duplicate_text` |
| `public_it_support` | 457 | 453 | 4 | 4 `duplicate_text` |
| `public_support_urgency` | 800 | 800 | 0 | - |
| `synthetic_tickets` | 2 400 | 1 906 | 494 | 300 `injected_copy_in_glpi`, 194 `duplicate_text` |
| `synthetic_alerts` | 1 500 | 1 500 | 0 | - |
| `bigdata` | 500 000 | 379 317 | 120 683 | 120 683 `duplicate_text` |
| Total | 513 139 | **391 953** | 121 186 | 120 886 doublons de texte, 300 copies GLPI |

**Aucune ligne corrompue** n'a été rencontrée : les extractions filtrent déjà en amont. Les contrôles de l'agrégation sont une seconde barrière, exercée par les tests avec des fichiers volontairement abîmés.

**Référentiel lu** : 524 versions d'endoflife.date, 1 738 avis du CERT-FR et 17 problèmes connus de Windows. `products.parquet` contient 767 lignes : 524 `eol`, 237 `advisory` et 6 `known_issue` (les autres problèmes sont résolus).

**Formats et étiquettes** : 503 600 dates sans fuseau prises pour de l'UTC (générateur et historique), 8 939 dates absentes laissées vides (jeux publics), 7 979 équipes calculées par les règles de routage.

**Rattachement des produits**

| Mesure | Valeur |
|---|---:|
| Tickets et alertes avec au moins un produit | 17 745 (**4,5 %**) |
| Avec une version reconnue et une fin de support | 8 230 |
| Dont fin de support atteinte à la date du ticket | 115 |
| Avec au moins un avis récent du CERT-FR | 7 282 |
| Avec un problème connu de Windows | 8 055 |
| Versions citées mais inconnues d'endoflife.date | 10 |

Windows (13 383) et macOS (3 944) font presque toutes les citations, car l'historique répète les mêmes modèles de phrases. Les avis rattachés datent de décembre 2025 à novembre 2026 : les tickets plus anciens de l'historique, qui commence en décembre 2023, n'en ont donc aucun.

**RGPD.** Le détecteur ne trouve plus aucun nom dans GLPI (308 lors de l'essai du 30 novembre) : l'extraction les masque désormais à la source. Dans les jeux publics, il en masque 3 540, faux positifs compris. Contrôle séparé sur le fichier produit, le 4 décembre : aucune adresse e-mail ni aucun numéro de téléphone détecté.

Le rapport compte aussi 13 428 « secrets » masqués dans l'historique. Vérification faite le 25 décembre sur les fichiers d'entrée, **aucun n'est un secret** :

- 9 618 sont des balises déjà présentes (`[PASSWORD]`), reconnues une seconde fois ;
- 3 810 sont des **faux positifs** : le mot « en » est pris pour la valeur d'un secret et remplacé par `[PASSWORD]`. Le défaut abîme légèrement ces textes, mais n'expose rien.

Les deux comportements sont corrigés depuis (voir ci-dessous). Les chiffres de ce passage restent ceux qui ont été produits : `tickets.parquet` et la base ne changeront qu'au prochain passage.

### Correction du masquage des secrets (31 décembre 2026, Issue #120)

**Cause** : entre le libellé (« mot de passe ») et « est », le motif acceptait jusqu'à 40 caractères et franchissait le point d'interrogation. Dans « … le mot de passe de [NAME] ? Il est en … », « en » passait pour un secret.

**Correction** : la recherche s'arrête à la fin de la phrase (`.`, `?`, `!`). Deux précautions :

- « Mot de passe ? : valeur » (champ de formulaire) reste masqué : un `?` ou un `!` suivi de `:` ou `=` ne termine pas une phrase ;
- la valeur n'est pas limitée : un mot de passe qui contient `?` ou `!` est masqué en entier.

Une balise `[PASSWORD]` déjà présente, seule ou suivie d'une ponctuation, reste en place et n'est plus comptée ; la ponctuation n'est plus effacée. *Alternative écartée* : une liste de mots courants autorisés (« en », « de »…), qui laisserait passer un mot de passe faible.

**Mesure**, le 31 décembre 2026 : ancien et nouveau masquage appliqués en lecture seule aux fichiers d'entrée du poste (convention de balises puis `mask_text`, sans le détecteur de noms). La mesure porte sur toutes les lignes lues, doublons compris.

| Source | Secrets comptés avant | après | dont « en » (faux positif) | dont balises déjà présentes |
|---|---:|---:|---:|---:|
| `bigdata` (historique) | 13 428 | 0 | 3 810 | 9 618 |
| `synthetic_tickets` | 67 | 0 | 15 | 52 |
| `glpi` | 10 | 0 | 0 | 10 |
| `public_it_support` | 2 | 2 | 0 | 0 |
| `public_support_urgency` | 5 | 5 | 0 | 0 |
| `public_customer_support`, `synthetic_alerts` | 0 | 0 | 0 | 0 |
| **Total** | **13 512** | **7** | **3 825** | **9 680** |

Le nombre de balises `[PASSWORD]` dans les textes masqués passe de 13 514 à 9 689, soit exactement les 3 825 « en » en moins : aucune autre valeur masquée auparavant n'apparaît en clair.

**Corpus d'entraînement** (`data/processed/corpus/`) : non abîmé. Son assemblage n'appelle pas `mask_text`. 47 textes contiennent la phrase en cause (39 en entraînement, 8 en validation) et aucun ne porte la balise à la place de « en ». Ils auraient été abîmés par un passage dans l'ancien masquage, ils ne le sont plus par le nouveau.

**Limite acceptée le 31 décembre, réduite depuis (voir ci-dessous)** : un secret écrit dans la phrase suivante (« Mon mot de passe ? Il est … ») n'était plus reconnu par ce motif. Les motifs qui reconnaissent un format (clés `sk-`, jetons GitHub, JWT, longues chaînes hexadécimales, clés privées) restent actifs où que soit le secret.

### Mots de passe écrits en langage courant (31 décembre 2026, Issue #125)

`mask_text` est la dernière protection avant l'envoi d'un texte à un service externe. Il reconnaît maintenant les tournures suivantes, de la plus sûre à la moins sûre :

| Règle | Exemple (inventé) | Ce qui est masqué |
|---|---|---|
| Libellé puis séparateur (`:`, `=`, `->`, « est », « is », « c'est », « c'était ») | « mon mot de passe c'est X », « le mot de passe de M. Durand est X » | La valeur, quelle que soit sa forme ; entre guillemets, elle est prise en entier |
| Libellé puis valeur ayant une forme de secret, sans séparateur (dans les 4 mots suivants) | « mdp X », « mot de passe du wifi X » | La valeur entre guillemets, ou d'au moins 4 caractères avec un chiffre, un symbole ou une majuscule au milieu |
| Libellé, fin de phrase ou virgule, puis « il est », « c'est », « le nouveau est » | « Mon mot de passe ? Il est X » | Seulement une valeur ayant une forme de secret : « Il est en déplacement » reste intact |
| « voici » ou « voilà » puis le libellé | « voici le mdp X » | La valeur, si elle termine la phrase ou précède une virgule ou « pour » |

Quand une phrase admet deux lectures (« mon mdp c'est le même qu'avant : X »), **les deux valeurs sont masquées** : en choisir une laisserait parfois le secret en clair.

Au passage, trois fuites qui n'étaient pas dans l'Issue sont corrigées : avec « est : X », c'est le « : » qui était masqué et X restait en clair ; avec « est « deux mots » », seul le guillemet ouvrant était masqué ; « mots de passe » au pluriel n'était pas reconnu.

**Compromis pour « mdp X ».** Sans séparateur, rien ne distingue « mot de passe girafe » de « mot de passe oublié ». Le critère porte sur la **forme** de la valeur. *Alternative écartée* : une liste de mots courants à ne pas masquer (« oublié », « expiré »…), sans fin, et qui laisserait passer un mot de passe présent dans la liste. *Autre alternative écartée* : masquer tout mot qui suit le libellé, qui rendrait illisible « mot de passe oublié », un des motifs de ticket les plus fréquents.

**Temps de calcul.** Une première écriture du motif lisait le point d'une initiale de deux façons : le temps de recherche doublait à chaque point, et un texte comme « A.B.C.D.… » bloquait le masquage (déni de service). Le point n'a plus qu'une lecture possible (groupe atomique), et un test vérifie que des textes construits pour cela sont traités rapidement.

**Mesure** (même méthode que ci-dessus ; « avant » = masquage issu de #120) sur les 513 139 lignes des fichiers d’entrée, où 42 385 objets ou corps contiennent un libellé de mot de passe :

| Source | Secrets comptés avant | après |
|---|---:|---:|
| `public_it_support` | 2 | 3 |
| `public_support_urgency` | 5 | 5 |
| `glpi`, `public_customer_support`, `bigdata`, générateurs | 0 | 0 |
| **Total** | **7** | **8** |

Un seul texte change (une valeur sans séparateur, avec une majuscule au milieu : peut-être un nom de produit, non vérifié car les textes ne sont pas affichés), et aucune valeur masquée auparavant ne réapparaît. La première version de la règle « voici » masquait le mot « que » de « Voici le code d'accès que j'utilise : … » 3 276 fois : la mesure l'a montré, et la condition de position l'a supprimé.

!!! warning "Ce que cette mesure ne dit pas"
    Les tickets du poste sont fictifs ou publics : ils contiennent peu de mots de passe écrits en langage courant. La mesure montre que les textes existants ne sont pas abîmés, pas que tous les mots de passe réels seraient masqués.

**Limites restantes** :

- un mot de passe formé d'un seul mot ordinaire sans rien pour l'annoncer (« mon mot de passe girafe ») ;
- le même dans la phrase suivante ou après une virgule (« Mon mot de passe ? Il est girafe », « le mot de passe de M. Durand, c'est girafe ») ;
- une valeur écrite **avant** le libellé (« Girafe42 est mon mot de passe »), ou après plus de 4 mots sans séparateur ;
- un couple « identifiant / valeur » sans libellé de mot de passe ;
- à l'inverse, des mots qui ne sont pas des secrets sont masqués : « Mot de passe OneDrive oublié » (majuscule au milieu), un code d'erreur ou un nom de poste proche du libellé, « mon mot de passe ne marche pas c'est urgent » (**« urgent » est perdu**, alors qu'il compte pour la priorité).

**À résoudre avant une mise en production** : la perte du mot « urgent » est acceptée pour le projet, et son effet sur la priorité sera mesuré par le benchmark des services LLM (Issue #130). Une exception mot par mot est écartée, car elle laisserait en clair un mot de passe identique. La piste retenue (Issue #132) est de repérer en local les expressions d'urgence **avant** le masquage, puis de transmettre au LLM le texte masqué et un simple indicateur « urgence exprimée », sans extrait du message.

## Premier essai du 30 novembre 2026

Cet essai **partiel** (sans historique ni scraping) est conservé pour montrer la progression. Les chiffres à citer sont ceux du passage complet ci-dessus.

Essai sur les données présentes sur le poste, écrit dans `data/processed/aggregated/` du worktree de travail (aucune écriture dans le dossier des données). Commande : `uv run python scripts/aggregate.py --data-dir <données>` (modèle spaCy actif). Durée : **144,6 s** pour 13 139 enregistrements lus, dont une grande partie passée dans le détecteur de noms.

**Sources absentes** (comptées, sans arrêter le traitement) : `bigdata` (l'historique n'est pas encore généré) et `windows_known_issues` (non extraites). Types absents : `scraping` et `bigdata`. Code de sortie : 1.

| Source | Lus | Gardés | Écartés | Motifs d'écart |
|---|---:|---:|---:|---|
| `glpi` | 300 | 300 | 0 | - |
| `public_customer_support` | 7 682 | 7 677 | 5 | 5 `duplicate_text` |
| `public_it_support` | 457 | 453 | 4 | 4 `duplicate_text` |
| `public_support_urgency` | 800 | 800 | 0 | - |
| `synthetic_tickets` | 2 400 | 1 906 | 494 | 300 `injected_copy_in_glpi`, 194 `duplicate_text` |
| `synthetic_alerts` | 1 500 | 1 500 | 0 | - |
| `bigdata` | absente | - | - | - |
| Total tickets et alertes | 13 139 | **12 636** | 503 | 300 copies GLPI, 203 doublons de texte |

Aucune ligne illisible, aucune date invalide, aucun texte vide dans ces fichiers : les compteurs `invalid_json`, `invalid_encoding`, `invalid_date`, `missing` et `empty_text` sont à zéro (ils sont exercés par les tests). Répartition : 300 enregistrements `glpi`, 8 930 `public`, 3 406 `generator` (dont 1 500 alertes).

Référentiel lu : 524 versions d'endoflife.date et 946 avis du CERT-FR (le fichier grossissait pendant l'essai : l'extraction CERT-FR n'était pas terminée). `products.parquet` : 660 lignes (524 `eol`, 136 `advisory`, 0 `known_issue`).

**Formats et étiquettes.**

| Compteur | Valeur |
|---|---:|
| Dates sans fuseau prises pour de l'UTC (générateur) | 3 600 |
| Dates absentes dans la source (jeux publics, conservées vides) | 8 939 lus, 8 930 gardés |
| Équipes déduites par les règles de routage | 300 GLPI, 7 677 `public_customer_support`, 2 `public_it_support` |
| Étiquettes vides, `public_it_support` | 261 types, 451 priorités et équipes |
| Étiquettes vides, `public_support_urgency` | 800 catégories, types, priorités et équipes (ce jeu n'en fournit pas) |

**RGPD.** Éléments encore trouvés par le masquage après la convention (résidu) : GLPI 308 noms inconnus (fichier d'avant #59) et 10 secrets ; jeux publics 3 540 noms inconnus, 1 téléphone, 7 secrets ; générateur 63 secrets. Contrôle sur la sortie : aucune adresse e-mail et aucun numéro de téléphone détectable dans `tickets.parquet`. 62 textes (GLPI 36, jeux publics 26) et 263 alertes gardent une balise hors convention (`[Ticket #…]`, `[Zabbix]`, formules `[SYSTÈME : …]` des jeux d'urgence).

!!! note "Lecture des compteurs de masquage"
    Les « noms inconnus » des jeux publics comptent les détections du modèle spaCy, qui produit des faux positifs sur des textes traduits (voir [Masquage des noms](masquage-noms.md)) : mieux vaut masquer trop que pas assez avant un envoi externe. Les « secrets » de GLPI viennent de textes déjà masqués (`mot de passe est [PASSWORD]`) que l'expression reconnaît à nouveau : ce n'est pas une fuite.

**Rattachement des produits.**

| Mesure | Valeur |
|---|---:|
| Tickets et alertes avec au moins un produit | 684 sur 12 636 (**5,4 %**) |
| Avec une version reconnue et une fin de support | 234 |
| Dont fin de support atteinte à la date du ticket | 115 |
| Avec au moins un avis récent du CERT-FR | 453 |
| Avec un problème connu de Windows | 0 (source absente) |
| Versions citées mais inconnues d'endoflife.date | 10 |

Produits cités : Windows 211, mssqlserver 70, postgresql 67, docker-engine 62, macos 55, mysql 52, ubuntu 46, nodejs 45, msexchange 43, office 43, php 29, python 22, redis 20, debian 8.

La part est faible parce que les textes du générateur et des jeux publics parlent peu de produits précis. Ce jour-là, les avis du CERT-FR extraits ne couvraient que août à novembre 2026.

## Limites connues

- Les jeux publics n'ont pas de date : ils ne peuvent pas être rattachés à des avis « récents » (ils utilisent `--as-of`).
- Un nom de produit courant dans un autre sens (« office », « exchange ») peut produire un faux rattachement. Les alias sont volontairement prudents et versionnés.
- La couverture des avis du CERT-FR dépend de la période extraite (`config/certfr.yaml`).
- L'équipe d'un ticket sans catégorie, type ou priorité connus reste vide : une équipe calculée sur des valeurs manquantes serait fausse.
- La mémoire utilisée pendant le passage complet n'a pas été mesurée, seulement la durée.
- Le masquage des secrets prend parfois le mot qui suit « est » pour une valeur, dans la même phrase (« le mot de passe est refusé »). C'est volontaire : mieux vaut masquer trop que pas assez.
- Il ne reconnaît pas un mot de passe formé d'un mot ordinaire que rien n'annonce (« mon mot de passe girafe ») : liste complète des [limites restantes](#mots-de-passe-ecrits-en-langage-courant-31-decembre-2026-issue-125).
