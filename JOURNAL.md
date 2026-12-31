# Journal de projet

## 2026-10-06 — Structure initiale du dépôt
**Type** : décision
**Contexte** : démarrage du projet, besoin d'une arborescence qui reflète les blocs du référentiel (données, service IA, modèle, application).
**Choix / Cause** : dossiers `src/{api,classifier,llm,data}`, `tests/`, `docs/`, `data/`, `models/`, `scripts/` ; données et modèles exclus de Git (à versionner plus tard avec DVC) ; secrets uniquement dans `.env`, avec `.env.example` maintenu à jour.
**Raison / Résolution** : séparer le classifieur maison (E3) du service LLM externe (E2) dès la structure, pour ne pas les fusionner ; éviter toute fuite de secrets ou de données personnelles dans l'historique Git.

## 2026-10-06 — Orientations techniques et organisation
**Type** : décision
**Contexte** : lecture du référentiel (E1 à E5) et cadrage avant le développement.
**Choix / Cause** : front en React ; environnement local complet en `docker compose` + pré-production gratuite allégée (API, front, Postgres) ; documentation projet avec MkDocs et API documentée en OpenAPI ; mots de passe hachés en Argon2id, données personnelles pseudonymisées (HMAC) ou chiffrées, secrets des tickets masqués à l'import ; pilotage dans GitHub Projects ; veille hebdomadaire lancée dès le début.
**Raison / Résolution** : chaque choix répond à des critères explicites (pré-production C15/C19, OpenAPI C5/C9, doc accessible transverse, RGPD C4, agile C16, veille C6). Alternatives écartées : Sphinx (plus lourd que MkDocs) ; hébergement gratuit de toute la stack (impossible, et non exigé).

## 2026-10-06 — Référentiel exclu du dépôt public
**Type** : décision
**Contexte** : le dépôt GitHub est public ; les PDF du référentiel Simplon sont des documents de formation.
**Choix / Cause** : dossier `referentiel/` ajouté au `.gitignore`.
**Raison / Résolution** : ne pas rediffuser de documents dont la diffusion publique n'est pas prévue ; ils restent consultables en local.

