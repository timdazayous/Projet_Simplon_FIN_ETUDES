# Modèle de données (Merise)

Cette page décrit la base de données de l'application : les tickets, leurs messages, les prédictions du modèle, les décisions des techniciens et les référentiels. Le modèle a été construit en séance, étape par étape, le 30 novembre 2026. Chaque choix est noté avec l'alternative écartée.

**État** : le MCD (modèle conceptuel) est rédigé. Le MLD (tables) et le MPD (script SQL PostgreSQL) viendront ensuite sur cette page.

## Conventions de lecture

- **Entité** (rectangle) : un objet du métier, avec ses attributs. L'**identifiant** est souligné et cité en premier.
- **Association** (forme arrondie) : un lien entre entités. Quand elle porte un attribut, il figure sous son nom.
- **Cardinalités** (sur les traits) : `(min,max)` indique combien de fois une occurrence de l'entité participe à l'association. Par exemple, `Client (0,n) — possède — (1,1) Équipement` se lit « un client possède zéro, un ou plusieurs équipements ; un équipement appartient à un et un seul client ».
- **Traitement RGPD** des attributs, noté entre crochets :
    - `[pseudo]` : remplacé par un HMAC à clé, impossible à inverser sans la clé ;
    - `[chiffré]` : chiffrement réversible, lisible par les techniciens seulement ;
    - `[masqué]` : les noms, secrets et coordonnées sont remplacés par une balise (`[NAME]`, `[SECRET]`…) à l'import ;
    - sans mention : en clair, ce n'est pas une donnée personnelle (ou c'en est une, nécessaire et à accès restreint, voir l'entité Utilisateur).

Le MCD est découpé en cinq schémas pour rester lisible. Une entité déjà détaillée n'est rappelée que par son nom dans les schémas suivants. Chaque schéma est suivi de sa description en texte, et toutes les associations sont reprises dans le [tableau des associations](#tableau-des-associations).

## Schéma 1 : le cœur (clients, demandeurs, tickets)

```mermaid
flowchart LR
    accTitle: MCD, schéma 1, le cœur
    accDescr: Client, niveau de contrat, demandeur, identité, équipement, ticket et événement, reliés par les associations 1 à 10 et 24. Description complète dans le texte qui suit le schéma.

    CLIENT["<b>CLIENT</b><br/><u>id_client</u><br/>raison_sociale<br/>secteur<br/>date_souscription<br/>actif"]
    CONTRAT["<b>NIVEAU DE CONTRAT</b><br/><u>id_contrat</u><br/>libelle<br/>plage_couverture"]
    PRIORITE["<b>PRIORITÉ</b><br/>(voir schéma 3)"]
    DEMANDEUR["<b>DEMANDEUR</b><br/><u>id_demandeur</u><br/>pseudonyme [pseudo]<br/>actif"]
    IDENTITE["<b>IDENTITÉ</b><br/><u>id_demandeur</u> (identifiant relatif)<br/>nom [chiffré]<br/>prenom [chiffré]<br/>courriel [chiffré]<br/>telephone [chiffré]"]
    EQUIPEMENT["<b>ÉQUIPEMENT</b><br/><u>id_equipement</u><br/>nom_hote [pseudo]<br/>type<br/>criticite<br/>gere_par_msp<br/>date_mise_en_service"]
    TICKET["<b>TICKET</b><br/><u>id_ticket</u><br/>reference_origine<br/>nature<br/>canal<br/>objet [masqué]<br/>statut<br/>date_ouverture<br/>date_resolution<br/>date_cloture<br/>echeance"]
    EVENEMENT["<b>ÉVÉNEMENT</b><br/><u>id_evenement</u><br/>nature<br/>date<br/>contenu [masqué]<br/>contenu_original [chiffré]<br/>outil_supervision<br/>gravite_origine<br/>etat_alerte<br/>cle_correlation"]

    A1(["1. possède"])
    A2(["2. souscrit"])
    A3(["3. emploie"])
    A4(["4. est identifié par"])
    A5(["5. concerne"])
    A6(["6. ouvre"])
    A7(["7. contient"])
    A8(["8. émet"])
    A9(["9. signale"])
    A10(["10. porte sur"])
    A24(["24. garantit<br/>delai_resolution"])

    CLIENT ---|"0,n"| A1 ---|"1,1"| EQUIPEMENT
    CLIENT ---|"1,1"| A2 ---|"0,n"| CONTRAT
    CLIENT ---|"0,n"| A3 ---|"1,1"| DEMANDEUR
    DEMANDEUR ---|"0,1"| A4 ---|"(1,1)"| IDENTITE
    CLIENT ---|"0,n"| A5 ---|"1,1"| TICKET
    DEMANDEUR ---|"0,n"| A6 ---|"0,1"| TICKET
    TICKET ---|"1,n"| A7 ---|"1,1"| EVENEMENT
    DEMANDEUR ---|"0,n"| A8 ---|"0,1"| EVENEMENT
    EVENEMENT ---|"0,1"| A9 ---|"0,n"| EQUIPEMENT
    TICKET ---|"0,1"| A10 ---|"0,n"| EQUIPEMENT
    CONTRAT ---|"1,n"| A24 ---|"0,n"| PRIORITE
```

