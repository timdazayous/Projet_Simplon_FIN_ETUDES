# CLAUDE.md — Triage IA des tickets et alertes MSP

Contexte permanent du projet. Ce fichier reste **court** : les détails par domaine se chargent à la demande (voir « Routage »). Le mettre à jour dès qu'une décision est prise.

## Contexte

Projet de fin de formation **Développeur en intelligence artificielle (Simplon)**. Soutenance devant jury en **juillet 2027**, peut-être dès juin ; objectif : projet **terminé début 2027**, puis peaufinage et répétitions. Le développeur est en reconversion, travaille dans un MSP (Autotask, Zabbix, Rewst) et est **débutant en front-end**. Rythme : 2 à 3 h par semaine minimum, plus quand possible.

**Commanditaire fictif** : un MSP d'une trentaine de personnes gérant une soixantaine de PME clientes.

**Problème** : des centaines de tickets et d'alertes par jour dans une file unique ; tri manuel (catégorie, urgence, équipe, cas similaires), lent et source d'erreurs de routage.

**Solution** : pour chaque ticket entrant, l'application
1. le **classe** (catégorie, urgence, équipe) via un modèle entraîné dans le projet ;
2. **réévalue la priorité** des tickets ouverts via un LLM, quand un message du client signale une urgence, une échéance ou un impact métier (proposition soumise à la revue de priorité) ;
3. **apprend de ce que font déjà les techniciens** (exceptions traitées, revues de priorité, corrections après coup → ré-entraînement).

**Principe** : aucune action sur les systèmes des clients (pas de remédiation automatique, pas de réponse automatique au client). Les tickets sont créés et classés automatiquement quand la confiance est suffisante ; les cas incertains (file d'exceptions) et les hausses de priorité (revue de priorité) sont toujours soumis à un humain. Règles pour les alertes de supervision structurées, modèle pour le texte libre : voir `docs/conception-tri.md`.

## Le référentiel pilote les choix

Chaque brique existe parce qu'une compétence l'exige. Ne pas simplifier une brique sans vérifier qu'elle ne valide pas un critère.

| Bloc | Brique du projet | Points exigés souvent oubliés |
|---|---|---|
| **E1** (C1–C5) Données | Extraction 5 sources, agrégation, BDD, API de données | Spécifications techniques écrites ; requêtes SQL **et** SQL big data documentées (choix + optimisations) ; Merise ; registre RGPD + procédures de tri avec fréquence ; install reproductible |
| **E2** (C6–C8) Service IA | Groq / Ollama | Veille ≥ 1 h/semaine tracée, synthèses accessibles ; benchmark avec services **écartés** et **éco-responsabilité** ; monitoring du service |
| **E3** (C9–C13) Modèle | Classifieur maison | API sécurisée + tests de tous les endpoints ; monitoring + alertes ; tests données/entraînement/évaluation ; **CI qui ré-entraîne, évalue et livre par PR avec rapport** |
| **E4** (C14–C19) Application | Front React + API | User stories avec critères d'accessibilité (RGAA/WCAG) ; diagramme de flux de données ; **POC en pré-production** ; agile tracé (backlog, kanban, burndown) ; éco-conception ; OWASP ; CI + CD avec build de conteneurs |
| **E5** (C20–C21) Production | Monitoring + incident | Métriques + seuils d'alerte documentés ; incident réel reproduit, débogué **depuis l'outil de suivi** (Issue), corrigé par PR |

**Transverse** : toute documentation livrée doit respecter les recommandations d'accessibilité (Valentin Haüy, Microsoft).

**Livrables** : rapports professionnels E1, E2, E3, E4 + documentation E5. Rédigés **au fil de l'eau**, pas à la fin.

## Contraintes dures

- **Zéro budget** : outils gratuits ou open source uniquement.
- **Pas de GPU**, ni en local ni en CI. Entraînement sur CPU dans un runner GitHub Actions gratuit.
- **Langue** : tickets et interface en **français**.
- **RGPD** : données personnelles **pseudonymisées avant tout traitement** et **avant tout envoi externe** (Groq). Ne jamais logger de contenu de ticket brut.
- **Secrets** : uniquement dans `.env` (ignoré par Git). Maintenir `.env.example` à jour sans valeurs réelles.
- **Dépôt public** : ne jamais committer de données réelles, de secrets ni les PDF du référentiel (`referentiel/`, ignoré).

## Choix techniques actés

**Deux briques IA distinctes, ne pas les fusionner :**
- **Classifieur entraîné dans le projet** (E3) : baseline TF-IDF + régression logistique (scikit-learn), puis CamemBERT distillé si le gain est démontré. Ré-entraîné par la CI. Jamais remplacé par un service externe.
- **Service LLM existant** (E2) pour la **réévaluation de la priorité** (message client lié à un ticket ouvert → escalade proposée, échéance, justification, en JSON ; soumise à la revue de priorité) et, en option, un **résumé IA** affiché dans l'interface. Suggestion de résolution écartée (piste d'évolution), décision du 2026-10-23 : **Groq** (free tier) en principal, **Ollama** local en secours. Une seule abstraction compatible OpenAI, fournisseur choisi par `LLM_PROVIDER=groq|ollama`. Erreurs 429 gérées (retry/backoff, repli Ollama).