## 2026-10-06 — Mise en place du pilotage agile
**Type** : décision
**Contexte** : C16 exige un backlog, un kanban et un burndown disponibles tout au long du projet.
**Choix / Cause** : Scrum adapté à un développeur seul, sprints de 2 semaines ; GitHub Project lié au dépôt (statuts Backlog, À faire, En cours, En revue, Terminé ; champs Estimation en points et Sprint) ; jalons par phase ; labels par épreuve. Backlog initial de 8 Issues rédigées avec la skill `referentiel` (critères d'acceptation issus du référentiel).
**Raison / Résolution** : outil gratuit et intégré au dépôt, qui relie Issues, PR et CI. Alternatives écartées : Trello ou Jira (outil séparé du code, liens Issue/PR moins directs).

## 2026-10-07 — Outil de ticketing : GLPI
**Type** : décision
**Contexte** : l'outil de ticketing simule le SI du MSP et fournit deux sources de données (API REST, SQL direct). Le développeur n'avait utilisé ni GLPI ni Zammad.
**Choix / Cause** : GLPI 11 en Docker (images officielles, base MariaDB).
**Raison / Résolution** : plus proche du métier d'un MSP (ITIL, parc, contrats, matrice urgence × impact) ; nettement plus léger que Zammad, qui exige au moins 4 Go de RAM à cause d'Elasticsearch (argument d'éco-responsabilité et de faisabilité sur un poste qui fait aussi tourner Spark et le monitoring) ; source MariaDB distincte de la base PostgreSQL du projet. Alternative écartée : Zammad. Comparaison complète dans `docs/decisions/outil-ticketing.md`.

## 2026-10-07 — Organisation de la veille
**Type** : décision
**Contexte** : C6 exige une veille d'au moins 1 h par semaine, tracée, avec un outil d'agrégation cohérent avec les sources et le budget.
**Choix / Cause** : trois thématiques liées au projet (services LLM et modèles légers, réglementation IA et données, outils/sécurité/accessibilité) ; 14 sources évaluées selon une grille de fiabilité ; agrégateur FreshRSS auto-hébergé en Docker (`tools/freshrss/`) ; séance d'1 h le week-end ; synthèses publiées sur le site de documentation.
**Raison / Résolution** : FreshRSS est libre, gratuit, rafraîchit les flux automatiquement et s'intègre à la stack Docker. Alternatives écartées : Inoreader (offre gratuite avec publicité, flux à rafraîchir manuellement d'après l'expérience du développeur), Feedly (tri limité en gratuit).

## 2026-10-10 — Volume de la veille et aide au tri optionnelle
**Type** : décision
**Contexte** : dès la première séance, le volume d'articles remontés par FreshRSS dépasse ce qu'une heure permet de trier : les archives sont importées au premier abonnement, et certaines sources sont très prolifiques (CERT-FR couvre tous les logiciels ; le flux complet de Simon Willison publie environ 40 billets par semaine).
**Choix / Cause** : réduire le volume avec les fonctions natives de FreshRSS (archives de plus de 7 jours marquées comme lues, filtre d'action sur CERT-FR limité aux composants du projet, flux « articles de fond » pour Simon Willison) ; annoter les articles pendant les séances (favori = pertinent). Ajout au backlog d'une aide au tri par classifieur (Issue #15), explicitement **optionnelle**.
**Raison / Résolution** : les filtres natifs suffisent à rendre la veille tenable, donc C6 ne dépend pas du classifieur. L'aide au tri est retenue comme bonus parce qu'elle répond à un besoin réel, réutilise la démarche du projet (annotation humaine, classifieur, évaluation) et fournit un cas mesuré au benchmark (C7). Si le temps manque, elle est abandonnée sans impact sur le référentiel.

## 2026-10-10 — Première mesure réelle du service LLM
**Type** : décision
**Contexte** : après la fusion du client LLM (#4, PR #18), mesure réelle de Groq et d'Ollama sur le poste de développement, avec relevé du processeur et de la mémoire toutes les 2 secondes.
**Choix / Cause** : Groq (`openai/gpt-oss-20b`) confirmé comme fournisseur principal : 739 ms en moyenne sur 6 appels, aucun échec, charge négligeable sur le poste. Modèle de secours Ollama : `gemma3:4b` (13 s par réponse une fois chargé) à la place de `qwen3:4b`, qui dépasse le délai de 60 s sur CPU. Le repli reste désactivé par défaut.
**Raison / Résolution** : `qwen3:4b` est un modèle à raisonnement, trop lent sur CPU, et sa charge a fait tomber la RAM libre à 826 Mo. `gemma3:4b`, sans raisonnement, répond dans le délai avec une charge acceptable. Détails dans `docs/service-llm.md`, section « Résultats de mesure ».

## 2026-10-10 — Délai dépassé réessayé six fois avec Ollama
**Type** : bug
**Contexte** : pendant la mesure, `scripts/llm_poc.py 3 --provider ollama` avec `qwen3:4b` n'a pas terminé en plus de 10 minutes.
**Choix / Cause** : symptôme reproduit avec un seul appel et sans nouvelle tentative : `error=APITimeoutError` au bout de 62 s. Le client classe le délai dépassé parmi les erreurs transitoires : il le réessaie jusqu'à 6 fois, avec backoff, soit environ 7 minutes de blocage par appel.
**Raison / Résolution** : en cours, suivi dans l'Issue #19 (pistes : ne pas réessayer un délai dépassé comme une erreur 429, délai configurable par fournisseur, test dédié). Contournement immédiat : modèle de secours `gemma3:4b`. Candidat à l'incident documenté de l'épreuve E5.

## 2026-10-19 — Résolution du bug #19 (délai dépassé)
**Type** : bug
**Contexte** : suite de l'entrée du 2026-10-10. Le client LLM réessayait un délai dépassé jusqu'à 6 fois, ce qui bloquait un appel à Ollama environ 7 minutes.
**Choix / Cause** : bug reproduit par un test (commit `3922c61` : 2 tests en échec sur le code d'origine, vérifiés en relecture), puis corrigé : `APITimeoutError` est intercepté avant les erreurs réessayées et passe directement au repli ; délai configurable par fournisseur (`GROQ_TIMEOUT_SECONDS=30`, `OLLAMA_TIMEOUT_SECONDS=120`). Les erreurs 429, 5xx et de connexion gardent le retry avec backoff.
**Raison / Résolution** : un modèle trop lent restera trop lent, donc réessayer ne fait que multiplier l'attente. Un délai par fournisseur reflète des temps de réponse très différents (moins d'une seconde pour Groq, plus de 10 s pour un modèle local sur CPU). Validation : 40 tests verts, couverture de `src/llm` à 100 %, CI verte. Correction livrée par la PR #21, incident documenté dans `docs/incidents/2026-10-10-delai-depasse-ollama.md`.

## 2026-10-19 — GLPI 11.0.11 plutôt que GLPI 12
**Type** : décision
**Contexte** : pendant le développement du déploiement Docker de GLPI (#22, PR #23), l'agent a constaté que l'image `glpi/glpi:latest` pointait déjà sur GLPI 12.0.0, publié le 2026-10-18. Vérifié en relecture sur Docker Hub : la version 11.0.11 a été publiée le même jour, la branche 11 reste donc maintenue.
**Choix / Cause** : rester sur **GLPI 11.0.11**, avec un tag d'image épinglé (`glpi/glpi:11.0.11`, `mariadb:10.11.19`) plutôt que `latest`. Réévaluation de la 12 suivie dans l'Issue #24.
**Raison / Résolution** : une version x.0.0 publiée la veille présente le plus de risques de régression ; la documentation de l'API v2 et les retours de la communauté portent sur la 11 ; épingler les tags garantit que l'installation reste reproductible (C4) même quand `latest` change. Alternative écartée : GLPI 12.0.0, à réévaluer après une ou deux versions correctives grâce à la veille.

## 2026-10-20 — Note de cadrage validée
**Type** : décision
**Contexte** : C1 attend une présentation complète du projet (acteurs, objectifs, environnements et contraintes, budget, organisation, planification) et C14 un besoin formulé de façon vérifiable.
**Choix / Cause** : note de cadrage rédigée par l'assistant et validée par le développeur (`docs/cadrage.md`) : volumétrie estimée à 250-450 tickets et alertes par jour, cinq indicateurs chiffrés (cibles provisoires, à confirmer après la baseline), budget réel nul et estimation de production à partir des tokens mesurés, cinq risques, feuille de route en cinq phases (fonctionnalités terminées vers la fin du premier trimestre 2027, finitions et répétitions d'avril à juin).
**Raison / Résolution** : la volumétrie a été validée à partir de l'expérience terrain du développeur en MSP. La feuille de route privilégie un calendrier réaliste plutôt qu'optimiste : elle est revue à chaque fin de sprint, selon la vélocité mesurée.

## 2026-10-20 — Taxonomie et conception du tri
**Type** : décision
**Contexte** : la taxonomie conditionne la labellisation, le générateur de données et le classifieur. En la discutant, une question de conception est apparue : tout confier au modèle, ou mieux concevoir l'amont (canaux d'entrée, règles) pour lui simplifier le travail.
**Choix / Cause** : combiner règles et modèle. Le canal d'entrée est une information connue à l'arrivée (jamais prédite) et sert d'indice au modèle. Les alertes de supervision, structurées, sont classées par règles (type de contrôle → catégorie, gravité harmonisée par outil → priorité). Le modèle traite le texte libre et prédit trois étiquettes : catégorie (12, dont `procurement` et `admin_billing` ajoutées), type (incident, demande de service, demande d'information) et priorité (P1 à P4). L'équipe (6, dont commandes et gestion de compte) est déduite par des règles de routage ordonnées. Référence unique : `config/taxonomy.yaml`.
**Raison / Résolution** : le modèle n'est utilisé que là où il apporte de la valeur (texte libre, clients qui se trompent de canal), ce qui le rend plus facile à bien entraîner sur CPU et réduit la consommation. Les règles sont fiables et explicables pour les alertes structurées. Les demandes d'information sont un type, pas une catégorie. Les équipes reprennent l'organisation réelle d'un MSP, selon l'expérience du développeur. Alternatives écartées : tout confier au modèle (il devinerait ce que l'on sait déjà) ; multiplier les files d'entrée sans modèle (les clients se trompent de canal).

## 2026-10-20 — Automatisation du tri et intervention humaine ciblée
**Type** : décision
**Contexte** : la première version de la conception du tri prévoyait que le technicien valide chaque proposition. Le développeur a décrit le workflow réellement en place dans le MSP qu'il connaît : création automatique des tickets quand les informations sont complètes, mails non reconnus laissés aux techniciens, mails liés à un ticket ajoutés en note, revue humaine des hausses de priorité, canal dédié aux urgences. Sa limite : reposant uniquement sur des règles, il laisse une partie des mails clients non traités.
**Choix / Cause** : le système crée et classe automatiquement les tickets quand la confiance est suffisante (règle de supervision ou modèle au-dessus d'un seuil). Les cas incertains vont dans une file d'exceptions, avec une proposition pré-remplie ; les hausses de priorité passent en revue humaine ; les tickets P1 sont notifiés dans un canal dédié. L'apprentissage exploite ce que font déjà les techniciens (exceptions traitées, décisions de revue, corrections après coup dans l'outil de ticketing), sans saisie supplémentaire. Le principe « l'outil n'agit jamais seul » devient : aucune action sur les systèmes des clients ni réponse automatique, création de tickets automatisée quand c'est sûr.
**Raison / Résolution** : l'objectif du commanditaire est de réduire le traitement manuel ; une validation systématique irait à l'encontre de cet objectif. La couche d'IA étend le workflow existant à base de règles au texte libre qu'il ne sait pas traiter. Nouvel indicateur : taux d'automatisation (cible provisoire ≥ 70 %), à la place du temps de tri.

## 2026-10-20 — Règle de routage des incidents critiques
**Type** : décision
**Contexte** : la règle de routage n°4 envoie tout incident P1 (hors sécurité, commandes et administratif) à l'équipe Systèmes et réseau, y compris un incident critique sur la messagerie, qui relèverait sinon de Cloud et collaboration.
**Choix / Cause** : règle conservée telle quelle.
**Raison / Résolution** : les incidents P1 sont rares et demandent le niveau d'expertise le plus élevé ; distinguer les cas selon le service concerné ajouterait de la complexité pour un cas marginal. La règle sera affinée si les corrections des techniciens montrent qu'elle se trompe souvent.

## 2026-10-20 — Corpus fondé sur des données publiques
**Type** : décision
**Contexte** : pour éviter que le modèle apprenne le style du générateur, le jeu de test doit être rédigé différemment des données d'entraînement. Rédiger 50 à 100 tickets à la main coûterait trop de temps au développeur, déjà pris par la veille.
**Choix / Cause** : base principale du corpus constituée de jeux de données publics, traduits en français si nécessaire ; générateur aligné sur leur format, qui comble les manques (alertes de supervision, administratif, mauvais canal, messages liés à un ticket, données personnelles fictives). Le développeur relit les étiquettes d'environ 50 tickets du jeu de test au lieu de les rédiger. Proportions par défaut du générateur validées. Inventaire des jeux publics préalable (#27).
**Raison / Résolution** : des textes écrits par de vraies personnes donnent des formulations plus naturelles ; relire une étiquette est bien plus rapide que rédiger un ticket, tout en gardant un regard métier sur le jeu de test. La traduction devient une étape d'homogénéisation des données (C3). Répartition précise à fixer après l'inventaire.

## 2026-10-20 — Répartition du corpus après l'inventaire des jeux publics
**Type** : décision
**Contexte** : l'inventaire (#27, `docs/donnees/jeux-publics.md`) n'a trouvé aucun jeu ouvert en français. Licences vérifiées en relecture sur Hugging Face. La base la plus volumineuse (Tobi-Bueck, CC BY-NC 4.0) est elle-même synthétique ; seul tasksource (CC BY 4.0, 2 229 tickets) contient de vrais tickets anonymisés. Cela nuance l'entrée précédente : le gain de « textes rédigés par de vraies personnes » vient surtout du jeu de test.
**Choix / Cause** : entraînement et validation sur environ 6 000 messages en texte libre (60 % publics traduits, principalement Tobi-Bueck ; 40 % générés) ; test externe sur environ 650 tickets tasksource traduits ; 50 tickets de référence relus par le développeur ; environ 1 500 alertes de supervision entièrement générées. Traduction en masse avec OPUS-MT (Apache-2.0, sur CPU) ; Groq réservé aux tickets relus. Aucun jeu de données versionné dans le dépôt public, seulement d'éventuels extraits traduits avec attribution. Plan B : traitements ponctuels lourds (traduction en masse, essai de CamemBERT) sur Kaggle ou Google Colab (offres gratuites), avec notebook versionné et uniquement des données publiques.
**Raison / Résolution** : le jeu de test composé de vrais tickets, rédigés autrement que les données d'entraînement, permet de vérifier que le modèle n'a pas seulement appris un style. La licence non commerciale de la base principale convient à un projet de démonstration : un déploiement réel exigerait un ré-entraînement sur des données utilisables commercialement (tickets du MSP, jeux sous licence ouverte). Le modèle livré reste entraînable sur CPU, car la CI doit le ré-entraîner (C13) : les GPU des plateformes en ligne ne servent qu'au plan B.

## 2026-10-21 — Périmètre des exigences de l'AI Act
**Type** : décision
**Contexte** : la première synthèse de veille a relevé deux articles de l'AI Act utiles au projet : l'article 50 (transparence : signaler un contenu généré par IA) et l'article 4 (maîtrise de l'IA : former les utilisateurs). L'Issue #31 prévoyait de les traiter tous les deux, avec une documentation de formation et le positionnement du projet dans la chaîne de valeur.
**Choix / Cause** : l'Issue #31 est réduite à la mention « généré par IA » sur chaque suggestion, critère d'acceptation de l'interface (1 point). La formation des techniciens et le positionnement dans la chaîne de valeur deviennent un point de vigilance du cadrage (section « Risques »), à évoquer à l'oral.
**Raison / Résolution** : la mention est une exigence concrète, testable et peu coûteuse, qui renforce aussi l'accessibilité de l'interface. Une formation n'a de sens qu'en cas de déploiement réel, hors du périmètre du projet ; la documenter comme vigilance montre que l'obligation est connue sans consommer du temps de développement.

## 2026-10-21 — Migration de la documentation vers Zensical
**Type** : décision
**Contexte** : Material for MkDocs, thème du site de documentation, atteint sa fin de vie le 5 novembre 2026 (note de version 9.7.7). Son successeur Zensical (même équipe, licence MIT) est en version 0.0.71, classée alpha. Un essai sur une copie du site (PR #33, résultats reproduits en relecture) montre qu'il lit le `mkdocs.yml` existant sans modification : build strict sans erreur, mêmes 19 pages, `lang="fr"`, lien d'évitement présent, build environ deux fois plus rapide et site deux fois plus léger.
**Choix / Cause** : migrer après le 5 novembre, avec la variante `classic` pour conserver l'apparence, après un contrôle d'accessibilité dans un navigateur (contraste, clavier, recherche en français). Repli : Material for MkDocs épinglé si la migration n'apporte pas de bénéfice suffisant.
**Raison / Résolution** : rester sur un outil sans maintenance finit par coûter plus cher, notamment en sécurité (la 9.7.7 corrigeait une faille XSS de la recherche). Le risque de l'alpha est limité : le site est petit, sans plugin autre que la recherche, la version sera épinglée et le retour en arrière ne demande que de changer la commande de build. Alternative écartée : rester sur Material sans échéance.

## 2026-10-21 — Générateur de tickets et d'alertes synthétiques
**Type** : décision
**Contexte** : le corpus prévoit environ 2 400 messages en texte libre générés et 1 500 alertes de supervision (#26, PR #34). Le générateur doit respecter la taxonomie, les proportions validées le 2026-10-20 et produire des données personnelles fictives pour tester la pseudonymisation.
**Choix / Cause** : générateur hors ligne à base de modèles de phrases, reproductible à graine égale, paramétré par `config/generator.yaml`. Les étiquettes et les règles (routage, supervision) sont lues dans `config/taxonomy.yaml`, jamais écrites en dur. Données personnelles repérables : domaines `.test` (RFC 2606), adresses IP de documentation (RFC 5737), champs `pii` et `contains_secret` sur chaque élément. Alertes en anglais comme les vrais outils, tickets en français. Écarts assumés : P3 47 % / P4 28 % au lieu de 45 / 30 (les messages liés plus urgents ne peuvent pas être P4), catégories administratives un peu surreprésentées (affinité du canal administratif). Correction en relecture : l'alerte d'annuaire LDAP passe de `accounts` à `infrastructure`.
**Raison / Résolution** : la génération est instantanée (0,2 s, 3,3 Mo) et ne sollicite pas le poste ; les tests (110, couverture 99 %) garantissent étiquettes valides, routage cohérent, proportions et présence des cas particuliers. La reformulation par LLM est écartée pour l'instant (coût en quota, reproductibilité) ; le risque d'apprentissage du style reste couvert par le test sur des tickets réels publics.

## 2026-10-21 — Classement des alertes d'échecs de connexion
**Type** : décision
**Contexte** : en relecture du générateur, l'alerte « trop d'échecs de connexion en 10 minutes » était classée `accounts`. Elle peut signaler une attaque par force brute comme un simple compte bloqué.
**Choix / Cause** : `security` par défaut (mot-clé `failed logon` ajouté aux règles de supervision) ; le technicien la bascule en `accounts` si sa vérification écarte l'attaque. Un compte isolé verrouillé, avec peu de tentatives, reste dans `accounts`. Règle ajoutée aux cas ambigus de la taxonomie.
**Raison / Résolution** : les deux erreurs n'ont pas le même coût : manquer une attaque est bien plus grave que faire corriger une catégorie. En pratique, l'outil de supervision ne déclenche cette alerte qu'au-delà d'un seuil (par exemple 10 échecs en 10 minutes) : sous ce seuil, c'est l'utilisateur bloqué qui ouvre un ticket, classé `accounts`. Le seuil de l'outil joue donc le rôle du nombre de tentatives proposé par le développeur. Les corrections des techniciens alimenteront le ré-entraînement.

## 2026-10-23 — Jeux publics : mesure de la traduction et correspondance des étiquettes
**Type** : décision
**Contexte** : la phase 1 de #29 (PR #38) récupère et nettoie trois jeux publics (licences vérifiées à chaque lancement) et mesure la traduction OPUS-MT sur 50 tickets : environ 1 s par ticket, CPU du processus ≤ 33 %, RAM libre minimale 2,7 Go, soit environ 1 h 20 pour les 4 873 tickets retenus. Constats : 1 603 tickets Tobi-Bueck déclarés en allemand sont en anglais ; Tobi-Bueck correspond mal à un MSP (21 % sans catégorie, `security` gonflée par un tag omniprésent, plusieurs catégories presque vides) ; certains termes techniques sont mal traduits (« Annuaire actif »). En relisant les tickets tasksource, la classe « Fileservice » s'avère composée surtout de demandes de droits sur des partages, « Support general » de créations de comptes, et « EOL » ne compte que 2 tickets.
**Choix / Cause** : traduction complète en local, de nuit, faisceau 4, avec un glossaire de termes protégés. Tobi-Bueck : seuls les tickets rattachés à une catégorie sont gardés, `security` est plafonnée ; le générateur comble les manques. tasksource : accès aux partages → `accounts` ; autres Fileservice → `infrastructure` ; fin de vie d'un système → catégorie de la ressource (`infrastructure` pour un serveur), sans nouvelle catégorie ; créations de comptes et onboarding → `accounts`, téléphones → `telephony` ; seuls les tickets vraiment flous et les 64 textes de langue indécidable sont exclus.
**Raison / Résolution** : la charge mesurée rend inutile le plan B Kaggle / Colab pour ce volume. Classer selon la taxonomie existante (droits d'accès dans `accounts`, ressource concernée pour les cycles de vie) garde des règles cohérentes avec celles des alertes ; une catégorie pour deux tickets n'aurait pas assez d'exemples pour être apprise. Garder les tickets récupérables par mots-clés préserve la taille du jeu de test, composé de vrais tickets. Alternative écartée : exclure toutes les classes ambiguës (perte d'un tiers du test).

## 2026-10-23 — Évaluation des catégories absentes du test externe
**Type** : décision
**Contexte** : après étiquetage (PR #39), le test externe tasksource (457 vrais tickets) ne contient aucun ticket `printing`, `backup`, `procurement` ni `admin_billing`. Deux options : faire rédiger une douzaine de tickets par le développeur, ou évaluer ces catégories sur des tickets générés. Par ailleurs, le tirage au hasard de 3 600 tickets d'entraînement réduisait encore les catégories rares.
**Choix / Cause** : ces quatre catégories sont évaluées sur des tickets générés, et le résultat est signalé comme optimiste dans le rapport. Les 7 682 tickets d'entraînement sont tous traduits (environ 3 h, de nuit) ; la répartition est choisie après traduction.
**Raison / Résolution** : le développeur a mis en place l'automatisation du tri dans son MSP mais ne traite pas lui-même ces tickets : des tickets qu'il rédigerait ne seraient pas plus représentatifs, et présenter honnêtement un score optimiste est préférable. Traduire tout rend la décision de répartition réversible sans retraduire.

## 2026-10-23 — Rôle du service LLM : réévaluation de la priorité
**Type** : décision
**Contexte** : la note de cadrage confiait au LLM la suggestion d'une piste de résolution, à partir des tickets résolus et de la documentation. En discutant des sources de données, le développeur a précisé que le besoin réel, dans son MSP, porte plutôt sur la priorité : un client écrit au sujet d'une alerte ou d'un ticket ouvert pour dire qu'il a absolument besoin de l'équipement à une date proche, et ce signal doit faire relever la priorité.
**Choix / Cause** : le LLM réévalue la priorité d'un ticket ouvert quand un message lié du client signale une urgence, une échéance ou un impact métier ; il renvoie une réponse structurée (escalade, priorité proposée, échéance, justification) soumise à la revue de priorité, où un humain décide. En option, il produit un résumé du ticket affiché dans l'interface du projet, avec la mention « généré par IA ». La suggestion de résolution est écartée et devient une piste d'évolution.
**Raison / Résolution** : la tâche est ancrée dans un workflow réel, déjà prévue dans la conception (revue de priorité), et relève vraiment d'un modèle de langage (comparer un message à un ticket, comprendre des dates relatives et un impact métier) ; elle reste distincte du classifieur, qui classe un texte isolé. Elle est mesurable : 800 cas publics étiquetés urgent ou non (`support-urgency`) et les messages liés du générateur. Le benchmark C7 compare Groq, Ollama et les modèles de décision sur cette tâche (#30). La suggestion de résolution demanderait des tickets résolus avec leur solution, une recherche de cas similaires et une évaluation difficile, pour 2 à 3 heures de travail par semaine. Le cadrage, le service LLM, la conception du tri, le README et CLAUDE.md sont mis à jour.

## 2026-10-23 — Cinq sources de données de types distincts
**Type** : décision
**Contexte** : le référentiel (C1) exige une extraction depuis cinq types de sources. GLPI devait en fournir deux (API REST et base de données), et aucune source de scraping n'était définie.
**Choix / Cause** : fichier = jeux publics Hugging Face (réalisé) ; API REST = API publique endoflife.date (dates de fin de support, sans clé, licence MIT) ; base de données = MariaDB de GLPI en SQL direct ; scraping = avis du CERT-FR (Licence Ouverte Etalab 2.0, `robots.txt` respecté) ; big data = historique Parquet interrogé avec Spark SQL. L'API de GLPI reste utilisée pour l'injection des tickets générés. Spécifications dans `docs/donnees/specifications-extraction.md` (PR #40).
**Raison / Résolution** : chaque source apporte une information utile au tri (cycle de vie des produits, avis de sécurité, historique) et deux types d'extraction ne reposent plus sur le même outil. Le scraping est justifié car le flux RSS du CERT-FR ne contient pas les systèmes affectés ni les CVE. Alternatives écartées : l'API NVD (recoupe le CERT-FR, quotas stricts sans clé), le scraping de forums de dépannage (conditions d'utilisation, données personnelles, sans apport pour un classifieur qui a besoin de tickets étiquetés), Selenium (pages statiques, inutilement lourd).

## 2026-10-23 — Correction de la source de scraping
**Type** : décision
**Contexte** : la spécification de l'extraction prévoyait de scraper les pages HTML des avis du CERT-FR, au motif que leur contenu détaillé n'était pas disponible dans le flux RSS. En relisant la PR #44, il est apparu que le CERT-FR publie une API JSON officielle, décrite en OpenAPI, avec les systèmes affectés déjà structurés. La vérification initiale avait porté sur le flux RSS, pas sur l'existence d'une API.
**Choix / Cause** : le CERT-FR est extrait par son API JSON (deuxième source de type API REST, en complément d'endoflife.date, #42). La source de scraping devient les pages publiques « Windows release health » de Microsoft Learn (problèmes connus des mises à jour Windows, #45). La skill `referentiel` reste hors du dépôt public et est sauvegardée dans le dépôt privé du mémo.
**Raison / Résolution** : scraper une page quand une API existe n'est pas justifiable, ni techniquement (structure fragile) ni face au jury. Les problèmes connus de Windows n'ont pas d'accès structuré gratuit (l'API Microsoft Graph exige un abonnement Microsoft 365), sont utiles à un MSP (vagues de tickets après une mise à jour) et leur `robots.txt` les autorise. Les conditions d'utilisation de Microsoft Learn n'autorisent qu'un usage personnel et non commercial, sans redistribution : aucun contenu Microsoft n'est versionné, même dans les tests, et la pré-production n'affichera que titres et liens. Leçon retenue : vérifier l'existence d'une API avant de spécifier du scraping.

## 2026-10-24 — Traduction complète des jeux publics
**Type** : décision
**Contexte** : traduction des 8 939 tickets publics retenus (7 682 d'entraînement, 457 de test externe, 800 sur l'urgence) en local, de nuit, avec OPUS-MT (faisceau 4, 4 threads, glossaire de 45 termes protégés).
**Choix / Cause** : exécution terminée sans erreur en 4 h 00, soit environ 1,6 s par ticket ; CPU du processus plafonné à un tiers de la machine, RAM libre jamais sous 4,7 Go, garde-fou mémoire jamais déclenché ; une seule balise d'anonymisation non restituée.
**Raison / Résolution** : la mesure confirme qu'aucune plateforme en ligne (Kaggle, Colab) n'était nécessaire. L'extrapolation faite sur 50 tickets avait sous-estimé la durée d'environ 30 % (faisceau plus large, textes plus longs) : pour les prochains traitements lourds, l'échantillon de mesure sera tiré au hasard dans tout le volume et réglé avec les paramètres définitifs.

## 2026-10-31 — Erreur d'étiquetage de la classe « Computer-Services »
**Type** : bug
**Contexte** : symptôme repéré en préparant la relecture des 50 tickets de référence : « Impossible d'imprimer » était étiqueté `workstation`, alors que le jeu de test était réputé ne contenir aucun ticket d'impression. Une recherche par mots-clés a montré que 30 des 37 tickets `workstation` parlaient d'imprimantes.
**Choix / Cause** : la classe d'origine « Computer-Services » avait été rattachée en bloc à `workstation` d'après son nom, et marquée douteuse, sans lecture de son contenu. Elle contient presque uniquement des demandes d'imprimantes et de copieurs (32 tickets sur 34). Une règle par mots-clés, en anglais, espagnol et portugais, les envoie maintenant en `printing` ; le reste garde `workstation`, marqué douteux.
**Raison / Résolution** : la taxonomie range l'impression dans `printing`. Le test externe contient donc 32 vrais tickets d'impression : seules `backup`, `procurement` et `admin_billing` restent évaluées sur des tickets générés. En contrepartie, `workstation` n'a plus que 5 tickets de test : son score sera peu fiable, ce qui doit être dit dans le rapport. Aucune retraduction : les étiquettes se recalculent depuis les étiquettes d'origine. Sans cette correction, un modèle qui classe bien une imprimante aurait été compté comme faux. Leçon : lire un échantillon de chaque classe avant de la rattacher, ce que la relecture de référence vise justement à contrôler.

## 2026-10-31 — Scraping des problèmes connus de Windows
**Type** : décision
**Contexte** : la cinquième source de type scraping vise les pages publiques « Windows release health » de Microsoft Learn (#45, PR #48). Le premier passage de relecture a relevé un calcul manuel de l'heure d'été et un script qui réussissait même si toutes les pages paraissaient vides.
**Choix / Cause** : BeautifulSoup sur 7 pages, délai entre les requêtes, lecteur de `robots.txt` écrit pour le projet, car celui de la bibliothèque standard de Python ignore les motifs `*` utilisés par Microsoft. L'heure passe par `zoneinfo` (`America/Los_Angeles`). Si toutes les pages sont vides, le script échoue avec le code 4 et ne touche pas à la sortie existante.
**Raison / Résolution** : essai réel : 25 problèmes en 14 secondes (15 résolus, 10 atténués, aucun ouvert) ; 372 tests passés. Selenium est écarté, car les pages sont statiques. Limites à assumer : le libellé d'un problème ouvert est supposé, testé sur du HTML fictif uniquement (un libellé inconnu arrête le script avec un message clair), et un même problème peut figurer sur plusieurs pages, à regrouper à l'agrégation. Aucun contenu Microsoft n'est versionné.

## 2026-10-31 — Répartition du corpus d'entraînement
**Type** : décision
**Contexte** : les 7 682 tickets publics traduits sont très déséquilibrés : ils couvrent mal `messaging`, `accounts`, `printing`, `backup` et `telephony`, et pas du tout `procurement` ni `admin_billing`. Un tirage au hasard aurait reproduit ce déséquilibre (#46).
**Choix / Cause** : pour chaque catégorie, `public = min(disponible, cible)`, et le générateur comble le reste. Estimation avant assemblage : environ 2 883 messages publics et 3 118 générés, soit environ 52 % de générés, contre 40 % prévus au départ.
**Raison / Résolution** : le modèle apprend sur la répartition voulue, et une catégorie abondante n'écrase pas les autres. En contrepartie, les données générées pèsent davantage ; le test externe sur de vrais tickets reste donc l'évaluation qui compte. Alternative écartée : tout le public plus un petit complément, qui aurait fait dominer `software` et `network`. Volumes réels à reprendre après l'assemblage.

## 2026-11-03 — Corpus assemblé, écart important avec les vrais tickets
**Type** : décision
**Contexte** : le corpus de classification est assemblé (PR #49, Refs #46). Il compte 6 000 messages : 5 103 en entraînement et 897 en validation, dont 52 % générés. S'y ajoutent un test externe de 457 vrais tickets tasksource et un test généré de 180 tickets pour `backup`, `procurement` et `admin_billing`. Il se reproduit octet pour octet et ne présente aucune fuite entre les jeux. En relisant la PR, un modèle simple (TF-IDF et régression logistique) a servi de contrôle.
**Choix / Cause** : le contrôle obtient un macro-F1 de 0,89 en validation, mais de 0,30 sur les vrais tickets. Le modèle reconnaît les phrases du générateur (100 % de réussite sur les générés de la validation) et distingue toujours un ticket public d'un ticket généré. Les vrais tickets sont beaucoup plus courts (médiane de 80 caractères contre 501 et 286), et les conventions de balises diffèrent d'une source à l'autre. Limiter la part de tickets publics change peu le score, et le généré seul fait mieux (0,40) : la répartition décidée n'est donc pas la cause principale.
**Raison / Résolution** : la PR est fusionnée, car l'assemblage est correct. L'écart est documenté dans `docs/donnees/corpus.md` et suivi dans l'Issue #50 : mesurer d'abord la part due aux étiquettes grâce à la relecture des 50 tickets, puis décider s'il faut réserver de vrais tickets au réglage, rapprocher le générateur des vrais tickets et unifier les balises. Aucun choix de corpus n'est tiré du test externe, pour qu'il reste indépendant. Leçon : un score de validation construit sur des données générées ne prouve rien sans un test sur de vrais tickets.

## 2026-11-07 — Premier démarrage de GLPI, commandes de la procédure en erreur
**Type** : bug
**Contexte** : premier démarrage réel de GLPI 11.0.11 et MariaDB 10.11.19 (#22), en suivant `docs/glpi.md`. Le fichier compose n'avait jusque-là été validé que par `docker compose config`.
**Choix / Cause** : `up -d` fonctionne, mais la commande suivante de la procédure, `docker compose -f infra/glpi/docker-compose.yml ps`, échoue : `error while interpolating services.db.environment.MARIADB_PASSWORD: required variable GLPI_DB_PASSWORD is missing a value`. Docker Compose relit les variables à chaque commande, même pour lister ou arrêter les conteneurs ; sans `--env-file .env`, il cherche le `.env` dans `infra/glpi/` et ne trouve pas les mots de passe obligatoires. La page affirmait à tort que l'option ne servait qu'aux commandes « qui ont besoin des variables ».
**Raison / Résolution** : `--env-file .env` ajouté à toutes les commandes de la page (`ps`, `logs`, `down`, `down -v`) et explication corrigée. Mesures relevées : images en 37 s, MariaDB prête en 13 s, GLPI environ 40 s plus tard, 68 Mo + 187 Mo de RAM au repos, volumes de 309 Mo et 1,5 Mo. La RAM libre du poste est descendue à 0,8 Go, sous le seuil de 1 Go, à cause de la VM Docker (près de 4 Go) et des applications ouvertes, pas de GLPI. Compte Super-Admin personnel créé par le développeur. Leçon : une procédure validée sans être exécutée de bout en bout n'est pas validée.

## 2026-11-07 — Relecture des 50 tickets de référence
**Type** : décision
**Contexte** : dernière étape de #46. Le développeur a relu 50 tickets du test externe (catégorie à confirmer, type et priorité à attribuer), puis les cas incertains ont été arbitrés avec l'assistant IA d'après la grille de `docs/taxonomie.md` (PR #51).
**Choix / Cause** : accord de 94 % sur la catégorie (47/50 ; 12/13 sur les règles douteuses, 35/37 sur les autres). Les trois désaccords portent sur l'authentification (double authentification et demande d'identifiant rangées en `software` ou `infrastructure` au lieu de `accounts`). Arbitrages devenus règles : double authentification → `accounts` ; droits sur une boîte partagée, un calendrier ou une salle → `messaging` ; demande de service en P4 par défaut (P3 si quelqu'un est bloqué) ; on étiquette ce qui est écrit (pas de P1 supposé) ; une vulnérabilité détectée est un incident P3, pas une attaque en cours.
**Raison / Résolution** : un bruit d'environ 6 % n'explique pas le macro-F1 de 0,30 sur les vrais tickets : l'écart vient des textes, ce qui oriente #50. Limites assumées : biais d'ancrage possible (la proposition était affichée), aucune demande d'information ni P1 dans l'échantillon, défaut de traduction « issue » → « numéro » sur 0,6 % des tickets concernés. Le fichier garde la relecture initiale et l'arbitrage côte à côte, hors du dépôt.

## 2026-11-07 — Planification de la fin du sprint 3
**Type** : décision
**Contexte** : #46 est terminée, GLPI tourne. Il reste neuf jours de sprint, et la capacité est limitée par le temps de relecture du développeur (rétrospective du sprint 2).
**Choix / Cause** : quatre Issues au sprint 3, pour 13 points et deux PR principales : #52 injection des tickets générés dans GLPI par l'API v2 (3 points) et #53 extraction SQL avec compte en lecture seule et pseudonymisation à l'import (5 points), livrées dans une même PR ; #54 convention de balises et jeu de réglage de vrais tickets (3 points, Refs #50) ; #35 Zensical (2 points). Pour #50, option b : les 457 tickets tasksource sont découpés en environ 300 pour le test (dont les 50 relus) et 150 pour le réglage. Pour la veille, option c : résumé hebdomadaire automatique (#55, backlog, sprint 4) d'abord, tri par classifieur (#15) plus tard.
**Raison / Résolution** : l'extraction SQL est la 4ᵉ source sur 5 et débloque le big data, l'agrégation et la base Merise. Le jeu de réglage rend le choix du modèle honnête, au prix d'un score annoncé moins précis. La pseudonymisation est intégrée dès #53, car la règle impose de pseudonymiser avant tout traitement. Point d'attention : une seule synthèse de veille existe (2026-10-21) ; les semaines du 25 octobre et du 1er novembre sont manquées et seront notées comme telles, sans synthèse antidatée.

## 2026-11-08 — Convention de balises et jeu de réglage de vrais tickets
**Type** : décision
**Contexte** : première partie de #50 (#54, PR #56). Chaque source avait son propre format de données masquées (`[NAME]` dans tasksource, `<name>` ou `[Votre nom]` dans le public, noms fictifs en clair dans le généré), et le modèle se réglait sur une validation trompeuse.
**Choix / Cause** : une convention unique, entre crochets et en majuscules, reprenant l'orthographe de tasksource, la seule source réelle et donc gardée telle quelle (`src/data/tags.py`, 16 balises). Les données fictives du générateur sont elles aussi remplacées par des balises. Les prénoms ne sont remplacés que dans le généré, pour ne pas toucher un mot courant d'un texte réel. Les 457 vrais tickets sont découpés en 319 pour le test, dont les 50 relus, et 138 pour le réglage. L'agent s'est arrêté sur le seuil de 10 tickets de test, inatteignable pour `security` (9 tickets) et `workstation` (5). Décision du développeur : une catégorie de moins de 20 vrais tickets va entièrement au test, et le seuil de 10 devient un avertissement « score indicatif ».
**Raison / Résolution** : sur le réglage, le contrôle simple passe de 0,36 à 0,51 d'exactitude, mais le macro-F1 ne gagne que 0,02 (0,43 → 0,45, sur 5 catégories, non comparable au 0,30 du test). La convention aide peu : l'écart vient d'ailleurs (longueur et style), suite dans #50. Alternatives écartées : remplacer seulement les adresses électroniques (le modèle aurait reconnu le généré à ses noms) ; baisser le seuil à 4 (masque le problème) ; fusionner des catégories (casse la taxonomie pour une question de volume). Vérifié par Opus : deux assemblages identiques octet pour octet, aucune fuite sur 10 paires de jeux.

## 2026-11-08 — Injection dans GLPI et extraction SQL pseudonymisée
**Type** : décision
**Contexte** : #52 et #53 (PR #57). La 4ᵉ source, « base de données », est la MariaDB de GLPI, alimentée par 300 tickets générés injectés par l'API v2 (OAuth2, compte de service `svc-injection` au profil minimal).
**Choix / Cause** :
- La lecture se fait par un compte MariaDB `glpi_reader` limité à `SELECT` sur cinq tables et trois colonnes de `glpi_users` (deux connexions maximum), dans une session en lecture seule et en UTC.
- Les requêtes sont écrites à la main, paramétrées et versionnées dans `sql/glpi/`. L'extraction est incrémentale, sur `date_mod >= since` : la borne incluse évite de perdre un ticket modifié dans la même seconde, et le dédoublonnage par identifiant protège la sortie.
- Les données sont pseudonymisées à l'import : HMAC-SHA256 à clé, et masquage des courriels, des téléphones et des secrets avec les balises de la convention.
- Le connecteur est PyMySQL. Connecteur MariaDB officiel écarté : il demande une bibliothèque C, pénible sous Windows et en CI. SQLAlchemy écarté : un ORM n'apporte rien à du SQL écrit à la main.

**Raison / Résolution** : l'essai réel du 8 novembre a été fait par Opus avec le développeur. Les secrets ont été générés directement dans `.env`, sans affichage.
- Moindre privilège vérifié : écriture, colonne `password` et table `glpi_configs` refusées.
- Les 300 tickets sur 300 ont été extraits en 0,2 s, avec 73 courriels, 70 téléphones et 10 secrets masqués. Il ne reste aucune donnée en clair.
- Le plan `EXPLAIN` réel montre que l'optimiseur lit toute la table quand le filtre retient 74 à 100 % des lignes, et qu'il passe par l'index `date_mod` à 10 % (estimation exacte de 31 lignes).
- Deux problèmes sont ouverts en Issues :
  - #58 : entités créées sans nom par l'API, avec une réponse 201 silencieuse. C'est le candidat pour l'incident E5.
  - #59 : les noms absents de GLPI (signatures, personnes citées) restent en clair. C'est à corriger avant tout vrai ticket et tout envoi à Groq.

## 2026-11-16 — Incident #58 : entités GLPI créées sans nom par l'API
**Type** : incident
**Contexte** : première injection réelle (#52, 8 novembre). Le compte d'API `svc-injection` crée les entités clientes par `POST /Administration/Entity`. GLPI répond `201 Created`, mais les entités n'ont pas de nom : l'interface les affiche « (1) » à « (12) ». Aucun message d'erreur, ni dans la réponse, ni dans `/var/glpi/logs`. Seul le garde-fou de l'injection (relecture de chaque entité créée) a arrêté le traitement.
**Choix / Cause** : débogage tracé dans l'Issue #58 (étapes 1 à 8). Reproduit par un script (`scripts/repro_glpi_entity.py`) : la relecture renvoie un nom vide, même dans une nouvelle session. Recherche externe : glpi-project/glpi#14971 (cache des entités par session), une piste écartée. La lecture du code de GLPI 11.0.11 donne la cause : `Entity::prepareInputForAdd()` appelle `checkRightData()`, qui ne garde `name`, `entities_id`, `level` et `completename` que si le profil a le droit **Modifier** sur les entités, même pour une création. Le profil minimal n'avait que Lire et Créer (valeur 37).
**Raison / Résolution** : droit Modifier ajouté au profil « API injection » (37 → 39), écart au moindre privilège assumé et documenté. Reproduction avant correction (entité 13 sans nom), puis validation après (entité 14 nommée). Code de sortie dédié (6) avec la cause connue. Pendant le nettoyage, second problème : l'habilitation Super-Admin du développeur n'était pas récursive (`is_recursive = 0`), donc les sous-entités et leurs tickets lui étaient invisibles et leur suppression échouait (« Erreur d'habilitation »). Le vidage du cache de GLPI a d'abord été tenté, sans effet : fausse piste notée dans l'Issue. Après correction, réinjection de 300 tickets dans 60 entités nommées, idempotente, et extraction avec le champ `client` rempli pour tous (PR #61). Leçons : un `201` ne prouve pas que la donnée est enregistrée, il faut relire ; un garde-fou qui s'arrête au premier écart a évité de créer 60 entités vides. Décision du développeur : l'incident E5 présenté sera plutôt un incident de l'API en pré-production détecté par une alerte du monitoring ; celui-ci reste en réserve.

## 2026-11-30 — Reprise : rétrospective du sprint 3 et planification du sprint 5
**Type** : décision
**Contexte** : reprise après le sprint 4, interrompu du 17 au 30 novembre : maladie, puis forte charge en alternance (`docs/sprints/sprint-04.md`). La revue et la rétrospective du sprint 3 (39 points, 13 Issues) ont été préparées par l'assistant, puis validées point par point par le développeur (`docs/sprints/sprint-03.md`). Le développeur suit une semaine de formation à l'école, du 30 novembre au 4 décembre, et peut y consacrer des journées entières au projet.
**Choix / Cause** :
- **Volume du big data** : environ 500 000 tickets, soit 3 ans à environ 450 tickets par jour, en Parquet partitionné par mois et lu par PySpark dans Docker (#62, #63). Écartés : 100 000 tickets (optimisations peu mesurables) et 2 millions (RAM tendue).
- **Veille** : un brouillon de synthèse est produit par l'IA en local (Ollama), puis le développeur le vérifie et rédige lui-même ce qu'il en retient et les actions (#55). Écartés : une synthèse entièrement écrite par l'IA (C6 évalue la veille du développeur), et un tri fait par Opus en séance (rien de reproductible).
- **Jalon « Phase 2 — Données »** : maintenu au 13 décembre, avec un point à la fin du sprint 5.
- **Sprint 5** (1er → 14 décembre) : #62, #63, #55, #59 et #64, la rotation du mot de passe de la base GLPI, affiché en clair par l'assistant le 8 novembre.
**Raison / Résolution** : la semaine de formation permet plus de relectures qu'un sprint ordinaire. Il reste à E1 le big data, la base Merise avec le registre RGPD, l'agrégation et l'API de données. La veille, à l'arrêt depuis le 21 octobre, est le principal risque pour C6 : les semaines manquées restent notées comme telles.

## 2026-11-30 — Masquage des noms de personnes inconnus de GLPI (#59)
**Type** : décision
**Contexte** : le masquage ne cachait que les noms des demandeurs connus de GLPI. Les signatures et les personnes citées dans le texte restaient en clair : fuite possible avec de vrais tickets, et dans un envoi à Groq.
**Choix / Cause** : quatre détecteurs comparés sur 45 cas écrits à la main (37 noms) et 400 tickets du générateur (708 noms), sans les tickets réservés de GLPI : règles sur la signature, la salutation et la civilité ; liste de 304 prénoms courants ; modèle spaCy `fr_core_news_sm` (LGPL-LR, 15 Mo) ; propagation d'un nom trouvé à tout le texte. Retenu : la combinaison des quatre (rappel 100 % sur le générateur, 91,9 % sur les cas écrits, 6 à 14 ms par texte, 160 Mo de mémoire). Modèle activé par défaut, dans un groupe de dépendances optionnel `ner` que la CI installe. Écarté : le modèle seul (oublis de 8 % des noms et faux positifs sur les mots de début de phrase) et tout modèle plus gros.
**Raison / Résolution** : le rappel est le critère premier (un nom oublié est une fuite). Si le modèle manque, l'extraction s'arrête plutôt que de masquer moins. Limites dites : le rappel sur le générateur est optimiste (prénoms courants communs aux deux listes, mots à ne pas masquer complétés après les faux positifs), la mesure honnête est celle des cas hors liste (6 noms sur 9). Détails : `docs/donnees/masquage-noms.md`.

## 2026-11-30 — Source big data : historique Parquet et Spark SQL
**Type** : décision
**Contexte** : 5ᵉ et dernière source de données (#62, #63, PR #67). Historique de tickets générés, interrogé avec PySpark dans Docker sur le poste (sans GPU, RAM limitée).
**Choix / Cause** :
- **Stockage** : partitions `month=AAAA-MM`, compression ZSTD, groupes de 10 000 lignes triées par date.
  - Mesures sur 20 000 tickets : 1,38 Mo, contre 2,21 Mo en Snappy et 6,47 Mo sans compression.
  - Écartés : la partition par jour (trop de petits fichiers) et Snappy (plus gros).
- **Image Spark** : celle du TP, `spark:4.1.1-java21-python3`, avec `pyspark==4.1.1` aligné. Conteneur limité à 3 Go et 2 CPU. Code et historique montés en lecture seule.
- **Requêtes** : six requêtes Spark SQL paramétrées et versionnées dans `sql/bigdata/` (jointure, fenêtre, médiane approchée).
- **Données synthétiques assumées** : date de résolution tirée au hasard selon la priorité, croissance de 1 % par mois.

**Raison / Résolution** :
- Sur 20 000 tickets, l'élagage des partitions divise par quatre la durée (1,38 s → 0,35 s). La projection de colonnes et les filtres poussés ne donnent pas de gain mesurable à ce volume : à mesurer sur 500 000 tickets, avec le développeur.
- Pendant les essais de l'agent, la RAM libre est descendue à 0,88 Go : la génération complète se fera applications lourdes fermées.
- Un `cd` en échec a écrit des fichiers dans le dossier principal. Ils ont été déplacés aussitôt et le dossier principal est resté propre.
- Les tests Spark sont sautés en CI : suivi dans #68.

## 2026-11-30 — Agrégation des sources et Mermaid hébergé avec le site
**Type** : décision
**Contexte** : C3 (#71, PR #72) : rassembler les cinq sources en un jeu de données brutes unique. Tests Spark ajoutés à la CI (#68, PR #70).
**Choix / Cause** :
- **Doublons** : clé de texte normalisé qui garde les chiffres. La clé du corpus, qui les ignore, aurait fusionné à tort 4 alertes sur 1 500.
- **Ordre de priorité entre sources** : GLPI, puis jeux publics, générateur et historique. Les copies injectées dans GLPI sont écartées.
- **Dates** : aucune date inventée pour les jeux publics.
- **Fin de support** : calculée à la date du ticket.
- **RGPD** : masquage appliqué à tous les textes ; il a retrouvé 308 noms dans le fichier GLPI antérieur à #59. Aucun pseudonyme dans l'agrégat (clé jetable).

En relisant, Opus a découvert que le thème du site téléchargeait Mermaid depuis unpkg.com dès qu'une page contenait un schéma : l'adresse IP de chaque visiteur partait chez un tiers (même problème que #36).
**Raison / Résolution** :
- **Premier essai** : 12 636 tickets gardés sur 13 139, 660 produits, 5,4 % de tickets rattachés à un produit. Les sources big data et Windows étaient absentes : essai à refaire.
- **Mermaid** : version 12.3.0 hébergée avec le site (licence MIT, archive vérifiée par son empreinte SHA-512 npm, fichier figé par `.gitattributes`). Coût : 5,5 Mo mis en cache. Écartés : le CDN et des images pré-générées.
- **Job `spark-tests`** : 11 tests exécutés en CI (Java 21, `pyspark==4.1.1`), en 37 à 50 s, en parallèle des autres jobs. Le chiffre de 21 tests annoncé jusque-là était faux.
- **Scraping Windows** : arrêté par son garde-fou, car Microsoft affiche désormais ses dates au format ambigu `11/11/2026, 15:11 PT`. Suivi dans #73, à déboguer avec le développeur.

## 2026-11-30 — Historique big data complet : 500 000 tickets mesurés
**Type** : décision
**Contexte** : génération complète de l'historique décidé le 30 novembre (#62, #63), puis extraction, requêtes et benchmark Spark, avec le développeur.
**Choix / Cause** : la commande prévue allait jusqu'au 31 décembre 2026 et créait environ 16 700 tickets datés dans le futur. La génération a été refaite sur les 36 derniers mois pleins, du 1ᵉʳ décembre 2023 au 30 novembre 2026. Des mois pourront être ajoutés au fil du temps.
**Raison / Résolution** (PR #74) :
- **Génération** : 500 000 tickets en 59,9 s, 22,6 Mo en ZSTD, pic de 112,9 Mo pour le processus. ZSTD confirmé (Snappy 46,1 Mo, gzip 25,5 Mo et plus lent).
- **Spark** : extraction cohérente en 23,7 s, conteneur à 796 Mo au plus, requêtes de 1,1 à 3,4 s, RAM libre du poste jamais sous 2,6 Go.
- **Optimisations** : élagage 4 fois plus rapide ; projection 1,7 fois plus rapide (invisible à 20 000 tickets) ; Parquet 9,4 fois plus petit et 3,4 fois plus rapide que le CSV ; filtres poussés à 5 % seulement, expliqué (2 groupes de lignes par fichier mensuel).

## 2026-12-01 — Modèle de données Merise (MCD, MLD, choix du MPD)
**Type** : décision
**Contexte** : C4 demande une base modélisée avec Merise et conforme au RGPD. Le modèle a été co-construit en séance les 30 novembre et 1ᵉʳ décembre, étape par étape : entités, associations, attributs, tables.
**Choix / Cause** : 22 entités, 30 associations, 31 tables (`docs/donnees/modele-donnees.md`). Décisions du développeur :
- une alerte est un ticket, ses répétitions et les messages sont des événements (clé de corrélation) ;
- identité du demandeur à part et chiffrée, purgée 3 ans après son dernier ticket ; pseudonyme = HMAC du courriel (index aveugle) ;
- contenu original des messages chiffré dans une table à part, purgé de même ;
- un ticket porte sur l'équipement en cause seulement ; un demandeur appartient à un seul client ;
- une seule entité Décision avec contrainte de partition (XT), qui garde les étiquettes retenues ;
- rôle en attribut ; compte désactivé au départ puis anonymisé un an après ;
- versions de produit en entité ; entité CVE (première forme normale) ; codes lisibles comme clés des référentiels ;
- règles de routage en base, chargées depuis `config/taxonomy.yaml` dans un seul sens ;
- chiffrement dans l'application Python (AES-GCM), pas dans PostgreSQL.
**Raison / Résolution** : chaque choix est noté avec son alternative écartée sur la page. pgvector n'est pas installé : la recherche de cas similaires a été écartée le 23 octobre, et le référentiel n'exige pas de base vectorielle (vérifié dans les quatre PDF). Il reste une piste d'évolution. Le script SQL et le service PostgreSQL feront l'objet d'une Issue.

## 2026-12-01 — Base PostgreSQL et registre des traitements
**Type** : décision
**Contexte** : C4 demande le MPD intégré à la création de la base, une installation reproductible, un registre des traitements et des procédures de tri avec leur fréquence. Deux Issues confiées à des agents : #76 (base) et #78 (registre).
**Choix / Cause** :
- **Base** (PR #77) : `postgres:18.6`, épinglé, publié depuis plus de deux semaines. 31 tables créées en 0,14 s dans un conteneur neuf, rejeu sans effet. Trois rôles : propriétaire, application, lecture seule (sans identités, sans textes originaux, sans mots de passe hachés). Taxonomie et routage chargés depuis le YAML, de façon idempotente. Purge mensuelle avec `--dry-run`. 27 tests contre un vrai PostgreSQL, en CI comme en local.
- **Validé par le développeur** : les listes de valeurs (statuts, actions, rôles) et les SLA fictifs (`config/contracts.yaml`). Purge du texte original : 3 ans après la clôture du ticket.
- **Registre** (PR #79) : 6 traitements, avec les bases légales en hypothèses argumentées (le MSP est sous-traitant de ses clients pour les tickets, responsable de traitement pour ses techniciens), les procédures de tri et les points ouverts.
**Raison / Résolution** :
- **Groq** : sources officielles vérifiées par Opus. Pas de conservation par défaut, journaux de 30 jours au plus en cas de panne ou d'abus, Zero Data Retention disponible, stockage aux États-Unis, clauses types de l'UE (module 3 pour le MSP, corrigé à la relecture). Rien ne dit si le contrat couvre l'offre gratuite : à vérifier, et Zero Data Retention à activer, avant tout envoi réel.
- **Constat de terrain du développeur** : les tickets résolus ne sont presque jamais clos, et des demandeurs sans ticket restent indéfiniment en base. La première purge les ratait : Issue #80, avec les durées de conservation manquantes.

## 2026-12-01 — Scraping Windows arrêté par un nouveau format de date
**Type** : incident
**Contexte** : lors de la relance des extractions, le scraping des problèmes connus de Windows (Microsoft Learn, version française) s'est arrêté en `format_changed` sur la date `11/11/2026, 15:11 PT`. L'agrégation qui a suivi a pris en compte le fichier partiel, sans le signaler.
**Choix / Cause** :
- **Reproduit avec le développeur** : une seule entrée (un problème SQL Server, champ « Ouvert : ») affichait ce format, sur 6 des 7 pages. La page anglaise donne `2026-11-11`. Étapes consignées dans l'Issue #73.
- **Deux défauts** : le parseur ne connaissait pas le format `JJ/MM/AAAA, HH:MM PT` ; l'agrégation lisait un fichier issu d'une extraction en échec.
**Raison / Résolution** (PR #81, correction par un agent, relue par Opus et le développeur) :
- **Dates en barres obliques acceptées seulement si elles ne sont pas ambiguës** : on essaie jour/mois et mois/jour, et l'on refuse la date si les deux lectures sont valides et différentes. L'arrêt strict reste la règle : mieux vaut s'arrêter que mal dater.
- **Alternative écartée** : se fier à la langue de la page, car Microsoft mélange les formats sur une même page traduite. Piste d'évolution : lire la page `en-us`.
- **Source en échec traitée comme absente** : tout statut autre que `ok` dans `report.json` (y compris `partial`) exclut la source, et `--require-all` fait échouer l'agrégation.
- **Vérification** : relance par le développeur, 7 pages, 17 problèmes, statut `ok`. Agrégation `--require-all` : 5 sources présentes, aucune en échec, 391 953 enregistrements.

## 2026-12-01 — Import des données en base et chiffrement des identités
**Type** : décision
**Contexte** : C4 demande un script d'import fonctionnel, documenté à la racine du dépôt, dans une base conforme au RGPD. La base (#76) était vide ; l'agrégat ne portait ni le client, ni le statut, ni la date de résolution.
**Choix / Cause** (Issue #82, PR #83, codée par un agent, relue par Opus et le développeur) :
- **Tickets importés** : seuls les tickets du MSP (historique, générateur, GLPI : 383 023). Les 8 930 tickets des jeux publics, sans date ni client, restent un corpus d'entraînement. Alternatives écartées : inventer une date et un client (données fausses en base) ; importer GLPI et le générateur seulement (base presque vide pour l'API).
- **Chiffrement** : AES-256-GCM dans l'application, nonce aléatoire, données associées (colonne et pseudonyme) qui empêchent de recopier un chiffré dans une autre ligne. Les identités, absentes des données réelles par construction, sont fictives et marquées comme telles (domaine `.test`, numéros réservés). Alternative écartée : laisser les tables chiffrées vides, sans rien à montrer.
- **Statuts de l'historique** : `resolved` devient `clos`, `open` devient `en_cours` (validé par le développeur). Les tickets terminés depuis jusqu'à 3 ans entrent dans la purge.
- **Insertion** : `COPY` par lots de 20 000, une transaction par lot, rejeu par lecture des références existantes et verrou consultatif. Contrainte `UNIQUE` en base reportée à une migration (#84, décision du développeur).
**Raison / Résolution** :
- **Mesures** : essai à blanc de 5 000 tickets en 1,0 s ; import complet en 41,4 s (environ 9 250 tickets par seconde), 312 Mo au plus. Lancé par le développeur.
- **Piège relevé par l'agent** : la doc des tests de #76 pointait vers le port de la vraie base. Les rôles `triage_*` sont communs au serveur et les tests changent leur mot de passe. Doc corrigée vers un conteneur jetable (port 5544).
- **Idée du développeur** : publier les synthèses de veille dans la base de connaissances de GLPI, pour montrer la veille aux clients (#85, optionnel).

## 2026-12-01 — API de données : socle, comptes et authentification
**Type** : décision
**Contexte** : C5 demande une API REST sécurisée (OWASP API Top 10, dont l'autorisation au niveau objet), documentée en OpenAPI, et un accès direct à la base documenté. Travail découpé en deux Issues : le socle (#86, avec la contrainte d'unicité de #84) puis les endpoints de données (#87).
**Choix / Cause** (décisions du développeur, PR #88 codée par un agent, relue par Opus) :
- **U** : API en lecture seule pour les données (tickets, clients, référentiels, statistiques) ; les écritures viendront avec C9 et E4.
- **V** : comptes **client** (comme le profil Self-Service de GLPI), qui ne voient que les tickets de leur entreprise : démonstration concrète d'OWASP API1. Rôles internes : technicien, responsable (identités, chaque lecture journalisée), administrateur.
- **W** : JWT comme le TP `Securite_JWT` : jeton d'accès de 15 minutes, rafraîchissement de 7 jours avec rotation et révocation de la session en cas de réutilisation, HS256 à algorithme imposé, Argon2id, 5 essais par minute sur `/token`, anti-énumération par haché leurre. Alternative écartée : clé d'API, sans expiration et inutilisable pour le front.
- **X** : SQLAlchemy 2.0 en ORM, contre la recommandation d'Opus (SQL écrit à la main), pour l'usage en entreprise. Les tables restent créées par les scripts SQL, seule source du schéma ; un test vérifie que les classes correspondent à la base ; paramètres jamais journalisés.
- **Y** : jetons supprimés 30 jours après expiration, journal des accès aux identités conservé 1 an.
- **Migrations** : suivies dans `migration_jouee`, jouées une seule fois. L'import garde sa lecture préalable des références (0,06 s pour 100 000) ; la contrainte `UNIQUE` sert de filet de sécurité.
**Raison / Résolution** :
- **Correction d'Opus** : FastAPI 0.165 et Uvicorn 0.55 publiées depuis moins de deux semaines, bornées à 0.163 et 0.54.
- **Sur la base du poste** (lancé par le développeur) : contrôle des doublons à 0, migrations 003 et 004 jouées en 3,4 s sans toucher aux données, 34 tables, 5 comptes de démonstration (mots de passe dans son gestionnaire).
- **Défaut mineur relevé** : `init_database.py` journalise « 001 jouée » juste après « 001 inscrite sans être rejouée ». Corrigé dans #87.

## 2026-12-02 — API de données : endpoints, statistiques et accès direct
**Type** : décision
**Contexte** : seconde moitié de C5 (#87) : exposer toutes les données prévues, démontrer l'autorisation au niveau objet, documenter l'accès direct à la base.
**Choix / Cause** (PR #89, codée par un agent, relue et complétée par Opus, décisions du développeur) :
- **Spécification écrite avant le code** (`docs/api/specifications.md`), puis 20 endpoints en lecture seule : tickets, clients, référentiels, statistiques, identité d'un demandeur.
- **Autorisation au niveau objet** : un compte client reçoit 404 pour tout objet d'une autre entreprise, comme pour un objet absent ; il ne voit ni les notes internes ni l'identifiant du demandeur (validé par le développeur).
- **Identité** : responsable et administrateur seulement ; la lecture est inscrite au journal avant la réponse.
- **Pagination** : l'agent refusait (422) une page de plus de 100 éléments. **Le développeur a refusé ce choix** : la taille est désormais ramenée à 100, signalée par l'en-tête `X-Page-Size-Adjusted` et la taille appliquée, avec le nombre total de pages (`pages`). Alternative écartée : ramener à 100 sans le dire.
- **Période des statistiques** : 1 100 jours par défaut, réglable par `STATS_MAX_PERIOD_DAYS` (décision du développeur). La borne protège la base (OWASP API4) ; elle est indépendante des durées de conservation, car la purge n'efface jamais les tickets.
- **Migration 005** : index de tri sur `ticket`, suppression de l'index redondant sur `id_client` (couvert par le début de l'index composite).
**Raison / Résolution** :
- **Mesures sur 500 000 tickets fictifs** (conteneur jetable) : première page de la liste de 136 ms à 0,02 ms, volumes sur 3 ans de 1,1 s à 82 ms, respect des SLA sur un an de 320 à 48 ms ; insertions environ 8 % plus lentes. Plans d'exécution dans `docs/api/requetes.md`.
- **Piste d'évolution** : pagination par curseur pour les pages profondes (le décalage relit les lignes sautées).
- Tests de l'API : 161 verts sur conteneur jetable, rejoués par Opus ; `openapi.json` publié avec un test de fraîcheur.

## 2026-12-02 — Purge RGPD : cas oubliés et durées de conservation (propositions)
**Type** : décision
**Contexte** : sur le terrain, les tickets « résolus » ne sont presque jamais clos et des demandeurs sans ticket restent indéfiniment ; le registre signalait aussi des durées manquantes (#80).
**Choix / Cause** (codé par un agent, durées **proposées, à valider par le développeur**) :
- **Ticket résolu jamais clos** : lu comme clos par la purge 30 jours après sa résolution, sans rien modifier. Alternative écartée : clôture automatique (modifie l'historique et les statistiques de délai ; décision métier).
- **Demandeur sans ticket** : colonne `demandeur.date_creation` (migration 006, reprise = date du premier ticket, sinon date de la migration), identité supprimée 3 ans après.
- **Hors base** (registre, section « Durées de conservation proposées à valider ») : texte masqué et pseudonyme 5 ans après la clôture, corpus et modèles 12 mois après l'archivage, extractions brutes 30 jours, sauvegardes 30 jours, journaux 90 jours (authentification 6 mois), métriques 30 jours.
**Raison / Résolution** : chaque cas a une règle, une fréquence (mensuelle) et un outil ; la purge reste sans contenu dans son rapport (six compteurs). Restent à décider : valider les durées, ouvrir l'Issue de la purge du texte masqué.

## 2026-12-02 — User stories, durées de conservation validées, templates des rapports
**Type** : décision
**Contexte** :
- Le projet n'avait pas de user stories, alors que C14 les exige avec des critères d'accessibilité.
- Les durées de conservation proposées par #80 restaient à valider.
- Le formateur a fourni un template .docx par épreuve.
**Choix / Cause** (décisions du développeur) :
- **15 user stories** en 6 thèmes, écrites dans `docs/specifications/user-stories.md` :
  - scénarios « Étant donné / Quand / Alors » ;
  - priorité MoSCoW ;
  - objectif d'accessibilité RGAA 4.1 niveau AA (WCAG 2.1 A et AA).
- Une Issue `user-story` par story restant à faire (#91 à #101, #106), dans le backlog du Project, avec un champ MoSCoW.
- **Pas d'écran client** (l'API seulement). **Un écran d'administration des comptes** (US-14, #106) : le développeur l'a préféré au script seul. Le script reste pour créer le premier administrateur.
- **Taiga écarté** : il ferait double emploi avec le GitHub Project, qui relie une story à la PR qui la réalise.
- **Durées de conservation validées** :
  - ticket résolu lu comme clos à 30 jours ;
  - texte masqué et pseudonyme à 5 ans (#103) ;
  - journaux d'authentification à 6 mois ;
  - journal des accès à 1 an ;
  - etc.
- **Templates des rapports** : le template E1 demande en plus de la grille la « conteneurisation et le monitoring de l'API » (#102 : image Docker et Uptime Kuma) et un tableau des droits par rôle.
- Le rapport E1 est rédigé en Markdown, relu section par section, puis reporté dans le template .docx.
**Raison / Résolution** :
- Les stories relient le travail déjà fait (E1) aux phases 3 et 4. Le backlog du Project montre désormais un backlog produit, pas seulement des tâches techniques (C16).

## 2026-12-02 — API conteneurisée et supervisée : test de panne réussi
**Type** : décision
**Contexte** : le template E1 du formateur demande, pour C5, la conteneurisation et le monitoring de l'API (#102, PR #105, codée par un agent, relue par Opus).
**Choix / Cause** :
- Image Docker en deux étapes, utilisateur non root, sans secret ni donnée (vérifié par la CI).
- Le conteneur ne reçoit que les variables utiles, pas le `.env` entier : ni compte administrateur de la base ni mots de passe des autres rôles (moindre privilège, écart à l'Issue accepté).
- Uptime Kuma 2.5 avec deux sondes : HTTP sur `/api/v1/health` et TCP sur la base, toutes les 60 s, 2 tentatives.
- Alertes par notification reportées à l'E5 (décision du développeur).
**Raison / Résolution** :
- Lancement par le développeur sans recréer `triage-postgres`.
- Première sonde TCP configurée sur le port 5429 au lieu de 5432 (faute de frappe) : « En attente » au lieu de « En ligne ». Corrigé, avec un rappel ajouté à la doc : dans le réseau Docker, la base écoute sur 5432 ; le 5433 n'existe que sur le poste.
- Test de panne : `docker stop triage-api` donne deux vérifications en attente puis « Hors ligne » au 3e échec (15 h 39), et `docker start` le retour « En ligne » à la vérification suivante (15 h 40). Captures `c5-06` à `c5-08` dans `media/captures/c5-api/`.

## 2026-12-02 — Reprise de la veille : faille GLPI et limites des résumés automatiques
**Type** : décision
**Contexte** : première séance de veille depuis le 21 octobre, soit six semaines manquées (maladie, alternance), notées sans antidater de synthèse. Première utilisation du brouillon automatique (#55) : 30 articles résumés en local par `gemma3:4b` (Ollama 0.40.19, installée juste avant), sans envoi externe, en 6 min 30.
**Choix / Cause** :
- **GLPI 11.0.14** corrige cinq failles « High », et notre 11.0.11 est concernée (avis CERT-FR CERTFR-2026-AVI-1646). La mise à jour se fera **après le délai de deux semaines**, à partir du 16 décembre (#107), car le risque est faible : GLPI n'écoute qu'en local et ne contient que des données fictives. Exception prévue dans un vrai MSP exposé à Internet. GLPI 12.0.3 est ajoutée à #24.
- **Erreurs du modèle local** relevées : un produit d'Anthropic attribué à OpenAI, des notes de version mal résumées, un faux impact « santé ». Elles confirment la mention « généré par IA » et la relecture humaine obligatoire, et serviront d'argument au benchmark (C7).
- **WCAG 2.5.3** (« Étiquette dans le nom », d'après Access42) ajouté aux objectifs d'accessibilité des user stories (US-02, US-14).
- **Zensical 0.1.4** (dates Git sous Windows) : mise à jour à partir du 11 décembre (#108).
**Raison / Résolution** : synthèse rédigée avec l'aide de l'IA à partir du brouillon, chaque information vérifiée à sa source, relue et validée par le développeur (`docs/veille/2026-12-02.md`).

## 2026-12-07 — Veille : avis du CERT-FR non reliés aux tickets, texte complet de Hugging Face
**Type** : décision
**Contexte** : deuxième séance hebdomadaire de veille (`docs/veille/2026-12-07.md`), 30 articles plus 10 articles de Hugging Face résumés en local, environ 1 h pour le développeur.
**Choix / Cause** :
- En vérifiant si l'alerte Exchange du CERT-FR (CERTFR-2026-ALE-019, faille exploitée) serait reliée aux tickets, constat que 4 905 systèmes sur 15 614 des avis extraits (31 %) n'ont pas d'identifiant de produit, dont tout Exchange et SQL Server. Issue #110 : rapprocher aussi par le nom du produit dans la description.
- Alerte PHP (CERTFR-2026-ALE-014) : la mise à jour du 7 décembre est sa clôture ; l'image `glpi/glpi:11.0.11` embarque PHP 8.5.12, non concernée (vérifié dans un conteneur jetable). Vérification ajoutée à #107.
- Zensical : #108 vise la 0.1.5 (publiée le 2 décembre), à partir du 16 décembre.
- Le flux de Hugging Face ne donne que les titres : FreshRSS récupère le texte sur la page (sélecteur CSS `.blog-content`, `robots.txt` du site : `Allow: /`), idée du développeur. Scraper maison écarté : FreshRSS le fait déjà.
- Fin de séance avec `--mark-read`, idée du développeur, pour ne plus revoir les mêmes articles.
- Idée du développeur notée dans #15 et #30 : un modèle de décision (Kev) pourrait trier les articles avant le résumé si le volume augmente ; il ne remplace pas Gemma pour rédiger.
**Raison / Résolution** : synthèse rédigée avec l'aide de l'IA, chaque information vérifiée à sa source (API JSON du CERT-FR, GitHub, articles), relue et validée par le développeur.

## 2026-12-08 — Mémoire du poste épuisée pendant la veille : cache des prompts d'Ollama
**Type** : bug
**Contexte** : relance de la veille sur 40 articles (`gemma3:4b` via `ollama serve`), avec une surveillance qui arrête le processus si la mémoire libre reste sous 1 Go plus de 10 secondes.
**Choix / Cause** :
- Symptôme : trois lancements arrêtés par la surveillance (963, 922 puis 874 Mo libres), toujours vers la fin, alors que le modèle chargé seul laissait 2,7 Go libres. Le 7 décembre, la première surveillance repérait le script par « un processus Python existe » et avait arrêté tous les processus Python du poste : corrigé en ciblant le numéro du processus (`/proc/<pid>/winpid`, `taskkill /T /PID`).
- Première piste fausse : la projection du fichier du modèle (`mmap`). Le journal d'Ollama montre qu'il la désactive déjà par défaut (« disabling mmap for llama-server load by default ») ; le test qui semblait la mettre en cause l'avait forcée. Variante de modèle créée pour l'occasion, puis supprimée.
- Cause, lue dans le journal de `llama-server` : le **cache des prompts** garde chaque texte traité (« prompt … tokens, checkpoints: 1, 35 à 130 MiB ») et grossit à chaque appel, jusqu'à environ 2,5 Go après une trentaine d'articles. (Les erreurs HTTP 500 du journal d'Ollama sont la conséquence de l'arrêt du script, qui annule la requête en cours, et non leur cause.)
**Raison / Résolution** : un lancement se limite à 25 articles (`--max-articles 25`), puis `--mark-read` avant le lot suivant ; documenté dans `docs/veille/index.md`. Les 10 articles de Hugging Face ont été résumés à part (10 appels, mémoire minimale 1,7 Go). À reprendre pour le service LLM de l'application (C8) : surveiller la mémoire du moteur d'inférence, pas seulement la latence. Incident de réserve possible pour l'E5.

## 2026-12-20 — Veille : faille PHP corrigée par la mise à jour de GLPI, décisions automatisées
**Type** : décision
**Contexte** : veille des 9 au 20 décembre, en deux passages (64 articles le 10 décembre, 48 le 20 décembre), par lots de 6 articles ; pas de séance le week-end des 13 et 14 décembre (semaine notée comme manquée, synthèse non antidatée).
**Choix / Cause** :
- Faille PHP (CERTFR-2026-AVI-1743, preuves de concept publiques) : l'image GLPI actuelle contient PHP 8.5.12 (concernée), l'image `11.0.14` reconstruite le 20 décembre contient PHP 8.5.14 (corrigée), vérifié dans des conteneurs jetables. #107 devient prioritaire et épinglera l'image par son empreinte, le tag ayant été reconstruit.
- L'avis « PostgreSQL » (AVI-1728) ne concerne que l'extension PostgreSQL Anonymizer, non utilisée.
- CNIL, décisions automatisées (article 22) : le classement d'un ticket ne semble pas concerné, mais les critères d'une intervention humaine réelle servent de grille pour la file d'exceptions (#92).
- Material for MkDocs repousse sa fin de vie au 5 mai 2027 : choix de Zensical inchangé, page de décision complétée. #108 vise Zensical 0.1.6.
**Raison / Résolution** : synthèse rédigée avec l'aide de l'IA, chaque information vérifiée à sa source (API JSON du CERT-FR, CNIL, GitHub, image Docker), à relire et valider par le développeur. Mémoire minimale 1 062 Mo pendant les lots : lots de 4 si Docker Desktop est ouvert.

## 2026-12-20 — GLPI 11.0.14 : failles de GLPI et de PHP corrigées
**Type** : décision
**Contexte** : #107, issue des veilles des 2 et 20 décembre. GLPI 11.0.11 était concerné par cinq failles de GLPI (CERTFR-2026-AVI-1646) et, par son image, par une faille de PHP avec preuves de concept publiques (CERTFR-2026-AVI-1743, PHP 8.5.12).
**Choix / Cause** : passage à `glpi/glpi:11.0.14`, épinglée par tag **et** par empreinte, car le tag a été reconstruit le 20 décembre pour embarquer PHP 8.5.14. Sauvegarde avant la mise à jour : export SQL et copie à froid des deux volumes, hors du dépôt.
**Raison / Résolution** : migration de schéma jouée au démarrage ; contrôles réussis (version en base et page « À propos » en 11.0.14, `db:check_schema_integrity` OK, PHP 8.5.14, compte `glpi_reader` inchangé, extraction incrémentale et API v2 en simulation). Procédure et retour arrière écrits dans `docs/glpi.md`. Alternative écartée : tag seul (la même étiquette peut désigner deux images).

## 2026-12-25 — Rotation du mot de passe de la base GLPI : installation automatique déclenchée
**Type** : incident
**Contexte** : #64. La valeur de `GLPI_DB_PASSWORD` avait été affichée par l'assistant le 8 novembre ; elle devait être considérée comme compromise. Nouvelle valeur générée par le développeur dans `.env` et son gestionnaire de mots de passe, appliquée par `ALTER USER` (SQL par l'entrée standard, aucune valeur affichée). Ancienne valeur refusée (erreur 1045), nouvelle acceptée.
**Choix / Cause** :
- Symptôme : après `up -d --force-recreate`, le journal de `glpi-app` affiche « Unable to connect to database », puis « GLPI is not installed. but auto-install is enabled. Starting installation. », en boucle.
- Cause : le fichier de connexion de GLPI (`/var/glpi/config/config_db.php`) vit dans le volume et gardait l'ancienne valeur. Le script de démarrage de l'image (`/opt/glpi/entrypoint/install.sh`) teste la connexion avec `db:check` ; un code d'erreur ≥ 5 lui fait conclure que GLPI n'est pas installé, et il lance `database:install`.
**Raison / Résolution** : conteneur arrêté aussitôt ; base vérifiée intacte (442 tables, 300 tickets, 61 entités, comptes inchangés) : l'installation a échoué sans écrire. Fichier de connexion réécrit par `database:configure --reconfigure` dans un conteneur ponctuel (`compose run --no-deps --user www-data`), la variable étant développée dans le conteneur ; `db:check` OK, puis redémarrage normal (« GLPI is installed ») et contrôles réussis. Procédure corrigée dans `docs/glpi.md` : réécrire le fichier **avant** de redémarrer. Piste : `GLPI_SKIP_AUTOINSTALL=true` une fois GLPI installé. Incident de réserve possible.

## 2026-12-25 — Échéance de la phase 3 fixée au 8 février 2027
**Type** : décision
**Contexte** : la phase 2 (données, E1) est close. La soutenance, prévue en juillet 2027, pourrait avoir lieu un mois plus tôt. L'assistant proposait le 28 février pour la phase 3 (service IA et modèle, E2 et E3) ; le développeur a demandé une date plus proche.
**Choix / Cause** : jalon au 8 février 2027, soit la fin du sprint 9 et trois sprints complets après le sprint 6.
**Raison / Résolution** : garder du temps pour l'application, les finitions et les répétitions même si la soutenance est avancée. Alternative écartée : le 28 février, trop proche des phases suivantes. L'échéance sera revue à chaque fin de sprint selon la vélocité.

## 2026-12-31 — Avis du CERT-FR rapprochés par la description (#110)
**Type** : décision
**Contexte** : 4 905 systèmes sur 15 614 cités par le CERT-FR n'ont pas d'identifiant de produit, dont Exchange et SQL Server. Leurs avis n'étaient jamais rattachés aux tickets.
**Choix / Cause** : quand l'identifiant est vide, comparer le début de la description à des motifs d'au moins deux mots, déclarés dans `config/product_aliases.yaml`.
**Raison / Résolution** : 1 691 systèmes rattachés ; les rapprochements avis-produit passent de 237 à 304. Alternatives écartées : un motif cherché n'importe où, ou la réutilisation des alias des tickets, qui créent de faux rattachements (un pilote Intel « pour VMware ESXi » relié à ESXi). Effet sur les tickets visible au prochain passage de l'agrégation (PR #121).

## 2026-12-31 — « en » pris pour un mot de passe par le masquage des secrets (#120)
**Type** : bug
**Contexte** : en vérifiant les compteurs de l'agrégation (PR #118), 13 428 « secrets » apparaissaient dans l'historique fictif, dont aucun réel : 9 618 balises `[PASSWORD]` recomptées et 3 810 mots « en » remplacés.
**Choix / Cause** : entre « mot de passe » et « est », l'expression acceptait 40 caractères et franchissait le « ? » : « … le mot de passe de [NAME] ? Il est en … ».
**Raison / Résolution** : la recherche s'arrête à la fin de la phrase (sauf « ? : » d'un formulaire), et une balise existante n'est plus comptée. Mesure : 13 512 secrets comptés avant, 7 après ; seuls les 3 825 « en » ne sont plus masqués ; corpus d'entraînement non touché. Alternative écartée : une liste de mots autorisés, qui laisserait passer un mot de passe faible (PR #122). La relecture a montré que d'autres tournures ne sont pas masquées (« mon mot de passe c'est … ») : #125, à faire avant tout envoi à Groq.

## 2026-12-31 — Administration des comptes : désactiver plutôt que supprimer (#114)
**Type** : décision
**Contexte** : partie API de l'US-14. L'API était en lecture seule ; il fallait créer, modifier et retirer des comptes, avec un accès réservé à l'administrateur.
**Choix / Cause** : pas de `DELETE` (désactivation, sessions révoquées, puis anonymisation par la purge un an après) ; mot de passe provisoire renvoyé une fois, qui n'ouvre que son changement ; dernier administrateur protégé par verrouillage des lignes ; journal avec les noms des champs seulement, **gardé un an** (durée validée par le développeur), migration 007.
**Raison / Résolution** : la suppression casserait la trace des décisions ; sans verrou, deux demandes simultanées pouvaient retirer les deux derniers administrateurs ; journaliser les valeurs aurait recopié des données personnelles (PR #124). Suite : #126.

## 2026-12-31 — Mots de passe en langage courant et mot « urgent » (#125)
**Type** : décision
**Contexte** : « mon mot de passe c'est … » n'était pas masqué, ce qui bloquait tout envoi de ticket à Groq. Les nouvelles règles masquent ces tournures, mais aussi « urgent » dans « mon mot de passe ne marche pas c'est urgent ».
**Choix / Cause** : règles fondées sur le libellé et la forme du mot, sans liste de mots autorisés ; perte de « urgent » acceptée pour le projet.
**Raison / Résolution** : mieux vaut masquer un mot de trop que laisser sortir un mot de passe. Le développeur demande une solution générale avant toute production : repérer l'urgence en local avant le masquage et ne transmettre qu'un indicateur (#132). Alternative écartée : une exception pour « urgent » (PR #131).

## 2026-12-31 — Protocole du benchmark des services LLM (#130)
**Type** : décision
**Contexte** : C7 demande un benchmark. Le compte Groq gratuit est limité à 100 requêtes par jour et par modèle, pour un besoin estimé jusqu'à 450 appels par jour.
**Choix / Cause** : trois modèles Groq et `gemma3:4b` en local, sur 100 messages publics traduits et 30 messages inventés liés à un ticket, dont la priorité est fixée par le développeur avant toute mesure.
**Raison / Résolution** : mesurer sur notre cas et en français plutôt que se fier aux classements publics. Étiqueter avant de voir les réponses évite d'être influencé par un modèle.