**Description du schéma 1.**

- Un **client** possède des équipements, souscrit un seul niveau de contrat et emploie des demandeurs. Chaque demandeur appartient à un seul client.
- Un **demandeur** est identifié par une **identité** (nom, prénom, courriel, téléphone, tous chiffrés). L'identité est une **entité faible** : elle reprend l'identifiant du demandeur et n'existe pas sans lui. La cardinalité `(1,1)` entre parenthèses note cette identification relative.
- Un **ticket** concerne un seul client. Il est ouvert par un demandeur, sauf une alerte de supervision, qui n'a pas de demandeur. Il contient au moins un **événement** : le premier message, puis les messages suivants, les notes et les alertes répétées.
- Un événement peut être émis par un demandeur et peut signaler un équipement. Un ticket porte au plus sur un équipement : l'équipement **en cause**. Les autres équipements touchés passent par les événements.
- Un niveau de contrat **garantit** un délai de résolution pour chaque priorité (le SLA).

## Schéma 2 : l'IA et l'humain

```mermaid
flowchart LR
    accTitle: MCD, schéma 2, l'IA et l'humain
    accDescr: Prédiction, version du modèle, proposition de priorité, décision, utilisateur et équipe, reliés par les associations 11, 12 et 15 à 19, avec une contrainte de partition entre 17 et 18. Description complète dans le texte qui suit le schéma.

    TICKET["<b>TICKET</b><br/>(voir schéma 1)"]
    EVENEMENT["<b>ÉVÉNEMENT</b><br/>(voir schéma 1)"]
    PREDICTION["<b>PRÉDICTION</b><br/><u>id_prediction</u><br/>date<br/>mode<br/>duree_inference_ms"]
    VERSION_MODELE["<b>VERSION DU MODÈLE</b><br/><u>id_version</u><br/>numero<br/>algorithme<br/>date_entrainement<br/>id_run_mlflow<br/>empreinte_donnees<br/>macro_f1_test<br/>seuil_confiance<br/>statut"]
    PROPOSITION["<b>PROPOSITION DE PRIORITÉ</b><br/><u>id_proposition</u><br/>date<br/>echeance_detectee<br/>justification<br/>fournisseur<br/>modele_llm<br/>jetons_entree<br/>jetons_sortie<br/>duree_ms"]
    DECISION["<b>DÉCISION</b><br/><u>id_decision</u><br/>date<br/>action<br/>commentaire [masqué]"]
    UTILISATEUR["<b>UTILISATEUR</b><br/><u>id_utilisateur</u><br/>courriel_pro<br/>nom_affiche<br/>mot_de_passe_hache<br/>role<br/>actif<br/>derniere_connexion"]
    EQUIPE["<b>ÉQUIPE</b><br/>(voir schéma 3)"]

    A11(["11. reçoit"])
    A12(["12. produit"])
    A15(["15. déclenche"])
    A16(["16. prend"])
    A17(["17. porte sur"])
    A18(["18. tranche"])
    A19(["19. est membre de"])
    XT(("XT"))

    TICKET ---|"0,n"| A11 ---|"1,1"| PREDICTION
    VERSION_MODELE ---|"0,n"| A12 ---|"1,1"| PREDICTION
    EVENEMENT ---|"0,1"| A15 ---|"1,1"| PROPOSITION
    UTILISATEUR ---|"0,n"| A16 ---|"1,1"| DECISION
    DECISION ---|"0,1"| A17 ---|"0,n"| PREDICTION
    DECISION ---|"0,1"| A18 ---|"0,n"| PROPOSITION
    UTILISATEUR ---|"0,1"| A19 ---|"0,n"| EQUIPE
    XT -.- A17
    XT -.- A18
```

