# User stories

**Statut** : validées par le développeur le 2 décembre 2026 · **Compétence** : C14 (spécifications fonctionnelles et objectifs d'accessibilité), C16 (backlog produit)

Cette page décrit **ce que l'application apporte à chaque utilisateur**, sous forme de user stories. Elle fait le lien entre la [note de cadrage](../cadrage.md) (acteurs, objectifs), la [conception du tri](../conception-tri.md) (fonctionnement) et le backlog du [GitHub Project](https://github.com/users/timdazayous/projects/2).

## Organisation

- **Une story = un besoin d'utilisateur**, écrit « En tant que… je veux… afin de… ». Les tâches techniques (base, CI, monitoring) restent des Issues séparées, rattachées à la story qu'elles servent.
- **Les scénarios** suivent le format « Étant donné… Quand… Alors… » (Gherkin) : chaque scénario se lit sans connaître le code et se transforme directement en test automatisé.
- **Chaque story encore à faire a son Issue**, avec le label `user-story`, dans le backlog du Project. Une story est terminée quand tous ses scénarios passent en test et que ses critères d'accessibilité sont vérifiés.
- **Priorité MoSCoW** : *Must* (indispensable au projet), *Should* (important), *Could* (bonus si le temps le permet).

**Alternatives écartées** :

- **Taiga** comme outil de backlog. Il ferait double emploi avec le GitHub Project, qui relie directement une story à la Pull Request qui la réalise (`Closes #N`).
- **Le texte libre** pour les critères. Il est moins vérifiable que des scénarios.

## Choix de périmètre

Ces choix ont été décidés par le développeur le 2 décembre 2026 :

| Question | Décision | Raison | Alternative écartée |
|---|---|---|---|
| Écran pour les clients | **Non**, l'API seulement (US-13) | Le MSP a déjà un portail client (GLPI). Le front reste centré sur les techniciens et le responsable, ce qui concentre l'effort d'accessibilité. | Un écran « mes tickets », qui ajouterait une interface entière à rendre accessible |
| Administration des comptes | **Un écran réservé à l'administrateur** (US-14) | Plus simple et plus sûr qu'une ligne de commande pour un responsable non développeur. Démontre aussi la gestion des droits dans l'application (C17). Le script reste pour créer le premier compte administrateur | Le script seul : rapide, mais réservé à quelqu'un qui a accès au serveur et au `.env` |

## Objectifs d'accessibilité

L'interface vise la **conformité au RGAA 4.1, niveau AA**, ce qui correspond aux critères WCAG 2.1 de niveaux A et AA. Le RGAA est le référentiel français, et le niveau AA est celui qu'il exige. Les critères qui reviennent dans plusieurs stories :

| Objectif | Critère WCAG | Vérification prévue |
|---|---|---|
| Tout se fait au clavier, avec un focus visible | 2.1.1, 2.4.7 | Parcours complet au clavier, sans souris |
| Une information n'est jamais portée par la seule couleur (priorité, confiance, alerte) | 1.4.1 | Libellé ou icône avec texte à côté de chaque couleur |
| Contraste du texte d'au moins 4,5:1 | 1.4.3 | Outil de contraste et audit automatique (axe-core) |
| Les champs ont des étiquettes et les erreurs sont décrites en texte | 3.3.1, 3.3.2 | Audit automatique et lecture au lecteur d'écran (NVDA) |
| Le nom accessible d'un bouton ou d'un lien contient son texte visible (un `aria-label` reprend l'intitulé affiché), pour la commande vocale | 2.5.3 | Audit automatique et revue des `aria-label` (veille du 2 décembre 2026) |
| Les messages d'état sont annoncés sans déplacer le focus (« Ticket enregistré ») | 4.1.3 | Lecture au lecteur d'écran |
| Les tableaux de données ont des en-têtes | 1.3.1 | Audit automatique |
| Les graphiques ont une alternative textuelle (tableau ou résumé) | 1.1.1 | Revue manuelle |
| Pas de déconnexion sans avertissement | 2.2.1 | Test de l'expiration de session |

Les audits automatiques entreront dans la CI de l'application (phase 4). Les tests au lecteur d'écran sont manuels et seront tracés dans le rapport E4.

## Vue d'ensemble

| N° | Story | Acteur | MoSCoW | État | Issue |
|---|---|---|---|---|---|
| US-01 | Classement automatique d'un ticket entrant | Technicien | Must | À faire | #91 |
| US-02 | File d'exceptions | Technicien | Must | À faire | #92 |
| US-03 | Correction après coup | Technicien | Must | À faire | #93 |
| US-04 | Regroupement des alertes répétées | Technicien | Should | À faire | #94 |
| US-05 | Revue de priorité proposée par l'IA | Technicien | Must | À faire | #95 |
| US-06 | Résumé IA d'un ticket | Technicien | Could | À faire | #96 |
| US-07 | Tableau de bord de la qualité du tri | Responsable | Must | À faire | #97 |
| US-08 | Alerte de qualité et validation d'un nouveau modèle | Responsable | Must | À faire | #98 |
| US-09 | Volumes et respect des SLA | Responsable | Should | API faite, écran à faire | #99 |
| US-10 | Données personnelles protégées et purgées | DPO | Must | **Fait** | #53, #59, #78, #80, #82 |
| US-11 | Lecture journalisée d'une identité | Responsable | Must | **Fait** | #86, #87 |
| US-12 | Connexion et session | Tous | Must | API faite, écran à faire | #100 |
| US-13 | Un client ne voit que ses tickets | Client | Should | **Fait** (API) | #86, #87 |
| US-14 | Administration des comptes | Administrateur | Should | API faite, écran à faire | #106 |
| US-15 | Données de référence sur un ticket | Technicien | Should | API faite, écran à faire | #101 |

## A. Tri automatique

### US-01 : classement automatique d'un ticket entrant

**En tant que** technicien N1, **je veux** que chaque ticket entrant soit classé (catégorie, type, priorité, équipe) et créé seul quand le modèle est sûr de lui, **afin de** ne plus trier la file à la main.

**Contexte** : 250 à 450 éléments arrivent chaque jour dans une file unique (voir le cadrage). Les alertes de supervision structurées suivent des règles ; le texte libre passe par le classifieur entraîné dans le projet (voir la conception du tri).

```gherkin
Scénario : ticket classé avec une confiance suffisante
  Étant donné un message « Impossible d'imprimer depuis ce matin » du client C012
  Et un seuil de confiance fixé par le responsable
  Quand le modèle propose la catégorie « impression » avec une confiance au-dessus du seuil
  Alors le ticket est créé avec sa catégorie, son type, sa priorité et son équipe
  Et la proposition, sa confiance et la version du modèle sont enregistrées

Scénario : alerte de supervision structurée
  Étant donné une alerte Zabbix « disque plein » sur un serveur du client C003
  Quand elle arrive
  Alors elle est classée par les règles de supervision, sans appel au modèle
```

**Critères d'acceptation** :

- Le texte est pseudonymisé avant le classement. Aucun contenu de ticket n'apparaît dans les journaux.
- La décision automatique est tracée : version du modèle, confiance et seuil appliqué.
- Le seuil se règle sans modifier le code.

**Compétences** : C9, C10, C14.

### US-02 : file d'exceptions

**En tant que** technicien, **je veux** voir les tickets dont le classement est incertain, avec la proposition du modèle et sa confiance, **afin de** les valider ou les corriger rapidement.

```gherkin
Scénario : accepter une proposition
  Étant donné un ticket en exception, proposé « messagerie » avec une confiance de 52 %
  Quand j'accepte la proposition
  Alors le ticket est créé avec cette classification
  Et ma décision est enregistrée pour le ré-entraînement

Scénario : corriger une proposition
  Étant donné le même ticket
  Quand je choisis la catégorie « réseau » et l'équipe « infrastructure »
  Alors le ticket est créé avec ma correction
  Et la proposition initiale et ma correction sont toutes deux enregistrées
```

**Critères d'acceptation** :

- La file se trie par ancienneté et par priorité proposée.
- **Accessibilité** :
  - le niveau de confiance est écrit en texte (« 52 %, incertain »), pas seulement en couleur (1.4.1) ;
  - la file se traite entièrement au clavier (2.1.1) ;
  - les boutons « Accepter », « Corriger » et « Refuser » gardent leur intitulé visible dans leur nom accessible (2.5.3) ;
  - la validation est annoncée par un message d'état (4.1.3).

**Compétences** : C10, C14, C17.

### US-03 : correction après coup

**En tant que** technicien, **je veux** corriger la classification d'un ticket créé automatiquement, **afin que** le modèle apprenne de son erreur.

```gherkin
Scénario : corriger un ticket créé automatiquement
  Étant donné un ticket créé automatiquement en « poste de travail »
  Quand je le reclasse en « sécurité »
  Alors la correction est enregistrée avec la classification d'origine
  Et le ticket compte comme « corrigé » dans le tableau de bord de la qualité (US-07)
```

**Critères d'acceptation** :

- Les corrections entrent dans le jeu de ré-entraînement suivant.
- **Accessibilité** : les listes de choix ont une étiquette (3.3.2).

**Compétences** : C11, C13, C14.

### US-04 : regroupement des alertes répétées

**En tant que** technicien, **je veux** qu'une alerte de supervision qui se répète ne crée pas un ticket à chaque fois, **afin de** ne pas noyer la file sous des doublons.

```gherkin
Scénario : alerte répétée sur un ticket ouvert
  Étant donné un ticket ouvert pour l'alerte « sauvegarde en échec » sur le serveur SRV-01 du client C007
  Quand la même alerte arrive de nouveau
  Alors aucun nouveau ticket n'est créé
  Et la répétition est ajoutée au ticket ouvert, avec sa date
```

**Critères d'acceptation** :

- La clé de regroupement (client, équipement, type d'alerte) est documentée dans la conception du tri.
- Une alerte qui revient après la clôture du ticket en crée un nouveau.

**Compétences** : C14.

## B. Revue de priorité

### US-05 : revue de priorité proposée par l'IA

**En tant que** technicien, **je veux** être prévenu quand un client signale une urgence dans un message lié à un ticket ouvert, **afin de** relever la priorité sans relire chaque message.

**Contexte** : la réévaluation est faite par le service LLM (Groq, avec Ollama en secours). Elle est toujours proposée à un humain, jamais appliquée seule.

```gherkin
Scénario : hausse de priorité proposée
  Étant donné un ticket ouvert en priorité « basse »
  Quand le client écrit « on a une démo client demain à 9 h, c'est bloquant »
  Alors une hausse vers « haute » est proposée en revue de priorité
  Et la proposition indique l'échéance, une justification et la mention « Généré par IA »

Scénario : proposition refusée
  Étant donné cette proposition en revue
  Quand je la refuse
  Alors la priorité reste inchangée
  Et le refus est enregistré pour mesurer la qualité des propositions

Scénario : service LLM indisponible
  Étant donné que Groq répond « 429 Too Many Requests »
  Quand un message client arrive
  Alors la demande est relancée, puis envoyée à Ollama
  Et le message n'est jamais perdu
```

**Critères d'acceptation** :

- Le message est pseudonymisé avant tout envoi à Groq.
- La mention « Généré par IA » est visible et lisible par un lecteur d'écran (AI Act, #31).
- **Accessibilité** : la nouvelle proposition est annoncée par un message d'état (4.1.3).

**Compétences** : C8, C10, C14.

### US-06 : résumé IA d'un ticket (optionnel)

**En tant que** technicien, **je veux** un résumé de quelques lignes d'un long ticket, **afin de** comprendre le problème sans lire tout l'échange.

```gherkin
Scénario : résumé à la demande
  Étant donné un ticket de 12 messages
  Quand je demande son résumé
  Alors un résumé de 5 lignes au plus s'affiche, marqué « Généré par IA »
```

**Critères d'acceptation** :

- Le résumé est fait à la demande et jamais pour tous les tickets, par sobriété (éco-conception).
- Le texte est pseudonymisé avant l'envoi.

**Compétences** : C8, C17.

## C. Pilotage de la qualité

### US-07 : tableau de bord de la qualité du tri

**En tant que** responsable du service desk, **je veux** suivre le taux d'automatisation, les corrections et la dérive des données, **afin de** savoir si le tri automatique reste fiable.

```gherkin
Scénario : consulter la qualité de la semaine
  Étant donné les tickets classés depuis lundi
  Quand j'ouvre le tableau de bord
  Alors je vois le taux d'automatisation, le taux de corrections et le macro-F1 sur les tickets corrigés
  Et chaque graphique a un tableau de données équivalent
```

**Critères d'acceptation** :

- Les indicateurs sont ceux du cadrage, avec leurs cibles.
- **Accessibilité** :
  - les graphiques ont une alternative textuelle (1.1.1) ;
  - les tableaux ont des en-têtes (1.3.1) ;
  - les seuils sont signalés par du texte, pas seulement par une couleur (1.4.1).

**Compétences** : C11, C20.

### US-08 : alerte de qualité et validation d'un nouveau modèle

**En tant que** responsable, **je veux** être alerté quand la qualité baisse, et valider toute nouvelle version du modèle avant son activation, **afin de** garder la maîtrise du tri.

```gherkin
Scénario : dérive détectée
  Étant donné un seuil d'alerte sur le taux de corrections
  Quand ce taux dépasse le seuil sur 7 jours
  Alors une alerte est envoyée au responsable

Scénario : nouvelle version du modèle
  Étant donné des corrections accumulées depuis le dernier entraînement
  Quand la CI ré-entraîne le modèle
  Alors une Pull Request est ouverte avec le rapport d'évaluation, comparé à la version active
  Et la nouvelle version n'est activée qu'après la fusion de cette PR
```

**Critères d'acceptation** :

- Les seuils sont documentés et réglables.
- Le score annoncé est celui des **vrais tickets**, jamais celui de la validation (voir le corpus).

**Compétences** : C11, C12, C13, C20.

### US-09 : volumes et respect des SLA

**En tant que** responsable, **je veux** consulter les volumes de tickets et le respect des SLA par client, par mois ou par équipe, **afin de** préparer mes revues de service.

```gherkin
Scénario : respect des SLA sur un trimestre
  Étant donné les tickets clos du client C012 entre janvier et mars
  Quand je demande le respect des SLA par mois
  Alors je vois, pour chaque mois, le nombre de tickets et la part résolue dans les délais
```

**Critères d'acceptation** :

- L'API est faite (`/statistiques`, #87), et l'écran est à faire.
- **Accessibilité** : les chiffres sont disponibles en tableau, pas seulement en graphique (1.1.1, 1.3.1).

**Compétences** : C5 (fait), C17.

## D. Données et conformité

### US-10 : données personnelles protégées et purgées (faite)

**En tant que** DPO, **je veux** que les données personnelles soient pseudonymisées ou chiffrées, jamais envoyées en clair à un service externe, et supprimées à échéance, **afin de** respecter le RGPD.

```gherkin
Scénario : purge à échéance
  Étant donné un demandeur dont le dernier ticket est clos depuis plus de 3 ans
  Quand la purge mensuelle s'exécute
  Alors son identité chiffrée est supprimée
  Et le rapport ne contient que des compteurs
```

**Réalisé** :

- extraction pseudonymisée (#53) ;
- masquage des noms (#59) ;
- registre des traitements (#78) ;
- identités chiffrées en AES-256-GCM (#82) ;
- purge des cas oubliés (#80).

Voir le [registre des traitements](../rgpd/registre-traitements.md).

**Compétences** : C4.

### US-11 : lecture journalisée d'une identité (faite)

**En tant que** responsable, **je veux** pouvoir lire l'identité réelle d'un demandeur quand c'est nécessaire, **afin de** le recontacter. Chaque lecture laisse une trace.

```gherkin
Scénario : lecture par un responsable
  Étant donné un compte responsable
  Quand il demande l'identité du demandeur D0042
  Alors l'identité est renvoyée
  Et la lecture est inscrite au journal des accès avant la réponse

Scénario : lecture refusée
  Étant donné un compte technicien
  Quand il demande la même identité
  Alors il reçoit 403
```

**Compétences** : C4, C5.

## E. Accès

### US-12 : connexion et session

**En tant qu'**utilisateur, **je veux** me connecter, et que ma session se renouvelle sans que je perde mon travail, **afin de** travailler en sécurité sans être interrompu.

```gherkin
Scénario : identifiants incorrects
  Étant donné une adresse inconnue
  Quand je tente de me connecter
  Alors je reçois le même message que pour un mauvais mot de passe

Scénario : session renouvelée
  Étant donné une session ouverte depuis 14 minutes
  Quand je continue à travailler
  Alors mon jeton est renouvelé sans que je doive me reconnecter
```

**Critères d'acceptation** :

- L'API est faite : JWT de 15 minutes, rafraîchissement avec rotation, Argon2id, limite de 5 essais par minute.
- **Accessibilité** :
  - pas de déconnexion sans avertissement, avec la possibilité de prolonger la session (2.2.1) ;
  - les champs ont une étiquette (3.3.2) ;
  - les erreurs sont décrites en texte (3.3.1).

**Compétences** : C5 (fait), C10, C17.

### US-13 : un client ne voit que ses tickets (faite, API)

**En tant que** client du MSP, **je veux** consulter mes tickets depuis le portail de mon prestataire, **afin de** suivre mes demandes, sans jamais voir celles des autres entreprises.

```gherkin
Scénario : ticket d'une autre entreprise
  Étant donné un compte client de l'entreprise C061
  Quand il demande un ticket de l'entreprise C062
  Alors il reçoit 404, comme pour un ticket inexistant
```

**Compétences** : C5 (OWASP API1).

### US-14 : administration des comptes

**En tant qu'**administrateur, **je veux** créer, modifier et désactiver les comptes et leur rôle depuis l'interface, **afin de** contrôler qui accède à l'application sans passer par la ligne de commande.

**Contexte** : `scripts/create_user.py` (#86) demande un accès au serveur et au `.env` ; il reste utile pour créer le **premier** compte administrateur, à l'installation. Les endpoints d'écriture, réservés au rôle administrateur, sont faits (#114, voir les [spécifications de l'API](../api/specifications.md#administration-des-comptes)) ; l'écran reste à faire (#106).

```gherkin
Scénario : créer un compte technicien
  Étant donné un compte administrateur connecté
  Quand je crée le compte « Camille Martin », rôle technicien, équipe « infrastructure »
  Alors le compte est créé, avec un mot de passe provisoire à changer à la première connexion
  Et la création est inscrite au journal (qui, quand, quel compte), sans le mot de passe

Scénario : désactiver un compte
  Étant donné un technicien qui quitte le MSP
  Quand je désactive son compte
  Alors il ne peut plus se connecter
  Et ses sessions en cours sont révoquées
  Et ses décisions passées restent rattachées à son compte

Scénario : accès refusé
  Étant donné un compte responsable
  Quand il ouvre l'écran d'administration ou appelle ses endpoints
  Alors il reçoit 403

Scénario : dernier administrateur
  Étant donné qu'il ne reste qu'un administrateur actif
  Quand il tente de se désactiver ou de changer son propre rôle
  Alors l'action est refusée avec un message explicatif
```

**Critères d'acceptation** :

- Seul le rôle administrateur y accède (OWASP API5 : contrôle d'accès par fonction). Un compte client doit toujours être rattaché à une entreprise, et un technicien à une équipe.
- Les mots de passe sont hachés en Argon2id et ne sont jamais affichés après leur création, ni écrits dans les journaux.
- Une désactivation n'efface rien : l'anonymisation suit la règle du registre (un an après le départ).
- **Accessibilité** :
  - les champs du formulaire ont une étiquette (3.3.2) ;
  - les erreurs sont décrites en texte, à côté du champ (3.3.1) ;
  - une action irréversible demande une confirmation accessible au clavier (2.1.1) ;
  - le nom accessible de chaque bouton d'action contient son intitulé visible, par exemple « Désactiver » (2.5.3) ;
  - le résultat est annoncé par un message d'état (4.1.3).

**Compétences** : C17 (gestion des droits et des accès), C10.

## F. Données de référence

### US-15 : données de référence sur un ticket

**En tant que** technicien, **je veux** voir sur un ticket si le produit cité est en fin de support, s'il fait l'objet d'avis du CERT-FR ou de problèmes connus de Windows, **afin de** diagnostiquer plus vite.

**Contexte** : ces données viennent des sources du bloc E1 (endoflife.date, CERT-FR, Microsoft Learn). Elles sont déjà en base et exposées par l'API, mais pas encore affichées.

```gherkin
Scénario : produit en fin de support
  Étant donné un ticket qui cite « Windows 10 »
  Quand je l'ouvre
  Alors je vois « Fin de support : 14 octobre 2025 »
  Et les avis du CERT-FR liés à ce produit, avec leur lien
```

**Critères d'acceptation** :

- **Accessibilité** :
  - les liens ont un intitulé explicite (2.4.4) ;
  - la mention « fin de support » est en texte, pas seulement en couleur (1.4.1).

**Compétences** : C1 (sources), C17.
