# Sprint 6 — du 15 au 28 décembre 2026

Jalon : fin de la Phase 2 — Données (E1), puis préparation de la Phase 3 — Service IA et modèle (E2, E3).

## Planification

Le sprint a été planifié le 20 décembre, avec la [revue du sprint 5](sprint-05.md). Il tombait pendant les fêtes, sans semaine de formation.

**Objectif du sprint** : solder les tâches reportées, dont la rotation du mot de passe de GLPI, et terminer le rapport E1.

| Issue | Contenu | Points |
|---|---|---|
| #64 | Rotation du mot de passe de la base GLPI | 1 |
| #107 | GLPI 11.0.14 | 2 |
| #108 | Mise à jour de Zensical | 1 |
| #112 | Option `--mark-read-only` du script de veille | 1 |
| #110 | Rapprochement des avis du CERT-FR par la description | 2 |
| #114 | API d'administration des comptes | 3 |

**Périmètre** : 10 points, sur 6 Issues. S'y ajoutaient, sans points, le rapport E1 et la documentation de l'agrégation.

## Changements en cours de sprint

- **#120** (1 point), défaut du masquage des secrets trouvé en vérifiant les chiffres de l'agrégation : créée pendant le sprint, sans y être ajoutée. Elle devait être corrigée avant la phase 3.
- **Échéance de la phase 3** avancée au 8 février 2027 à la demande du développeur, car la soutenance pourrait avoir lieu dès juin.

## Revue (31 décembre 2026)

**Points terminés au 28 décembre** : 5 sur 10 (#64, #107, #108, #112). **Terminées le 31 décembre**, trois jours après la fin du sprint : #110 et #114 (5 points), ainsi que #120.

Vitesse : 5 points dans les dates du sprint. Les 5 autres, et le point de #120, comptent pour la période suivante.

**Livré** :

| Issue | Résultat | Compétence |
|---|---|---|
| #107, #64 | GLPI 11.0.14, image épinglée par son empreinte, qui corrige aussi une faille de PHP ; mot de passe de la base changé | C4, C17 |
| #108 | Zensical 0.1.6 : une image manquante fait échouer la construction du site | Documentation accessible |
| #112 | Articles de veille marqués comme lus sans relancer les résumés ; premier essai réel réussi le 31 décembre | C6 |
| #110 (31 décembre) | Avis du CERT-FR rapprochés par la description quand l'identifiant manque : de 237 à 304 rattachements, Exchange et SQL Server compris | C3 |
| #114 (31 décembre) | Comptes créés, modifiés et désactivés par l'API, avec journal et protection du dernier administrateur | C5, C17 |
| #120 (31 décembre) | Le mot « en » n'est plus pris pour un mot de passe | C3, C4 |

**Faits marquants** :

- **Le rapport E1 est assemblé** dans le template du formateur. Il reste la relecture de la mise en page, les remerciements et une capture.
- **Les jalons des phases 1 et 2 sont clos.**
- **Deux synthèses de veille**, les 20 et 31 décembre. La première a rendu urgente la mise à jour de GLPI ; la seconde a relevé que le CERT-FR publie désormais moins d'avis.

## Rétrospective

*Propositions de l'assistant, à valider ou ajuster par le développeur.*

**Ce qui a bien marché** :

- **La dette de sécurité est soldée** : #64, reportée deux fois, a été faite avec la mise à jour de GLPI, après une sauvegarde.
- **Vérifier les chiffres avant de les publier** a permis de trouver le défaut du mot « en ».
- **Deux agents en parallèle** sur des sujets indépendants (#114 et #120), chacun relu avec des tests rejoués.

**Ce qui a freiné** :

- **La moitié des points finie après la date** : le sprint a commencé en pratique le 20 décembre, au lieu du 15.
- **Un incident pendant la rotation du mot de passe** : GLPI a lancé une installation automatique au redémarrage. La base est restée intacte, et la procédure a été corrigée.
- **Pas de veille le week-end des 26 et 27 décembre**, et FreshRSS arrêté plusieurs jours : des articles ont sans doute été perdus.

**Actions proposées pour le sprint 7** :

1. **Planifier le sprint à sa date de début**, pour utiliser les deux semaines.
2. **Lancer FreshRSS une fois en milieu de semaine**, en plus du week-end.
3. **Commencer la phase 3** : benchmark des services LLM (C7) et réduction de l'écart avec les vrais tickets (#50).
4. **Traiter #125 avant tout envoi à Groq** : des mots de passe écrits en langage courant ne sont pas encore masqués.