**Description du schéma 2.**

- Un ticket reçoit zéro, une ou plusieurs **prédictions** : aucune pour une alerte classée par les règles, plusieurs s'il est reclassé par une nouvelle version du modèle. Chaque prédiction est produite par une **version du modèle** précise.
- Un événement (un message du client) peut déclencher une **proposition de priorité** du LLM.
- Un **utilisateur** prend des **décisions**. Une décision porte **soit** sur une prédiction (exception traitée ou correction), **soit** sur une proposition de priorité (hausse acceptée ou refusée), jamais sur les deux et jamais sur aucune. C'est une **contrainte de partition** (notée XT : exclusion et totalité) entre les associations 17 et 18.
- Un utilisateur est membre d'au plus une **équipe**. Un responsable peut n'appartenir à aucune.

## Schéma 3 : étiquettes du ticket et routage

```mermaid
flowchart LR
    accTitle: MCD, schéma 3, étiquettes du ticket et routage
    accDescr: Ticket, catégorie, type, priorité, équipe et règle de routage, reliés par les associations 14, 25 et 26. Description complète dans le texte qui suit le schéma.

    TICKET["<b>TICKET</b><br/>(voir schéma 1)"]
    CATEGORIE["<b>CATÉGORIE</b><br/><u>code</u><br/>libelle<br/>description"]
    TYPE["<b>TYPE</b><br/><u>code</u><br/>libelle"]
    PRIORITE["<b>PRIORITÉ</b><br/><u>code</u><br/>libelle<br/>rang"]
    EQUIPE["<b>ÉQUIPE</b><br/><u>code</u><br/>libelle"]
    REGLE["<b>RÈGLE DE ROUTAGE</b><br/><u>id_regle</u><br/>ordre<br/>active<br/>description"]

    A14C(["14. est classé en"])
    A14T(["14. est de type"])
    A14P(["14. a pour priorité"])
    A14E(["14. est affecté à"])
    A25(["25. affecte à"])
    A26C(["26. exige la catégorie"])
    A26T(["26. exige le type"])
    A26P(["26. exige la priorité"])

    TICKET ---|"0,1"| A14C ---|"0,n"| CATEGORIE
    TICKET ---|"0,1"| A14T ---|"0,n"| TYPE
    TICKET ---|"0,1"| A14P ---|"0,n"| PRIORITE
    TICKET ---|"0,1"| A14E ---|"0,n"| EQUIPE
    REGLE ---|"1,1"| A25 ---|"0,n"| EQUIPE
    REGLE ---|"0,n"| A26C ---|"0,n"| CATEGORIE
    REGLE ---|"0,n"| A26T ---|"0,n"| TYPE
    REGLE ---|"0,n"| A26P ---|"0,n"| PRIORITE
```

**Description du schéma 3.**

- Les **étiquettes actuelles** d'un ticket : une catégorie, un type, une priorité et une équipe au plus. La cardinalité minimale 0 vient du ticket pas encore classé.
- Une **règle de routage** affecte une équipe. Elle exige zéro, une ou plusieurs catégories, types et priorités : une condition absente veut dire « n'importe laquelle ». Les règles s'appliquent dans l'ordre (`ordre`, unique) et la première qui correspond l'emporte. La règle par défaut n'a aucune condition.

## Schéma 4 : étiquettes proposées et retenues

