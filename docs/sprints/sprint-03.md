# Sprint 3 — du 3 au 16 novembre 2026

Jalon : Phase 2 — Données (E1), fin prévue le 13 décembre.

## Planification

Le sprint a été planifié en deux temps :

- **Pendant le sprint 2** (21 au 31 octobre) : 20 points réalisés en avance par les agents, pendant que le développeur avait peu de temps (#13, #26, #29, #41, #42, #45), puis #46, la répartition du corpus et la relecture des tickets de référence.
- **Le 7 novembre**, une fois GLPI démarré : quatre Issues pour 13 points et deux PR principales (voir le JOURNAL du 7 novembre) :
    - #52, injection des tickets générés dans GLPI par l'API v2 ;
    - #53, extraction SQL pseudonymisée ;
    - #54, convention de balises et jeu de réglage ;
    - #35, migration de la documentation vers Zensical.

**Objectif du sprint** : mettre en place quatre des cinq sources de données et assembler le corpus d'entraînement.

## Changements en cours de sprint

| Date | Changement | Raison |
|---|---|---|
| 8 novembre 2026 | #58 « Entités GLPI créées sans nom » (3 points) ajoutée au sprint | Bug découvert pendant l'essai réel de l'injection, retenu comme candidat pour l'incident E5. Débogué avec le développeur. |
| 8 novembre 2026 | #59 « Masquer les noms absents de GLPI » créée, laissée au backlog | Limite du masquage mesurée pendant l'essai réel. À corriger avant tout vrai ticket et tout envoi à Groq. |

**Périmètre final** : 39 points.

## Revue (29 novembre 2026)

La revue, prévue le 16 novembre, a eu lieu le 29 novembre : le développeur était malade, puis très pris par son alternance (voir le [sprint 4](sprint-04.md)).

**Points terminés** : 39, sur 13 Issues. Il n'y a rien de non terminé. Vitesse des sprints précédents : 15 points au sprint 1, 15 au sprint 2.

**Livré**, avec la difficulté ressentie par le développeur :

| Issue | Résultat | Difficulté |
|---|---|---|
| #26 | Générateur de tickets et d'alertes synthétiques, reproductible | Moyenne |
| #29 | 8 939 tickets publics traduits en français sur CPU, avec OPUS-MT | Faible pour le développeur. Le traitement a été long sur le poste : deux passes de 4 heures. |
| #41, #42 | Deux sources de type API REST : endoflife.date et les avis du CERT-FR | Faible |
| #45 | Source de type scraping : problèmes connus des mises à jour Windows, sur Microsoft Learn | Moyenne, à cause des conditions d'utilisation : aucun contenu Microsoft n'est versionné. |
| #46 | Corpus réparti, 50 vrais tickets relus par le développeur, 94 % d'accord | Exigeante : il fallait prendre le temps de bien relire. |
| #54 | Convention unique de balises ; 457 vrais tickets répartis en 319 de test et 138 de réglage | Moyenne |
| #52, #53 | 300 tickets injectés dans GLPI par l'API, puis extraits en SQL par un compte en lecture seule, avec pseudonymisation à l'import | Entre moyenne et élevée : les droits et le fonctionnement de l'API de GLPI sont plus complexes que prévu. |
| #58 | Incident résolu de bout en bout : reproduction, cause trouvée dans le code de GLPI, correction validée, réinjection | Élevée, mais intéressante |
| #13, #35 | Documentation migrée vers Zensical avant la fin de vie de Material for MkDocs | Faible |

**Faits marquants** :

- **Quatre sources sur cinq sont en place** : fichier, API REST, scraping et base de données. Il reste le big data.
- **Un écart mesuré tôt plutôt qu'un faux bon score** : un modèle simple obtient un macro-F1 de 0,89 sur la validation, mais de 0,30 sur de vrais tickets. Les vrais tickets sont beaucoup plus courts que les tickets générés. Ce point est suivi dans #50.
- **Un incident réel, tracé de l'Issue à la PR** (#58, PR #61). Il est retenu comme **incident de réserve**. Le développeur préfère présenter à l'épreuve E5 un incident de l'API en pré-production, détecté par une alerte du monitoring.

## Rétrospective (29 novembre 2026)

Les propositions de l'assistant ont toutes été validées par le développeur, avec les précisions indiquées.

**Ce qui a bien marché** :

- Le travail en binôme sur GLPI : premier démarrage, essai réel, puis débogage de #58. Le développeur a suivi chaque étape et peut défendre l'incident seul.
- Le regroupement d'Issues liées dans une même PR (#57 couvre #52 et #53) a réduit le nombre de relectures sans les rendre illisibles.
- L'expertise MSP du développeur a été décisive : relecture des 50 tickets, et règle « une catégorie de moins de 20 vrais tickets va entièrement au test ».
- Les garde-fous ont joué leur rôle : l'injection s'est arrêtée à la première entité sans nom, au lieu d'en créer soixante.

**Ce qui a freiné** :

- **La veille est à l'arrêt** : aucune synthèse depuis le 21 octobre. C'est le principal risque pour la compétence C6. Le développeur souhaite automatiser le tri et la synthèse, puis lire et valider la synthèse produite.
- **Une erreur de l'assistant** : le mot de passe de la base GLPI a été affiché en clair dans une commande. Sa rotation n'est pas encore faite.
- **La charge de relecture est restée lourde** : 39 points, au-delà de l'ambition visée. L'action du sprint 2, « fixer l'ambition par le temps de relecture », n'a été appliquée qu'à moitié.
- **Le sprint 4 n'a pas eu lieu.** Le développeur, en alternance, a eu beaucoup d'interventions sur site, deux gros projets au travail et deux semaines de maladie. La fatigue empêchait de travailler en dehors du temps de travail.

**Actions pour le sprint 5** :

1. Profiter de la **semaine de formation à l'école** (du 1er au 5 décembre), où le développeur peut consacrer des journées entières au projet. Le volume de relecture peut donc être plus élevé que d'habitude cette semaine-là.
2. **Automatiser la veille dans la semaine** (#55) et valider la première synthèse automatique le week-end suivant. Les semaines manquées sont notées comme telles, sans synthèse antidatée.
3. Faire la **rotation du mot de passe de la base GLPI** avec le développeur.
4. **Garder le jalon « Phase 2 — Données » au 13 décembre** et faire le point à la fin du sprint 5. Le développeur préfère tenter d'avancer pendant sa semaine de formation plutôt que de décaler le jalon dès maintenant.
5. Contenu du sprint : #59, masquage des noms, prérequis RGPD ; début du big data (Parquet et Spark), la 5ᵉ source.