**Modèles de décision (« Jev-like »)** (Jev de TypeSafe AI, Clef de Cloudflare, pplx-decider de Perplexity, Kev en open source ; pris en charge par Ollama depuis septembre 2026, voir la veille du 2026-10-21 et #30) : classifieurs peu verbeux, bon marché sur gros volume, qui renvoient des scores de confiance. Uniquement **comparateurs dans le benchmark** et sujet de veille, jamais en remplacement du classifieur maison.

**Données sensibles en base** :
| Donnée | Traitement |
|---|---|
| Mots de passe utilisateurs | Hachage **Argon2id** (ou bcrypt), jamais réversible |
| Données personnelles des tickets | **Pseudonymisation** (HMAC à clé) pour entraînement et Groq ; **chiffrement réversible** si affichage nécessaire ; tables séparées dans le modèle Merise |
| Secrets collés dans les tickets | Détectés et **masqués à l'import**, jamais stockés |

Plus : clés dans `.env` uniquement, rôles PostgreSQL séparés (application / lecture seule), script de purge avec durée de conservation.

**Environnements** :
- **Local** : `docker compose` avec la stack complète (référence pour les procédures d'installation).
- **Pré-production** : hébergement gratuit allégé (API + front + Postgres). Hébergeur à choisir plus tard. D'ici là, **toute la configuration passe par variables d'environnement**.

**Documentation** : OpenAPI généré par FastAPI pour les API ; **Zensical** (variante `classic`, migrée depuis Material for MkDocs en fin de vie, #35, PR #60) pour la doc projet, publiée sur GitHub Pages par la CI (https://timdazayous.github.io/Projet_Simplon_FIN_ETUDES/). Build : `uv run --group docs zensical build --clean --strict`. La configuration reste dans `mkdocs.yml` : toute nouvelle page de `docs/` doit être ajoutée à sa `nav`. Repli sur Material épinglé possible (`docs/decisions/documentation-zensical.md`). Sphinx écarté (plus lourd).

**Outil de ticketing** : **GLPI 11.0.14** en Docker (`infra/glpi/`, tags épinglés `glpi/glpi:11.0.14` (et son empreinte) et `mariadb:10.11.19`, ports locaux 8082 et 3307, procédure dans `docs/glpi.md`). GLPI 12 sorti le 2026-10-18 : réévaluation suivie dans #24. Il fournit les sources API REST (API v2, OAuth2) et SQL direct. Zammad écarté (Elasticsearch, 4 Go de RAM minimum, orientation support client). Voir `docs/decisions/outil-ticketing.md`.

**Taxonomie** : 12 catégories, 3 types (incident, demande de service, information), 4 priorités, 6 équipes déduites par règles de routage. Référence unique : `config/taxonomy.yaml` ; docs : `docs/taxonomie.md`, `docs/conception-tri.md`.

**Corpus** (assemblé le 2026-11-03, PR #49) : 6 000 messages (2 882 publics traduits, 3 118 générés, soit 52 %), soit 5 105 en entraînement et 895 en validation (stratifié, quasi-doublons du même côté) ; 457 tickets réels tasksource découpés en **319 de test et 138 de réglage** (#54, PR #56 ; catégories de moins de 20 vrais tickets entièrement au test ; score indicatif pour `security` et `workstation`) ; convention unique de balises (`src/data/tags.py`) ; test généré de 180 tickets (`backup`, `procurement`, `admin_billing`, optimiste) ; 50 tickets relus par le développeur (94 % d'accord, jeu de référence humain hors dépôt) ; 1 500 alertes générées. `scripts/assemble_corpus.py` les produit dans `data/processed/corpus/`. **Écart important** : un modèle simple obtient un macro-F1 de 0,89 en validation contre 0,30 sur les vrais tickets ; ne jamais annoncer le score de validation ; suite dans #50. Traduction OPUS-MT sur CPU. Aucun jeu de données dans le dépôt. Plan B ponctuel : Kaggle / Colab (données publiques, notebook versionné), jamais pour le modèle livré. Voir `docs/donnees/corpus.md`.

**Stack** : Python 3.12 (uv), FastAPI, PostgreSQL 18 (modèle Merise : `docs/donnees/modele-donnees.md` ; pgvector écarté, piste d’évolution), PySpark / Spark SQL sur Parquet (dans Docker), DVC, MLflow, Evidently, pytest, GitHub Actions, Prometheus + Grafana, Loki, **React** pour le front.

## Décisions encore ouvertes

Ne pas trancher sans en discuter avec le développeur :
- Seuil de confiance de l'automatisation (à fixer après l'évaluation du modèle) ; niveaux de gravité Meraki à compléter
- Hébergeur de pré-production
- Ergonomie et design du front (à débattre ensemble, le développeur débute en React)

## Organisation du travail

- **Rôles** : Opus planifie, découpe en **Issues GitHub** (critères d'acceptation + compétence visée), relit les PR et tient la doc à jour. Sonnet code une Issue par branche et ouvre une PR ; depuis le sprint 3, une PR peut regrouper des Issues liées (un `Closes #N` par Issue) et commence par un résumé des points à lire en priorité, pour livrer plus par validation sans alourdir la relecture. Le développeur décide et **lit chaque PR avant fusion** : il doit pouvoir la défendre seul devant le jury.
- **GitHub** : Opus gère les relectures (commentaire de contrôle référentiel sur la PR), la fusion (après le « ok » du développeur), le Project et la fermeture des Issues. Chaque PR contient `Closes #N`.
- **Agents Sonnet** : Opus les lance lui-même (outil Agent, `model: sonnet`, `isolation: worktree`), sur demande du développeur, une Issue par agent. Ils travaillent toujours dans un worktree, jamais dans le dossier principal. Le prompt rappelle : lire CLAUDE.md, traiter l'Issue #N, tests verts, PR avec `Closes #N`.
- **Pilotage agile** : GitHub Projects (backlog, kanban, burn-up). Ces traces servent de preuves pour C16.
- **Veille** : 1 h par semaine le week-end, agrégateur FreshRSS (`tools/freshrss/`, sources dans `docs/veille/sources.opml`), synthèses dans `docs/veille/AAAA-MM-JJ.md` à ajouter à la nav. Une information qui impose une action devient une Issue.
- **Petits pas** : une fonctionnalité à la fois, testée, commitée. Pas de gros refactor non demandé.
- **Tests** : toute logique de données ou de modèle a ses tests pytest.
- **Sécurité** : OWASP par défaut (validation des entrées, authentification des API, pas de secrets en dur).

## Façon d'échanger

- **Langue** : échanger en français. Code, variables et noms de fichiers en anglais. Documentation (README, docs/) en français, car destinée au jury.
- **Pédagogie** : expliquer brièvement *pourquoi* chaque choix et mentionner l'alternative écartée. Préférer un code simple et lisible à un code astucieux. Expliquer davantage tout ce qui touche au front.

## Journal de projet

`JOURNAL.md` sert de matière première aux rapports (pilotage, choix techniques, incident E5). **Quand une décision est prise ou un bug significatif résolu, proposer une entrée** :

```
## AAAA-MM-JJ — Titre court
**Type** : décision | bug | incident
**Contexte** : …
**Choix / Cause** : …
**Raison / Résolution** : …
```

Les bugs sont documentés avec symptôme, logs pertinents et résolution : l'un d'eux servira d'incident E5.

## Mémo oral

Dépôt privé séparé `timdazayous/memo-oral-simplon`, cloné dans `../memo-oral-simplon/`. Il contient des fiches question / réponse / alternative écartée / où regarder, classées par thème. **Opus l'alimente à chaque décision et à chaque PR relue**, y compris pour les petits choix (options de configuration, détails de sécurité…). Le JOURNAL garde les décisions pour le rapport ; le mémo garde tous les détails pour l'oral.

## Routage

Ne charger que ce qui sert la tâche en cours, pour préserver le contexte.

| Tâche | Où regarder |
|---|---|
| Planifier une Issue ou contrôler une PR / un livrable | Skill **`referentiel`** (`.claude/skills/referentiel/`) : ne charger que le bloc E1–E5 concerné |
| Formulation exacte d'un critère | `referentiel/*.pdf` (local, non versionné ; lisible avec `pdftotext -layout`) |
| Historique des décisions | `JOURNAL.md` |
| Cours et TP de la formation | Dossiers frères dans `../` (ex. `docker-compose-prometheus-grafana`, `loki`, `uptime_kuma_init`, `EvidentlyAI_Tuto_Kim`, `TUTO_PG_VECTOR`, `Tuto_PySpark`, `TUTO_SELENIUM`, `Securite_JWT`, `SPHINX_INIT`, `Projet_AGILE`, `Projet_3_0_Prefect_MLFactory`, `HashicorpVault`, `tuto-traefik`) : lire seulement celui qui concerne la tâche, et préférer les outils déjà vus en formation à confort égal |

**Règle** : toute Issue créée passe par la skill `referentiel` (mode planification), et toute PR est relue avec elle (mode contrôle).

Autres skills (RGPD, front accessible, MLOps…), plugins et serveurs MCP : **à définir ensemble**, puis à référencer ici.

## Priorités actuelles

Le backlog fait foi : **GitHub Project « Triage IA MSP — Pilotage »** (https://github.com/users/timdazayous/projects/2, public). Sprints de 2 semaines depuis le 2026-10-06. Jalons : « Phase 1 — Cadrage et fondations » (→ 2026-11-02), « Phase 2 — Données (E1) » (close le 2026-12-25), « Phase 3 — Service IA et modèle (E2, E3) » (→ 2027-02-08). **En début de séance, faire le point** avec `gh pr list`, `gh issue list` et l'état du Project plutôt que de se fier à ce résumé.

État au 2026-10-21 :
- **Sprint 1** (6 → 19 octobre) : terminé, 15 points sur 18. Compte rendu : `docs/sprints/sprint-01.md`.
- **Sprint 2** (20 octobre → 2 novembre) : **toutes les Issues terminées** (#22 GLPI en Docker, #5 cadrage, #6 taxonomie et conception du tri, #27 inventaire des jeux publics, #8 première synthèse de veille). Revue et rétrospective à faire le 2 novembre dans `docs/sprints/sprint-02.md`.
- **Sprint 3** (3 → 16 novembre) : planifié le 2026-11-07. #52 injection GLPI (API v2) et #53 extraction SQL pseudonymisée terminées le 2026-11-08 (PR #57 : compte `glpi_reader`, 300 tickets extraits dans `data/raw/glpi/`, clé de pseudonymisation dans `.env` et le gestionnaire de mots de passe du développeur), #54 terminée le 2026-11-08 (PR #56), #35 Zensical terminée (PR #60), #58 entités GLPI sans nom résolue le 2026-11-16 (PR #61 : droit Modifier sur les entités ; GLPI réinjecté, 300 tickets dans 60 entités nommées ; incident **de réserve**, l'incident E5 présenté sera un incident de l'API en pré-production détecté par une alerte, décision du 2026-11-29). Reste ouverte #59 masquage des noms absents de GLPI (avant tout vrai ticket et tout envoi à Groq). Sprint 3 : 39 points terminés ; sprint 4 (17 → 30 novembre) sans activité (développeur malade puis pris par l'alternance). Comptes rendus : `docs/sprints/sprint-03.md` et `sprint-04.md`, ce dernier pour le sprint interrompu.
- **Sprint 5** (1er → 14 décembre), planifié le 2026-11-30 : #62 et #63 big data (une PR), #55 veille automatisée (brouillon par l'IA, avis rédigé par le développeur), #59 masquage des noms, #64 rotation du mot de passe de la base GLPI (avec le développeur). Semaine de formation du 30 novembre au 4 décembre : journées entières disponibles. Jalon Phase 2 maintenu au 13 décembre, point à la fin du sprint. Pas de synthèse de veille depuis le 2026-10-21 : les semaines manquées sont notées, jamais antidatées.
- **Backlog** : #15 tri automatique de la veille (optionnel), #24 réévaluer GLPI 12, #30 benchmark des modèles de décision (phase 3), #31 exigences AI Act.
- **Avancement du sprint 5 au 2026-12-01** : terminées #55, #59, #62, #63 (500 000 tickets mesurés, PR #74), #68, #71, #76 (base PostgreSQL 18.6, PR #77), #78 (registre RGPD, PR #79) ; modèle Merise co-construit (PR #75). #73 terminée (PR #81, scraping Windows : dates sans ambiguïté, source en échec exclue). #82 terminée (PR #83) : 383 023 tickets du MSP importés en 41 s (jeux publics non importés, corpus d'entraînement), 60 clients et 360 demandeurs fictifs, identités chiffrées AES-256-GCM (`DB_ENCRYPTION_KEY` dans `.env` et le gestionnaire de mots de passe du développeur), doc `IMPORT.md` à la racine. #86 et #84 terminées (PR #88) : socle de l'API (FastAPI, SQLAlchemy ORM sur le schéma SQL, JWT et Argon2id, comptes client pour OWASP API1), migrations suivies (34 tables), jouées sur la base du poste ; 5 comptes de démo (mots de passe dans le gestionnaire du développeur). Restent #64 (rotation du mot de passe GLPI, avec le développeur) ; backlog : #80 (purge des cas oubliés), #85 (synthèses de veille dans la base de connaissances GLPI, idée du développeur, optionnel). GLPI ré-extrait avec masquage des noms (308 `[NAME]`), agrégation relancée : 391 953 tickets.
- **2026-12-02** : #87 terminée (PR #89) : 20 endpoints en lecture seule, 404 entre entreprises (OWASP API1), pagination ramenée à 100 et signalée, période des statistiques réglable (`STATS_MAX_PERIOD_DAYS`), migration 005 (index), accès direct documenté. **C4 et C5 couverts.**
- **2026-12-02 (suite)** : migration 005 jouée, API essayée (captures C5 dans `media/captures/c5-api/`). #80 terminée (PR #90, migration 006 à jouer par le développeur), durées de conservation validées. User stories écrites (`docs/specifications/user-stories.md`, PR #104 ; Issues #91 à #101 et #106 (écran d'administration, décision du développeur), label `user-story`, champ MoSCoW du Project `PVTSSF_lAHOAJG3HM4Bl-ZbzhsVsOQ` : Must `d4aa5797`, Should `3031b755`, Could `f3715f2d`) ; Taiga écarté. #102 terminée (PR #105 : API en conteneur, Uptime Kuma, test de panne réussi, notifications reportées à l'E5), #103 purge du texte masqué à 5 ans (backlog).
- **État au 2026-12-31** (fait foi sur les lignes ci-dessus) : jalons des phases 1 et 2 clos. Sprint 6 terminé (`docs/sprints/sprint-06.md`), sprint 7 (29 décembre → 11 janvier) créé. GLPI 11.0.14 et mot de passe changé (#64, #107), Zensical 0.1.6 (#108), #110, #112, #114 (31 endpoints, migration 007 jouée le 31 décembre, journal d'administration gardé 1 an) et #120 terminées. À faire : **#125 (mots de passe en langage courant) avant tout envoi à Groq**, #126 (réinitialiser et réactiver un compte, erreur 500), #127 (FreshRSS et Zensical, à partir du 7 janvier), #128 (baisse des avis du CERT-FR), puis phase 3 : benchmark C7, #50. **Quota gratuit de Groq mesuré le 31 décembre : 100 requêtes par jour et 8 000 tokens par minute, par modèle.** Rapport E1 assemblé en Word dans le mémo (`rapports/build_e1.py`).
- **Veille, ordre d'une séance** : lots de 4 à 6 articles avec Gemma, sans `--mark-read` ; synthèse validée par le développeur ; puis `--since … --until … --mark-read-only`.
- **Ensuite** : rapport E1, rédigé en Markdown dans le mémo et relu section par section, puis reporté dans le template .docx du formateur (`referentiel/E1 template (1).docx`). Les templates E1 à E5 fixent le plan des rapports : les relire avant chaque rapport. Suivi critère par critère : `../memo-oral-simplon/suivi-referentiel.md` (manques : veille hebdomadaire, DVC, wireframes, diagramme de flux, benchmark principal C7).

- GLPI démarré le 2026-11-07 : compte Super-Admin personnel, les 4 comptes par défaut désactivés, `glpi-system` conservé. Reste à passer l'interface en français. Captures locales dans `media/` (ignoré par Git).
En attente du développeur :
- Mettre à jour Ollama (`winget upgrade Ollama.Ollama`, cible ≥ 0.40.7) et FreshRSS (`pull` puis `up -d`).
- Décidé le 2026-10-21 : source FreshRSS 1.30.2 conservée ; #31 réduite à la mention « généré par IA » (1 point), formation et chaîne de valeur en point de vigilance dans `docs/cadrage.md` ; migration vers Zensical après le 5 novembre (#35, repli Material épinglé), #13 fermée.
- Sprint 3 avancé le 2026-10-21 (quota) : #13 terminée (PR #33), #26 terminée (PR #34, générateur `src/data/`). Restent #29 (avec le développeur, charge CPU) et #35 (après le 5 novembre).
- #36 (site sans Google Fonts, RGPD, ajoutée au sprint 2) : terminée (PR #37).
- #29 terminée le 2026-10-24 : 8 939 tickets traduits en 4 h 00 (local, `data/raw/public/*_fr.jsonl`). Suite dans #46, terminée le 2026-11-07 (PR #51) : relecture des 50 tickets, 94 % d'accord sur la catégorie, règles de taxonomie précisées. Prochaine étape : #50 (écart avec les vrais tickets, qui vient des textes et non des étiquettes).

- **Sources de données** (spécification validée le 2026-10-23, `docs/donnees/specifications-extraction.md`) : fichier = jeux publics (#29) ; API REST = endoflife.date (#41, terminée) + CERT-FR par son API JSON (#42, terminée) ; base de données = MariaDB de GLPI ; scraping = problèmes connus Windows sur Microsoft Learn (#45, terminée ; aucun contenu Microsoft versionné, conditions d'utilisation) ; big data = Parquet + Spark, ~500 000 tickets sur 3 ans (décision du 2026-11-30, #62 et #63). L'API de GLPI sert à l'injection, pas comptée comme source. Le développeur pourra proposer d'autres sources de scraping plus tard.
- **Rôle du LLM** (2026-10-23) : réévaluation de la priorité des tickets ouverts sur message client lié ; résumé IA en option dans l'interface ; suggestion de résolution écartée. Adapter `scripts/llm_poc.py` en phase 3.
- **Skill `referentiel`** : volontairement hors du dépôt public (règle `referentiel/` du `.gitignore`), sauvegardée dans `../memo-oral-simplon/skill-referentiel/` : resynchroniser après chaque modification.

Labels : `E1-donnees` à `E5-production`, `transverse`, `pour:sonnet` (prête à coder), `pour:tim` (action ou décision du développeur), `decision`, `optionnel` (bonus abandonnable sans impact sur le référentiel).

## Aide-mémoire technique

- **Poste Windows** : `python` n'est pas dans le PATH, toujours passer par `uv run` ; les avertissements Git LF/CRLF sont sans conséquence ; les chemins trop longs du dossier temporaire peuvent bloquer une suppression.
- **GitHub Project** (pour `gh project item-edit`) : projet `PVT_kwHOAJG3HM4Bl-Zb` ; champ Status `PVTSSF_lAHOAJG3HM4Bl-ZbzhkpKRg` (Backlog `df7afd10`, À faire `85453a66`, En cours `b9e5c00b`, En revue `256d054b`, Terminé `ddb9dee6`) ; champ Sprint `PVTIF_lAHOAJG3HM4Bl-ZbzhkpKWE` (Sprint 1 `8a375d0e`, Sprint 2 `0ec3ef90`, Sprint 3 `be9d1486`, Sprint 4 `423214b5`, Sprint 5 `5ede5354`, Sprint 6 `4be75d8b`, Sprint 7 `d1c682df` ; ajouter les itérations suivantes dans l’interface, jamais par l’API qui réécrit tout le champ) ; champ Estimation `PVTF_lAHOAJG3HM4Bl-ZbzhkpKWA`. Les workflows du Project passent les Issues fermées en « Terminé », mais vérifier.
- **Après fusion d'une PR d'agent** : `git switch main && git pull`, puis `git worktree remove .claude/worktrees/<agent>` et suppression des branches locales. Si « Filename too long » : `cmd /c 'rd /s /q "\\?\C:\...\.claude\worktrees\<agent>"'` (préfixe `\\?\` pour les chemins longs) puis `git worktree prune`. Attendre la fin de la CI avant `gh pr merge` (sinon « Base branch was modified »).
- **Relecture d'une PR d'agent** : vérifier soi-même les affirmations importantes (licences, versions, reproduction d'un bug) avant de les reprendre ; poster le contrôle référentiel en commentaire ; mettre à jour JOURNAL et mémo oral après fusion.
- **Mesures sur le poste** : surveiller CPU et RAM pendant tout traitement lourd (Ollama, traduction, Spark) et arrêter si la RAM libre passe sous ~1 Go.