```mermaid
flowchart LR
    accTitle: MCD, schéma 4, étiquettes proposées et retenues
    accDescr: Prédiction, proposition de priorité et décision, reliées à la catégorie, au type et à la priorité par les associations 13, 27 et 28. Description complète dans le texte qui suit le schéma.

    PREDICTION["<b>PRÉDICTION</b><br/>(voir schéma 2)"]
    PROPOSITION["<b>PROPOSITION DE PRIORITÉ</b><br/>(voir schéma 2)"]
    DECISION["<b>DÉCISION</b><br/>(voir schéma 2)"]
    CATEGORIE["<b>CATÉGORIE</b><br/>(voir schéma 3)"]
    TYPE["<b>TYPE</b><br/>(voir schéma 3)"]
    PRIORITE["<b>PRIORITÉ</b><br/>(voir schéma 3)"]

    A13C(["13. propose la catégorie<br/>confiance"])
    A13T(["13. propose le type<br/>confiance"])
    A13P(["13. propose la priorité<br/>confiance"])
    A27(["27. propose"])
    A28C(["28. retient la catégorie"])
    A28T(["28. retient le type"])
    A28P(["28. retient la priorité"])

    PREDICTION ---|"1,1"| A13C ---|"0,n"| CATEGORIE
    PREDICTION ---|"1,1"| A13T ---|"0,n"| TYPE
    PREDICTION ---|"1,1"| A13P ---|"0,n"| PRIORITE
    PROPOSITION ---|"1,1"| A27 ---|"0,n"| PRIORITE
    DECISION ---|"0,1"| A28C ---|"0,n"| CATEGORIE
    DECISION ---|"0,1"| A28T ---|"0,n"| TYPE
    DECISION ---|"0,1"| A28P ---|"0,n"| PRIORITE
```

**Description du schéma 4.**

- Une prédiction propose une catégorie, un type et une priorité, chacun avec **sa propre confiance** : la confiance est un attribut de l'association, pas de la prédiction.
- Une proposition du LLM propose une priorité.
- Une décision **retient** les étiquettes choisies par le technicien. On garde ainsi l'historique de toutes les corrections successives, qui alimente le ré-entraînement.

## Schéma 5 : produits et référentiels de sécurité

```mermaid
flowchart LR
    accTitle: MCD, schéma 5, produits et référentiels de sécurité
    accDescr: Produit, version de produit, avis de sécurité, CVE et problème connu, reliés au ticket et à l'équipement par les associations 20 à 23, 29 et 30. Description complète dans le texte qui suit le schéma.

    TICKET["<b>TICKET</b><br/>(voir schéma 1)"]
    EQUIPEMENT["<b>ÉQUIPEMENT</b><br/>(voir schéma 1)"]
    PRODUIT["<b>PRODUIT</b><br/><u>code</u><br/>libelle<br/>famille"]
    VERSION_PRODUIT["<b>VERSION DE PRODUIT</b><br/><u>id_version_produit</u><br/>version<br/>libelle<br/>date_sortie<br/>fin_support_actif<br/>fin_support_securite<br/>lts"]
    AVIS["<b>AVIS DE SÉCURITÉ</b><br/><u>reference</u><br/>titre<br/>resume<br/>date_publication<br/>url"]
    CVE["<b>CVE</b><br/><u>identifiant</u><br/>url"]
    PROBLEME["<b>PROBLÈME CONNU</b><br/><u>id_probleme</u><br/>titre<br/>statut<br/>kb_origine<br/>kb_correctif<br/>date_publication<br/>url"]

    A20(["20. est une installation de"])
    A21(["21. concerne"])
    A22(["22. affecte"])
    A23(["23. cite<br/>version_citee"])
    A29(["29. cite"])
    A30(["30. appartient à"])

    EQUIPEMENT ---|"0,1"| A20 ---|"0,n"| VERSION_PRODUIT
    AVIS ---|"1,n"| A21 ---|"0,n"| VERSION_PRODUIT
    PROBLEME ---|"1,n"| A22 ---|"0,n"| VERSION_PRODUIT
    TICKET ---|"0,n"| A23 ---|"0,n"| PRODUIT
    AVIS ---|"1,n"| A29 ---|"0,n"| CVE
    VERSION_PRODUIT ---|"1,1"| A30 ---|"1,n"| PRODUIT
```

**Description du schéma 5.**

