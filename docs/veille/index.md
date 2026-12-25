# Veille technique et réglementaire

La veille sert à garder le projet à jour sur les outils qu'il utilise et sur la réglementation qui l'encadre. Elle produit chaque semaine une synthèse courte, publiée sur ce site, et des recommandations lorsque le projet doit s'adapter.

## Thématiques

| Thématique | Pourquoi elle concerne le projet | Exemples de sujets suivis |
|---|---|---|
| **Services d'inférence LLM et modèles légers** | Le projet s'appuie sur Groq (free tier) et Ollama pour la suggestion de résolution, et compare son classifieur à des modèles de classification spécialisés | Quotas et modèles proposés par Groq, nouveaux modèles Ollama adaptés au CPU, modèles de classification économes |
| **Réglementation de l'IA et des données** | Les tickets contiennent des données personnelles et le projet envoie du texte à un service externe | AI Act (calendrier d'application, obligations), recommandations de la CNIL sur l'IA et le RGPD |
| **Outils du projet, sécurité et accessibilité** | Ces sujets conditionnent la fiabilité et la conformité de l'application | Vulnérabilités des composants utilisés, évolution d'uv, ruff, MkDocs / Material, GLPI ; actualité du RGAA |

## Organisation

- **Créneau** : 1 heure par semaine, **le week-end**, quand le développeur dispose de plus de temps libre. L'agrégateur tourne pendant le week-end pour récupérer les nouveaux articles avant la séance. Une séance manquée est rattrapée dans la semaine et signalée dans la synthèse suivante.
- **Déroulé d'une séance** :
    1. **15 minutes de tri** dans l'agrégateur : marquer les articles en rapport avec une thématique, ignorer le reste.
    2. **30 minutes de lecture et de vérification** : pour chaque information retenue, remonter à la source primaire (texte officiel, documentation, note de version) et la confirmer par une deuxième source fiable.
    3. **15 minutes de rédaction** de la synthèse à partir du [modèle](modele.md).
- **Diffusion** : la synthèse est publiée sur ce site (HTML accessible, consultable par toutes les parties prenantes). Lorsqu'une information impose une action dans le projet, une Issue est créée et citée dans la synthèse.

## Outils

### Agrégation des flux

Trois outils gratuits ont été comparés.

| Outil | Points forts | Limites |
|---|---|---|
| **Inoreader** (offre gratuite) | Aucun hébergement à gérer ; jusqu'à 150 abonnements, règles et filtres ; applications mobiles pour lire en déplacement | Service propriétaire, publicité ; d'après l'expérience du développeur, l'offre gratuite demande de rafraîchir régulièrement les flux à la main |
| **FreshRSS** (open source, auto-hébergé) | Logiciel libre (AGPL), image Docker officielle, données conservées localement ; cohérent avec la stack Docker du projet | Il faut le faire tourner et le maintenir ; les articles ne sont récupérés que lorsque le service est démarré |
| **Feedly** (offre gratuite) | Très répandu, interface simple | Fonctions de tri limitées dans l'offre gratuite |

**Choix : FreshRSS.** Il est libre et gratuit, il rafraîchit les flux automatiquement tant qu'il tourne, et il s'installe en Docker comme le reste du projet. Sa limite (récupérer les articles seulement quand il est démarré) est sans conséquence ici : il tourne pendant le week-end, avant la séance, et les flux suivis conservent leurs derniers articles d'une semaine sur l'autre.

#### Installation et utilisation de FreshRSS

La configuration est versionnée dans `tools/freshrss/docker-compose.yml`. Elle utilise l'image officielle `freshrss/freshrss`, avec une base SQLite intégrée : aucun autre service n'est nécessaire.

