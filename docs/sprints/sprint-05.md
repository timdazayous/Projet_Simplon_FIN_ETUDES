# Sprint 5 — du 1er au 14 décembre 2026

Jalon : Phase 2 — Données (E1), fin prévue le 13 décembre.

## Planification

Le sprint a été planifié le 30 novembre, à la reprise après le [sprint 4](sprint-04.md) interrompu. La première semaine était une **semaine de formation à l'école** : le développeur pouvait consacrer des journées entières au projet.

**Objectif du sprint** : terminer la chaîne de données de l'E1, de la cinquième source (big data) jusqu'à l'API, et relancer la veille.

Contenu prévu : #62 et #63 (big data, une seule PR), #55 (veille automatisée), #59 (masquage des noms), #64 (rotation du mot de passe de la base GLPI, avec le développeur).

## Changements en cours de sprint

La semaine de formation a permis d'aller bien au-delà du plan. Les Issues suivantes ont été ajoutées au fil de l'eau, chacune parce qu'elle était l'étape suivante de la chaîne de données :

| Date | Ajout | Raison |
|---|---|---|
| 1er décembre | #68, tests Spark dans la CI | Les tests big data ne tournaient qu'en local |
| 1er décembre | #71, agrégation des cinq sources | Étape suivante une fois les cinq sources en place (C3) |
| 1er décembre | #73, bug du scraping Windows | Le format des dates avait changé sur Microsoft Learn |
| 1er décembre | #76, #78, #82, #84 | Base PostgreSQL, registre RGPD et import (C4) |
| 1er et 2 décembre | #86, #87 | API de données (C5) |
| 2 décembre | #80, #102 | Purge des cas oubliés (RGPD) ; conteneur et supervision de l'API (template du rapport E1) |

Sans Issue, mais tracés par une PR : le modèle de données Merise, co-construit en séance (PR #75), les user stories (PR #104) et trois PR de veille (#109, #111, #113).

**Périmètre final** : 64 points, sur 16 Issues.

## Revue (20 décembre 2026)

La revue, prévue le 14 décembre, a eu lieu le 20 décembre.

**Points terminés** : 63 sur 64, sur 15 Issues. **Non terminée** : #64, la rotation du mot de passe de la base GLPI (1 point), qui doit se faire avec le développeur. Elle passe au sprint 6.

Vitesse : 15 points au sprint 1, 15 au sprint 2, 39 au sprint 3, 0 au sprint 4 (interrompu), **63 au sprint 5**. Ce chiffre vient surtout de la semaine de formation : il ne sert pas de référence pour une semaine normale en alternance.

**Livré** :

| Issue | Résultat | Compétence |
|---|---|---|
| #62, #63, #68 | Cinquième source : 500 000 tickets sur 3 ans en Parquet, lus par Spark ; 5 requêtes Spark SQL avec 4 optimisations mesurées ; tests dans la CI | C1, C2 |
| #73 | Scraping Windows réparé : dates lues sans ambiguïté, une source en échec est exclue au lieu de tout arrêter | C1 |
| #59 | Noms de personnes absents de GLPI masqués (signatures, personnes citées) | RGPD |
| #71 | Agrégation des cinq sources : 513 139 enregistrements lus, 391 953 gardés, en moins de 5 minutes | C3 |
| #76, #84 | Base PostgreSQL 18.6 en Docker : schéma issu du modèle Merise, trois rôles, migrations | C4 |
| #78, #80 | Registre des traitements, procédures de tri avec leur fréquence, purge automatique | C4 (RGPD) |
| #82 | Import de 383 023 tickets en 41 secondes, identités chiffrées (AES-256-GCM) | C4 |
| #86, #87 | API de données : 25 endpoints, JWT, compte client limité à son entreprise (OWASP API1), 97 tests | C5 |
| #102 | API en conteneur, supervision par Uptime Kuma, test de panne réussi | C5 |
| #55 | Veille automatisée : résumés par un modèle local (Ollama), avis rédigé par le développeur | C6 |

**Faits marquants** :

- **Toutes les compétences de l'E1 (C1 à C5) sont couvertes techniquement.** Le jalon « Phase 2 — Données » est atteint pour le code. Le rapport E1 est rédigé de C1 à C5 ; il reste la conclusion, les annexes et le report dans le template du formateur.
- **La veille a repris** : trois synthèses (2, 7 et 10 décembre, la dernière à rédiger), une nouvelle source (BleepingComputer), proposée par le développeur à partir de son travail en MSP. Une information de veille a fait découvrir une limite du projet : 31 % des systèmes cités par le CERT-FR n'ont pas d'identifiant de produit (#110).
- **Les user stories sont écrites** (15 stories, critères d'accessibilité RGAA), ce qui prépare l'E4.

## Rétrospective (20 décembre 2026)

Les propositions de l'assistant ont été validées par le développeur le 20 décembre 2026.

**Ce qui a bien marché** :

- **La semaine de formation a été très bien utilisée** : toute la chaîne de données de l'E1 a été construite en une semaine, Issue par Issue, chacune relue et fusionnée.
- **Le rapport E1 est écrit au fil de l'eau**, section par section, avec une relecture à chaque fois. Les chiffres viennent des rapports réels, pas de la documentation, ce qui a permis de corriger plusieurs erreurs avant le rapport final.
- **L'expertise MSP du développeur** a de nouveau compté : choix de BleepingComputer, exemples de terrain sur la correction rapide des failles critiques (pour l'oral), arbitrages sur les durées de conservation et sur la pagination de l'API.
- **Les décisions du développeur sont tracées** : chaque arbitrage figure dans la doc avec son alternative écartée, et dans le mémo oral.

**Ce qui a freiné** :

- **La mémoire du poste pendant la veille** : plusieurs lancements arrêtés sous 1 Go libre. La cause (le cache de prompts du serveur de modèle grossit à chaque appel) a été trouvée après une fausse piste. Solution : des lots de 6 articles, en déchargeant le modèle entre deux lots.
- **Une erreur de l'assistant** : la première surveillance de la mémoire visait tous les processus Python du poste, et non le seul script de veille. Elle a été corrigée pour viser un seul processus par son numéro.
- **La rotation du mot de passe de la base GLPI** (#64) est reportée pour la deuxième fois. C'est une dette de sécurité connue.
- **La charge de relecture** : 63 points en deux semaines, c'est beaucoup à lire et à défendre. C'était possible grâce à la semaine de formation, pas en temps normal.
- **La documentation de l'agrégation** est en retard : elle décrit encore l'essai du 30 novembre, pas le passage complet du 1er décembre.

**Actions proposées pour le sprint 6** :

1. **Faire #64 en premier**, en début de sprint, avec le développeur (environ 15 minutes).
2. **Revenir à une ambition d'environ 10 à 15 points** : le sprint tombe pendant les fêtes, sans semaine de formation.
3. **Terminer le rapport E1** (conclusion, annexes, template .docx) et mettre à jour la doc de l'agrégation : ce sont les dernières traces de la phase 2.
4. **Veille chaque week-end, par lots**, Chrome fermé pendant le traitement ; #112 pour marquer les articles comme lus sans relancer les résumés.
5. **Clore le jalon « Phase 2 — Données »** une fois #64 faite, et créer le jalon de la phase 3 (service IA et modèle, E2 et E3).