- Un **produit** (par exemple Windows Server) a une ou plusieurs **versions** (2019, 2022…), avec leurs dates de fin de support (source : endoflife.date).
- Un équipement est une installation d'au plus une version de produit.
- Un **avis de sécurité** du CERT-FR concerne une ou plusieurs versions et cite des **CVE**. Un même CVE peut figurer dans plusieurs avis.
- Un **problème connu** de Windows affecte une ou plusieurs versions.
- Un ticket cite des produits. L'attribut `version_citee` garde le texte cité (« 10 » pour « Windows 10 »), vide s'il n'y a pas de version. Le rattachement aux versions se calcule à la lecture, car un même texte peut correspondre à plusieurs versions (voir [l'agrégation](agregation.md#rattachement-des-produits)).

## Tableau des associations

| N° | Association | Cardinalités | Attribut porté |
|---|---|---|---|
| 1 | Client — possède — Équipement | (0,n) / (1,1) | |
| 2 | Client — souscrit — Niveau de contrat | (1,1) / (0,n) | |
| 3 | Client — emploie — Demandeur | (0,n) / (1,1) | |
| 4 | Demandeur — est identifié par — Identité | (0,1) / (1,1) relatif | |
| 5 | Client — concerne — Ticket | (0,n) / (1,1) | |
| 6 | Demandeur — ouvre — Ticket | (0,n) / (0,1) | |
| 7 | Ticket — contient — Événement | (1,n) / (1,1) | |
| 8 | Demandeur — émet — Événement | (0,n) / (0,1) | |
| 9 | Événement — signale — Équipement | (0,1) / (0,n) | |
| 10 | Ticket — porte sur — Équipement | (0,1) / (0,n) | |
| 11 | Ticket — reçoit — Prédiction | (0,n) / (1,1) | |
| 12 | Version du modèle — produit — Prédiction | (0,n) / (1,1) | |
| 13 | Prédiction — propose — Catégorie, Type, Priorité (trois associations) | (1,1) / (0,n) | confiance |
| 14 | Ticket — est classé en — Catégorie, Type, Priorité, Équipe (quatre associations) | (0,1) / (0,n) | |
| 15 | Événement — déclenche — Proposition de priorité | (0,1) / (1,1) | |
| 16 | Utilisateur — prend — Décision | (0,n) / (1,1) | |
| 17 | Décision — porte sur — Prédiction | (0,1) / (0,n) | |
| 18 | Décision — tranche — Proposition de priorité | (0,1) / (0,n) | |
| 19 | Utilisateur — est membre de — Équipe | (0,1) / (0,n) | |
| 20 | Équipement — est une installation de — Version de produit | (0,1) / (0,n) | |
| 21 | Avis de sécurité — concerne — Version de produit | (1,n) / (0,n) | |
| 22 | Problème connu — affecte — Version de produit | (1,n) / (0,n) | |
| 23 | Ticket — cite — Produit | (0,n) / (0,n) | version_citee |
| 24 | Niveau de contrat — garantit — Priorité | (1,n) / (0,n) | delai_resolution |
| 25 | Règle de routage — affecte à — Équipe | (1,1) / (0,n) | |
| 26 | Règle de routage — exige — Catégorie, Type, Priorité (trois associations) | (0,n) / (0,n) | |
| 27 | Proposition de priorité — propose — Priorité | (1,1) / (0,n) | |
| 28 | Décision — retient — Catégorie, Type, Priorité (trois associations) | (0,1) / (0,n) | |
| 29 | Avis de sécurité — cite — CVE | (1,n) / (0,n) | |
| 30 | Version de produit — appartient à — Produit | (1,1) / (1,n) | |

## Règles de gestion

Ces règles ne se lisent pas toutes sur les schémas. Elles seront appliquées par des contraintes SQL ou par des scripts.

| Règle | Mise en œuvre prévue |
|---|---|
| Une décision porte sur une prédiction **ou** sur une proposition, exactement une des deux (partition XT) | Contrainte `CHECK` en SQL |
| Une alerte qui revient avec la même clé de corrélation, sur un ticket encore ouvert, ajoute un événement au lieu de créer un ticket | Traitement d'import |
| L'identité d'un demandeur est supprimée **3 ans après son dernier ticket**. Le demandeur, son pseudonyme et ses tickets restent | Script de purge mensuel |
| Le contenu original chiffré des messages est supprimé avec la même règle de 3 ans | Script de purge mensuel |
| Le compte d'un utilisateur qui part est **désactivé** le jour du départ, puis **anonymisé un an après** (« Utilisateur supprimé n° X »). Ses décisions restent rattachées au compte anonyme | Procédure de départ et script de purge |
| Les secrets collés dans un ticket ne sont **jamais stockés**, même chiffrés | Masquage à l'import |
| L'échéance d'un ticket est calculée à l'ouverture (date + délai du SLA) puis **figée** : un changement de contrat ne modifie pas ce qui a été promis | Traitement d'import |
| Les règles de routage ont un ordre unique | Contrainte `UNIQUE` |
| Les tables de taxonomie et de routage sont remplies depuis `config/taxonomy.yaml`, dans un seul sens. On ne les modifie jamais à la main | Script de chargement |

## Choix de modélisation et alternatives écartées

| Choix | Raison | Alternative écartée |
|---|---|---|
| Une alerte est un ticket de nature « alerte » ; ses répétitions, les messages et les notes sont des événements | Un seul fil par incident, même quand une alerte bascule entre problème et résolu | Une entité Alerte séparée : deux modèles pour la même file |
| Identité séparée du demandeur, chiffrée | La purge supprime l'identité sans toucher aux statistiques | Nom en clair dans le demandeur : impossible à purger proprement |
| Pseudonyme = HMAC du courriel en minuscules (**index aveugle**) | Retrouver l'expéditeur d'un mail sans déchiffrer la table Identité | Numéro aléatoire : il faudrait déchiffrer tous les courriels pour chaque mail reçu |
| Contenu original chiffré, en plus du contenu masqué | Le technicien lit le vrai message, le modèle et le LLM ne voient que le texte masqué | Texte masqué seul : outil moins utile au quotidien |
| Un ticket porte sur l'équipement en cause seulement | Reste simple ; les autres équipements touchés passent par les événements | Association plusieurs à plusieurs entre ticket et équipement |
| Un demandeur appartient à un seul client | Cas réel le plus courant, modèle plus simple | Demandeur partagé entre clients |
| Une seule entité Décision, avec contrainte de partition | Attributs communs écrits une fois | Deux entités (décision d'exception et de priorité) : attributs en double |
| La décision retient les étiquettes choisies | Historique complet des corrections pour le ré-entraînement | Seulement les étiquettes actuelles du ticket : corrections successives perdues |
| Rôle de l'utilisateur en attribut | Trois rôles fixes, pas de droits fins | Entité Rôle : inutile tant qu'il n'y a pas de droits par rôle |
| Compte désactivé puis anonymisé | Garde l'auteur de chaque décision | Suppression du compte : casse la traçabilité |
| Version de produit en entité | Croiser les équipements avec les dates de fin de support | Version en texte libre : comparaison fragile |
| Règles de routage en base, chargées depuis le YAML | Réaliste (GLPI les range dans `glpi_rules`, `glpi_rulecriterias`, `glpi_ruleactions`) sans deux sources de vérité | YAML seul : moins réaliste ; base seule : il faudrait un écran d'administration |
| Entité CVE | Première forme normale : une valeur par attribut ; retrouver l'avis à partir d'un CVE cité | Liste de CVE dans un attribut : non normalisé |
| Codes lisibles comme identifiants des référentiels (`network`, `P1`, `windows-server`) | Stables, déjà utilisés partout (YAML, corpus, Parquet), lisibles sans jointure | Numéro automatique : une jointure pour comprendre chaque ligne |
| Ni date du dernier ticket, ni « fin de vie atteinte » stockées | Calculées à la demande, elles ne deviennent jamais fausses | Valeurs stockées : à tenir à jour, sinon incohérentes |
| Échéance stockée | Fige la promesse faite au client à l'ouverture | Échéance calculée : changerait avec le contrat |

**Écartés du périmètre** : l'historique des contrats d'un client et les liens entre équipements. Toutes les données de la base sont fictives (générateur de tickets).