| Étape | Commande ou action |
|---|---|
| Démarrer (début du week-end) | `docker compose -f tools/freshrss/docker-compose.yml up -d` |
| Première configuration (une seule fois) | Ouvrir http://localhost:8081, choisir la langue française et la base SQLite, créer le compte administrateur |
| Importer les sources (une seule fois) | Dans FreshRSS : Abonnements → Importer / exporter → choisir le fichier `docs/veille/sources.opml` |
| Arrêter (fin du week-end) | `docker compose -f tools/freshrss/docker-compose.yml stop` |
| Mettre à jour FreshRSS | `docker compose -f tools/freshrss/docker-compose.yml pull`, puis la commande de démarrage |

Choix de configuration :

- **Port lié à `127.0.0.1`** : l'agrégateur n'est accessible que depuis la machine du développeur, jamais depuis le réseau.
- **Rafraîchissement automatique** aux minutes 1 et 31 de chaque heure (variable `CRON_MIN`).
- **Volumes Docker nommés** : la configuration, le compte et les articles lus sont conservés entre deux week-ends.
- **Taille des journaux limitée** à 10 Mo.
- **Authentification par formulaire** (identifiant et mot de passe, stocké haché par FreshRSS). L'authentification HTTP déléguée à un serveur frontal est écartée car aucun serveur de ce type n'est en place, et l'absence d'authentification est écartée par principe, même pour un outil uniquement local.

#### Réduire le volume

- **Au premier import**, les flux livrent leurs archives. Tout ce qui a plus de 7 jours est marqué comme lu (recherche `!date:P7D`, puis « Marquer comme lu »).
- **Filtre d'action sur CERT-FR** : ce flux couvre tous les logiciels. La ligne `!python !postgresql !mariadb !glpi !docker !php`, placée dans « Marquer comme lu » des filtres du flux, écarte automatiquement les avis qui ne concernent aucun composant du projet. Dans la recherche FreshRSS, l'espace signifie « et » et `!` signifie « ne contient pas ».
- **Flux allégés** : pour les auteurs très prolifiques, on suit leur flux d'articles de fond plutôt que leur flux complet.

#### Annotation des articles

Les articles retenus pour la veille sont mis en **favori**. Les articles lus mais non mis en favori sont considérés comme hors sujet. Cette convention ne coûte rien pendant la séance et constitue un jeu de données annoté, réutilisable pour une éventuelle aide au tri automatique (voir l'Issue dédiée, optionnelle).

Les sources sans flux RSS (pages de changelog, actualités sans flux) sont consultées directement pendant la séance. La liste figure dans les [sources](sources.md).

### Brouillon automatique (Issue #55)

Le script `scripts/veille_digest.py` prépare la séance : il récupère les articles non lus de FreshRSS, les regroupe par thème (`config/veille_themes.yaml`), résume chacun en 2 à 3 phrases et rédige un brouillon par thème (faits marquants, impacts possibles, actions à envisager). **Tout ce qui est produit par le LLM porte la mention « Résumé généré par IA »**, y compris le brouillon lui-même.

**Répartition du travail.** L'IA prépare, le développeur décide : il lit le brouillon, ouvre les sources, corrige ou supprime, puis rédige lui-même « Ce que j'en retiens » et « Actions décidées » (ces sections restent vides dans le brouillon, avec le temps passé). Une synthèse entièrement écrite par l'IA est écartée : la compétence C6 évalue la veille du développeur.

```bash
uv run python scripts/veille_digest.py --since 7d                 # brouillon des 7 derniers jours
uv run python scripts/veille_digest.py --since 7d --max-articles 25 --mark-read   # et marque les articles comme lus
```

**Fin de séance** (depuis le 7 décembre 2026) : une fois la synthèse validée, les articles de la séance sont marqués comme lus. Sans cela, ils restent « non lus » dans FreshRSS et reviennent dans le brouillon de la semaine suivante, comme GLPI 11.0.14 le 7 décembre. La commande ne relance aucun résumé et n'appelle pas le modèle :

```bash
uv run python scripts/veille_digest.py --since AAAA-MM-JJ --until AAAA-MM-JJ --mark-read-only
```

- `--since` : le début de la période couverte par la synthèse (date incluse).
- `--until` : la borne de fin (date **exclue**). Pour une séance du 20 décembre qui couvre toute la journée, écrire `2026-12-21`. Un article publié **ou** reçu par FreshRSS à partir de cette date reste non lu. Sans `--until`, tous les articles non lus depuis `--since` sont marqués.
- Les deux dates commencent à minuit, heure universelle (UTC), soit 1 h du matin à Paris en hiver.
- `--since` porte sur la date de **réception** par FreshRSS (c'est ainsi que filtre son API), et non sur la date de publication affichée dans le brouillon.
- La commande traite **tous** les articles de la période, sans la limite de `--max-articles`. Un article de la période que le brouillon n'a pas listé (limite atteinte) est donc marqué lui aussi : vérifier avant que rien ne reste à lire.
- Elle affiche seulement des compteurs, sans aucun titre. Elle refuse les options de résumé.

**Mémoire du poste** (mesures des 7 et 8 décembre 2026) : le modèle `gemma3:4b` occupe environ 3,5 Go une fois chargé, et le **cache des prompts** du moteur d'inférence grossit à chaque article (de 35 à 130 Mo par texte traité, environ 2,5 Go après une trentaine d'appels). Pour rester au-dessus de 1 Go libre sur ce poste : arrêter les conteneurs inutiles et le navigateur, préférer le serveur seul (`ollama serve`) à l'application de bureau d'Ollama (2,4 Go à elle seule), et limiter un lancement à 25 articles (`--max-articles 25`).

| Option | Rôle | Défaut |
|---|---|---|
| `--since` | Période (`7d` ou `AAAA-MM-JJ`) | `7d` |
| `--max-articles` | Nombre maximal d'articles résumés (borne la durée sur CPU) | 30 |
| `--max-chars` | Caractères de l'article envoyés au modèle | 1500 |
| `--provider` | `ollama` (local) ou `groq` | `ollama` |
| `--mark-read` | Marque les articles listés comme lus, après l'écriture du fichier | désactivé |
| `--mark-read-only` | Marque tous les articles de la période comme lus, sans résumé ni brouillon | désactivé |
| `--until` | Borne de fin `AAAA-MM-JJ`, exclue (seulement avec `--mark-read-only`) | aucune |
| `--no-theme-drafts` | Saute les brouillons par thème (un appel de moins par thème) | désactivé |

**Sortie** : `data/veille/AAAA-MM-JJ-brouillon.md`, dossier ignoré par Git. Les textes des articles sont des contenus tiers : ils ne sont jamais versionnés ni journalisés. Seule la synthèse validée par le développeur est copiée dans `docs/veille/AAAA-MM-JJ.md`, avec la mention des parties générées.

**Rapport de compteurs** affiché en fin d'exécution : nombre d'articles, d'appels LLM, d'échecs, durée cumulée des appels, durée totale, fournisseur et modèle, nombre d'articles marqués comme lus.

**Robustesse.** Si FreshRSS est indisponible, le script s'arrête avant tout traitement (code 3). Si un résumé échoue, ou si le flux ne fournit aucun texte (cas du blog de Hugging Face), l'article est listé avec la mention « non disponible » et la raison : il n'est jamais perdu. Le marquage comme lu n'a lieu qu'une fois le fichier écrit.

**Choix du fournisseur : Ollama en local par défaut.** Aucun texte ne quitte le poste, et la consommation reste sobre (petit modèle, 30 articles de 1 500 caractères au plus) : c'est l'argument d'éco-responsabilité du benchmark (C7). Groq reste possible avec `--provider groq` (rapide, mais les textes partent chez un tiers). Il n'y a pas de repli automatique vers Groq : un envoi externe doit rester un choix explicite. Le script réutilise le client unique de `src/llm/` (voir [Service LLM](../service-llm.md)).

**Contenu non fiable.** Le texte d'un article est traité comme une donnée : le prompt demande d'ignorer toute instruction qu'il contiendrait, et la sortie est un fichier lu par un humain, jamais exécuté.

#### Activer l'API de FreshRSS (une seule fois)

L'API de FreshRSS compatible avec Google Reader est désactivée par défaut.

1. Dans FreshRSS (http://localhost:8081) : Configuration, puis Authentification, cocher « Autoriser l'accès par API (nécessaire pour les applications mobiles) », enregistrer.
2. Configuration, puis Profil : saisir un **mot de passe d'API**. Il est distinct du mot de passe de connexion, car il peut circuler dans des contextes moins sûrs.
3. Ouvrir le lien « API » affiché près de ce champ (`http://localhost:8081/api/`) et lancer « Vérifier la configuration complète du serveur » : le résultat doit être « PASS ».
4. Dans `.env` (ignoré par Git), renseigner `FRESHRSS_URL=http://localhost:8081`, `FRESHRSS_USER` (identifiant FreshRSS) et `FRESHRSS_API_PASSWORD` (mot de passe d'API).
5. Vérifier que Ollama tourne et que le modèle `OLLAMA_MODEL` est téléchargé, puis lancer le script.

Sources officielles consultées : [API compatible Google Reader de FreshRSS](https://freshrss.github.io/FreshRSS/en/developers/06_GoogleReader_API.html) (ClientLogin, en-tête `Authorization: GoogleLogin auth=…`, jeton, flux `reading-list`), [accès mobile de FreshRSS](https://freshrss.github.io/FreshRSS/en/users/06_Mobile_access.html) (activation et mot de passe d'API), et le [code de l'API](https://github.com/FreshRSS/FreshRSS/blob/edge/p/api/greader.php) pour les paramètres de `stream/contents` (`n`, `xt`, `ot`) et de `edit-tag` (`T`, `a`, `i`).

#### Temps gagné

Séance du sprint 2 : plus de 4 h, sans outil.

**Premier essai réel (30 novembre 2026)**, avec Ollama `gemma3:4b` sur CPU : 10 articles, 11 appels au modèle (8 résumés et 3 brouillons de thème, 2 articles sans texte dans leur flux), 0 échec, **4 min 01 s**, soit environ 22 s par appel. Les 10 articles ont été rangés dans les 3 dossiers de FreshRSS, aucun dans « Autres » : le format des données supposé par le script est confirmé. Durée de lecture et de rédaction à mesurer lors de la première séance complète.

**Ce que l'essai a montré** : le petit modèle **invente parfois des détails**. Il a par exemple appelé « llama-server » une version d'Ollama et proposé des actions sans rapport avec le projet (génération d'images). Les prompts interdisent désormais d'ajouter une information absente du texte, mais c'est surtout la preuve que la relecture par le développeur reste indispensable : le brouillon aide à trier, il ne remplace pas la lecture des sources.

### Partage des synthèses

Les synthèses sont des pages Markdown dans `docs/veille/`, publiées automatiquement sur ce site par la CI. Ce format respecte les recommandations d'accessibilité suivies pour toute la documentation : titres hiérarchisés, langue déclarée, liens explicites.

## Sources

Les sources retenues et leur évaluation sont détaillées dans la page [Sources de veille](sources.md). Le fichier [sources.opml](sources.opml) permet d'importer tous les flux d'un coup dans l'agrégateur choisi.

## Synthèses publiées

- [Veille du 21 octobre 2026 — synthèse de lancement](2026-10-21.md) : modèles de décision dans Ollama, sécurité de GLPI et version 12, fin de vie de Material for MkDocs, AI Act (transparence et maîtrise de l'IA).
- [Veille du 2 décembre 2026](2026-12-02.md) : mise à jour de sécurité de GLPI, erreurs des résumés du modèle local, nom accessible des boutons (WCAG 2.5.3), mise à jour de Zensical. Première séance avec le brouillon automatique, après six semaines sans veille.
- [Veille du 7 décembre 2026](2026-12-07.md) : faille d'Exchange activement exploitée, avis du CERT-FR non reliés aux tickets faute d'identifiant de produit, fin de l'alerte PHP (GLPI non concerné), Zensical 0.1.5, articles de Hugging Face récupérés en entier.
