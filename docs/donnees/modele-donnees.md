# Modèle de données (Merise)

Cette page décrit la base de données de l'application : les tickets, leurs messages, les prédictions du modèle, les décisions des techniciens et les référentiels. Le modèle a été construit en séance, étape par étape, le 30 novembre 2026. Chaque choix est noté avec l'alternative écartée.

La page suit les trois niveaux de Merise :

1. le **MCD** (modèle conceptuel) décrit le métier, sans technique ;
2. le **MLD** (modèle logique) le traduit en tables, clés primaires et clés étrangères ;
3. le **MPD** (modèle physique) l'adapte à PostgreSQL : types, contraintes, index et droits.

**État** : MCD, MLD et choix du MPD rédigés le 1ᵉʳ décembre 2026. Script SQL, rôles, chargement de la taxonomie et purge réalisés le 1ᵉʳ décembre 2026 (Issue #76) : voir la section [Installation et exploitation](#installation-et-exploitation). Comptes client, sessions et journal des accès aux identités ajoutés le 1ᵉʳ décembre 2026 par les migrations 003 et 004 (Issues #84 et #86, voir [Migrations](#migrations)). L'import des données agrégées est décrit dans [IMPORT.md](https://github.com/timdazayous/Projet_Simplon_FIN_ETUDES/blob/main/IMPORT.md), à la racine du dépôt (Issue #82).

Le [registre des traitements et les procédures de tri RGPD](../rgpd/registre-traitements.md) s'appuient sur les traitements notés ici.

## Conventions de lecture

- **Entité** (rectangle) : un objet du métier, avec ses attributs. L'**identifiant** est souligné et cité en premier.
- **Association** (forme arrondie) : un lien entre entités. Quand elle porte un attribut, il figure sous son nom.
- **Cardinalités** (sur les traits) : `(min,max)` indique combien de fois une occurrence de l'entité participe à l'association. Par exemple, `Client (0,n) — possède — (1,1) Équipement` se lit « un client possède zéro, un ou plusieurs équipements ; un équipement appartient à un et un seul client ».
- **Traitement RGPD** des attributs, noté entre crochets :
    - `[pseudo]` : remplacé par un HMAC à clé, impossible à inverser sans la clé ;
    - `[chiffré]` : chiffrement réversible, lisible par les techniciens seulement ;
    - `[masqué]` : les noms, secrets et coordonnées sont remplacés par une balise (`[NAME]`, `[SECRET]`…) à l'import ;
    - sans mention : en clair, ce n'est pas une donnée personnelle (ou c'en est une, nécessaire et à accès restreint, voir l'entité Utilisateur).

Le MCD est découpé en six schémas pour rester lisible. Une entité déjà détaillée n'est rappelée que par son nom dans les schémas suivants. Chaque schéma est suivi de sa description en texte, et toutes les associations sont reprises dans le [tableau des associations](#tableau-des-associations).

## Schéma 1 : le cœur (clients, demandeurs, tickets)

```mermaid
flowchart LR
    accTitle: MCD, schéma 1, le cœur
    accDescr: Client, niveau de contrat, demandeur, identité, équipement, ticket et événement, reliés par les associations 1 à 10 et 24. Description complète dans le texte qui suit le schéma.

    CLIENT["<b>CLIENT</b><br/><u>id_client</u><br/>raison_sociale<br/>secteur<br/>date_souscription<br/>actif"]
    CONTRAT["<b>NIVEAU DE CONTRAT</b><br/><u>code</u><br/>libelle<br/>plage_couverture"]
    PRIORITE["<b>PRIORITÉ</b><br/>(voir schéma 3)"]
    DEMANDEUR["<b>DEMANDEUR</b><br/><u>id_demandeur</u><br/>pseudonyme [pseudo]<br/>actif<br/>date_creation"]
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

- Un **client** possède des équipements, souscrit un seul niveau de contrat et emploie des demandeurs. Chaque demandeur appartient à un seul client et porte sa **date de création** : c'est la date de référence de la purge d'un demandeur qui n'a jamais eu de ticket.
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
    UTILISATEUR["<b>UTILISATEUR</b><br/><u>id_utilisateur</u><br/>courriel_pro<br/>nom_affiche<br/>mot_de_passe_hache<br/>role<br/>actif<br/>date_desactivation<br/>derniere_connexion"]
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

## Schéma 6 : comptes, sessions et accès aux identités

Ce schéma ajoute les comptes **client** (comme le profil Self-Service de GLPI), les sessions de l'API et la traçabilité des lectures d'identités (Issue #86).

```mermaid
flowchart LR
    accTitle: MCD, schéma 6, comptes, sessions et accès aux identités
    accDescr: Client, utilisateur, demandeur, jeton de rafraîchissement, accès à une identité et action d'administration, reliés par les associations 31 à 36. Description complète dans le texte qui suit le schéma.

    CLIENT["<b>CLIENT</b><br/>(voir schéma 1)"]
    DEMANDEUR["<b>DEMANDEUR</b><br/>(voir schéma 1)"]
    UTILISATEUR["<b>UTILISATEUR</b><br/>(voir schéma 2)<br/>role : client, technicien,<br/>responsable, administrateur<br/>doit_changer_mot_de_passe"]
    JETON["<b>JETON DE RAFRAÎCHISSEMENT</b><br/><u>id_jeton</u><br/>jti_hache<br/>id_famille<br/>date_emission<br/>date_expiration<br/>date_utilisation<br/>date_revocation"]
    ACCES["<b>ACCÈS À UNE IDENTITÉ</b><br/><u>id_acces</u><br/>date"]

    ACTION["<b>ACTION D'ADMINISTRATION</b><br/><u>id_action</u><br/>date<br/>action<br/>champs"]

    A31(["31. est le compte de"])
    A32(["32. ouvre"])
    A33(["33. effectue"])
    A34(["34. porte sur"])
    A35(["35. fait"])
    A36(["36. concerne"])

    CLIENT ---|"0,n"| A31 ---|"0,1"| UTILISATEUR
    UTILISATEUR ---|"0,n"| A32 ---|"1,1"| JETON
    UTILISATEUR ---|"0,n"| A33 ---|"1,1"| ACCES
    DEMANDEUR ---|"0,n"| A34 ---|"1,1"| ACCES
    UTILISATEUR ---|"0,n"| A35 ---|"1,1"| ACTION
    UTILISATEUR ---|"0,n"| A36 ---|"1,1"| ACTION
```

**Description du schéma 6.**

- Un client (une entreprise) peut avoir zéro, un ou plusieurs **comptes** d'utilisateurs de rôle « client » ; un compte « client » appartient à une seule entreprise et ne voit que ses tickets. Les comptes du MSP (technicien, responsable, administrateur) n'ont **pas** d'entreprise : c'est une règle de gestion, appliquée par une contrainte.
- Un utilisateur ouvre des **jetons de rafraîchissement**, un par rafraîchissement. Les jetons d'une même session forment une **famille** (`id_famille`). Seule l'empreinte de l'identifiant du jeton est gardée, jamais le jeton.
- Chaque lecture d'une identité déchiffrée est un **accès** : qui (association 33), quelle identité (association 34), quand. La valeur lue n'est jamais enregistrée.
- Chaque création, modification ou désactivation d'un compte par l'API, et chaque changement de mot de passe, est une **action d'administration** : qui l'a faite (association 35), sur quel compte (association 36), quand, et les noms des champs touchés, jamais leurs valeurs.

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
| 31 | Client — est le compte de — Utilisateur | (0,n) / (0,1) | |
| 32 | Utilisateur — ouvre — Jeton de rafraîchissement | (0,n) / (1,1) | |
| 33 | Utilisateur — effectue — Accès à une identité | (0,n) / (1,1) | |
| 34 | Demandeur — fait l'objet de — Accès à une identité | (0,n) / (1,1) | |
| 35 | Utilisateur — fait — Action d'administration | (0,n) / (1,1) | |
| 36 | Utilisateur — est concerné par — Action d'administration | (0,n) / (1,1) | |

## Règles de gestion

Ces règles ne se lisent pas toutes sur les schémas. Elles seront appliquées par des contraintes SQL ou par des scripts.

| Règle | Mise en œuvre prévue |
|---|---|
| Une décision porte sur une prédiction **ou** sur une proposition, exactement une des deux (partition XT) | Contrainte `CHECK` en SQL |
| Une alerte qui revient avec la même clé de corrélation, sur un ticket encore ouvert, ajoute un événement au lieu de créer un ticket | Traitement d'import |
| L'identité d'un demandeur est supprimée **3 ans après son dernier ticket**. Le demandeur, son pseudonyme et ses tickets restent | Script de purge mensuel |
| L'identité d'un demandeur qui n'a **aucun ticket** est supprimée **3 ans après la création du demandeur** (`demandeur.date_creation`) | Script de purge mensuel (Issue #80, migration 006) |
| Un ticket **résolu mais jamais clos** est considéré comme clos pour la purge **30 jours après sa résolution** : les 3 ans courent alors à partir de ce jour-là. Le ticket n'est pas modifié (durée validée le 2 décembre 2026) | Script de purge mensuel (Issue #80) |
| Le contenu original chiffré d'un message est supprimé **3 ans après la clôture de son ticket** | Script de purge mensuel |
| Le compte d'un utilisateur qui part est **désactivé** le jour du départ, puis **anonymisé un an après** (« Utilisateur supprimé n° X »), d'après sa `date_desactivation`. Ses décisions restent rattachées au compte anonyme | Procédure de départ et script de purge |
| Les secrets collés dans un ticket ne sont **jamais stockés**, même chiffrés | Masquage à l'import |
| L'échéance d'un ticket est calculée à l'ouverture (date + délai du SLA) puis **figée** : un changement de contrat ne modifie pas ce qui a été promis | Traitement d'import |
| Les règles de routage ont un ordre unique | Contrainte `UNIQUE` |
| Les tables de taxonomie et de routage sont remplies depuis `config/taxonomy.yaml`, dans un seul sens. On ne les modifie jamais à la main | Script de chargement |
| Un ticket importé n'existe qu'une fois : la référence d'origine est unique. Plusieurs tickets sans référence (saisis dans l'application) restent permis | Contrainte `UNIQUE` (migration 003, Issue #84) |
| Un compte « client » a une entreprise ; les autres rôles n'en ont pas. Une équipe n'est permise qu'à un technicien | Deux contraintes `CHECK` (migration 004) |
| Un jeton de rafraîchissement ne sert qu'une fois. Un jeton déjà utilisé qui revient prouve une fuite : toute la session est révoquée | API, `src/api/sessions.py` |
| Un jeton de rafraîchissement est supprimé **30 jours après son expiration** | Script de purge mensuel |
| Chaque lecture d'une identité déchiffrée est journalisée (qui, quel demandeur, quand), jamais la valeur lue. Une ligne du journal est supprimée **1 an** après sa date | API (Issue #87) et script de purge mensuel |
| Il reste toujours au moins un administrateur actif | API, avec verrouillage des lignes (`src/api/accounts.py`, Issue #114) |
| Un mot de passe provisoire n'ouvre que son changement | API (`src/api/deps.py`), colonne `utilisateur.doit_changer_mot_de_passe` (migration 007) |
| Chaque action d'administration sur un compte est journalisée (qui, quand, quel compte, noms des champs). Une ligne est supprimée **1 an** après sa date | API, contrainte `CHECK` sur les noms de champs (migration 007) et script de purge mensuel |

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
| Rôle de l'utilisateur en attribut | Quatre rôles fixes (client, technicien, responsable, administrateur), pas de droits fins | Entité Rôle : inutile tant qu'il n'y a pas de droits par rôle |
| Comptes client dans la table `utilisateur`, avec une entreprise obligatoire pour ce rôle | Une seule table de comptes, une seule authentification ; la contrainte `CHECK` garantit l'entreprise | Table séparée pour les clients : deux mécanismes de connexion à maintenir |
| Jetons de rafraîchissement en base, par famille | Survivent à un redémarrage, partagés entre plusieurs processus ; détection de réutilisation (atelier 4 du TP) | État en mémoire de l'API : perdu à chaque redémarrage ; Redis : un service de plus pour un usage minime |
| Seule l'empreinte SHA-256 du jeton est stockée | Une fuite de la base ne donne aucun jeton utilisable | Jeton en clair : toute lecture de la table permettrait de se connecter |
| Journal des accès aux identités dans une table à part | Distinct des journaux techniques, lisible et purgeable sans toucher au reste | Journal de fichiers : difficile à interroger et à purger |
| Compte désactivé puis anonymisé | Garde l'auteur de chaque décision | Suppression du compte : casse la traçabilité |
| `demandeur.date_creation` ajoutée (migration 006) | Un demandeur sans ticket n'a pas de « dernier ticket » : il faut une date pour compter les 3 ans | Utiliser la date du premier événement ou de l'import : absente quand le demandeur n'a rien fait, et propre à l'outil d'import |
| Ticket « résolu » jamais clos : lu comme clos par la purge après 30 jours | Les techniciens oublient de clore ; le ticket resterait protégé pour toujours. Aucune donnée métier modifiée | Clôture automatique des tickets résolus : plus proche du terrain, mais modifie l'historique, les statistiques de délai et les dates de clôture, et demande une décision métier |
| Version de produit en entité | Croiser les équipements avec les dates de fin de support | Version en texte libre : comparaison fragile |
| Règles de routage en base, chargées depuis le YAML | Réaliste (GLPI les range dans `glpi_rules`, `glpi_rulecriterias`, `glpi_ruleactions`) sans deux sources de vérité | YAML seul : moins réaliste ; base seule : il faudrait un écran d'administration |
| Entité CVE | Première forme normale : une valeur par attribut ; retrouver l'avis à partir d'un CVE cité | Liste de CVE dans un attribut : non normalisé |
| Codes lisibles comme identifiants des référentiels (`network`, `P1`, `windows-server`) | Stables, déjà utilisés partout (YAML, corpus, Parquet), lisibles sans jointure | Numéro automatique : une jointure pour comprendre chaque ligne |
| Ni date du dernier ticket, ni « fin de vie atteinte » stockées | Calculées à la demande, elles ne deviennent jamais fausses | Valeurs stockées : à tenir à jour, sinon incohérentes |
| Échéance stockée | Fige la promesse faite au client à l'ouverture | Échéance calculée : changerait avec le contrat |

**Écartés du périmètre** : l'historique des contrats d'un client et les liens entre équipements. Toutes les données de la base sont fictives (générateur de tickets).

## MLD : les tables

### Règles de passage du MCD au MLD

1. **Chaque entité devient une table.** Son identifiant devient la **clé primaire**.
2. **Association avec un côté (0,1) ou (1,1)** : la table de ce côté reçoit une **clé étrangère** vers l'autre table. Elle est obligatoire (`NOT NULL`) pour (1,1) et facultative pour (0,1). Les attributs portés par l'association suivent la clé étrangère : la confiance de l'association 13 devient `prediction.confiance_categorie`.
3. **Association (n,n)** : elle devient une **table de liaison**. Sa clé primaire réunit les deux clés étrangères, et elle reçoit les attributs portés. Exemple : l'association 24 devient `sla(code_contrat, code_priorite, delai_resolution_h)`.

### Cas particuliers

| Cas | Traduction | Pourquoi |
|---|---|---|
| Identité, entité faible (association 4) | `identite_demandeur` : la clé primaire est **aussi** la clé étrangère vers `demandeur` | Une identité n'existe que pour un demandeur |
| Au plus une proposition par message (association 15, côté (0,1)) | `proposition_priorite.id_evenement` est `UNIQUE` | Une clé étrangère seule n'empêcherait pas deux propositions pour un même message |
| Partition XT (associations 17 et 18) | `CHECK ((id_prediction IS NULL) <> (id_proposition IS NULL))` sur `decision` | Exactement une des deux colonnes est remplie |
| Un ticket qui cite deux versions d'un même produit (association 23) | `ticket_produit` a un numéro technique et une contrainte `UNIQUE NULLS NOT DISTINCT (id_ticket, code_produit, version_citee)` | Deux citations sans version sont des doublons ; la syntaxe existe depuis PostgreSQL 15 |
| Contenu original des messages (attribut de l'événement) | Table à part `evenement_original`, clé primaire = clé étrangère vers `evenement` | Droits PostgreSQL donnés par table, purge par simple `DELETE`, données personnelles séparées. Choix d'implémentation : le MCD ne change pas |

Le MLD compte **34 tables** : 25 entités (dont l'identité), la table `evenement_original` et 8 tables de liaison (`sla`, `regle_categorie`, `regle_type`, `regle_priorite`, `avis_version`, `avis_cve`, `probleme_version`, `ticket_produit`). La base en contient une de plus, `migration_jouee`, **purement technique** (liste des migrations déjà jouées, voir [Migrations](#migrations)) : elle n'appartient pas au modèle métier. Total en base : **35 tables**.

Les schémas suivants utilisent la notation « pattes de corbeau » : `||` = exactement un, `|o` = zéro ou un, `|{` = un ou plusieurs, `o{` = zéro ou plusieurs. `PK` = clé primaire, `FK` = clé étrangère, `UK` = valeur unique. Une table déjà détaillée n'est rappelée que par son nom.

### MLD, partie 1 : le cœur

```mermaid
erDiagram
    accTitle: MLD, partie 1, le cœur
    accDescr: Tables niveau_contrat, sla, client, demandeur, identite_demandeur, equipement, ticket, evenement et evenement_original, avec leurs clés. Description dans le texte qui suit.

    niveau_contrat {
        TEXT code PK
        TEXT libelle
        TEXT plage_couverture
    }
    sla {
        TEXT code_contrat PK, FK
        TEXT code_priorite PK, FK
        INT delai_resolution_h
    }
    client {
        BIGINT id_client PK
        TEXT raison_sociale
        TEXT secteur
        DATE date_souscription
        BOOLEAN actif
        TEXT code_contrat FK
    }
    demandeur {
        BIGINT id_demandeur PK
        TEXT pseudonyme UK "HMAC du courriel"
        BOOLEAN actif
        BIGINT id_client FK
        TIMESTAMPTZ date_creation "défaut now()"
    }
    identite_demandeur {
        BIGINT id_demandeur PK, FK
        BYTEA nom "chiffré"
        BYTEA prenom "chiffré"
        BYTEA courriel "chiffré"
        BYTEA telephone "chiffré"
    }
    equipement {
        BIGINT id_equipement PK
        TEXT nom_hote "HMAC"
        TEXT type
        TEXT criticite
        BOOLEAN gere_par_msp
        DATE date_mise_en_service
        BIGINT id_client FK
        BIGINT id_version_produit FK "facultatif"
    }
    ticket {
        BIGINT id_ticket PK
        TEXT reference_origine
        TEXT nature
        TEXT canal
        TEXT objet "masqué"
        TEXT statut
        TIMESTAMPTZ date_ouverture
        TIMESTAMPTZ date_resolution
        TIMESTAMPTZ date_cloture
        TIMESTAMPTZ echeance
        BIGINT id_client FK
        BIGINT id_demandeur FK "facultatif"
        BIGINT id_equipement FK "facultatif"
        TEXT code_categorie FK "facultatif"
        TEXT code_type FK "facultatif"
        TEXT code_priorite FK "facultatif"
        TEXT code_equipe FK "facultatif"
    }
    evenement {
        BIGINT id_evenement PK
        TEXT nature
        TIMESTAMPTZ date
        TEXT contenu "masqué"
        TEXT outil_supervision
        TEXT gravite_origine
        TEXT etat_alerte
        TEXT cle_correlation
        BIGINT id_ticket FK
        BIGINT id_demandeur FK "facultatif"
        BIGINT id_equipement FK "facultatif"
    }
    evenement_original {
        BIGINT id_evenement PK, FK
        BYTEA contenu "chiffré"
    }

    niveau_contrat ||--o{ client : souscrit
    niveau_contrat ||--|{ sla : garantit
    priorite ||--o{ sla : "délai pour"
    client ||--o{ equipement : possede
    client ||--o{ demandeur : emploie
    demandeur ||--o| identite_demandeur : "identifié par"
    client ||--o{ ticket : concerne
    demandeur |o--o{ ticket : ouvre
    equipement |o--o{ ticket : "porte sur"
    ticket ||--|{ evenement : contient
    evenement ||--o| evenement_original : "texte original"
    demandeur |o--o{ evenement : emet
    equipement |o--o{ evenement : signale
    version_produit |o--o{ equipement : "installation de"
```

**Description.** `client` pointe vers son niveau de contrat ; `sla` relie chaque niveau de contrat à chaque priorité avec un délai. `equipement`, `demandeur` et `ticket` pointent vers leur client. `identite_demandeur` et `evenement_original` partagent la clé de la table dont elles dépendent. `ticket` pointe facultativement vers un demandeur, un équipement et ses étiquettes actuelles. `evenement` pointe vers son ticket, et facultativement vers un demandeur et un équipement.

### MLD, partie 2 : l'IA et l'humain

```mermaid
erDiagram
    accTitle: MLD, partie 2, l'IA et l'humain
    accDescr: Tables version_modele, prediction, proposition_priorite, utilisateur et decision, avec leurs clés. Description dans le texte qui suit.

    version_modele {
        BIGINT id_version PK
        TEXT numero UK
        TEXT algorithme
        TIMESTAMPTZ date_entrainement
        TEXT id_run_mlflow
        TEXT empreinte_donnees
        NUMERIC macro_f1_test
        NUMERIC seuil_confiance
        TEXT statut
    }
    prediction {
        BIGINT id_prediction PK
        TIMESTAMPTZ date
        TEXT mode
        INT duree_inference_ms
        BIGINT id_ticket FK
        BIGINT id_version FK
        TEXT code_categorie FK
        NUMERIC confiance_categorie
        TEXT code_type FK
        NUMERIC confiance_type
        TEXT code_priorite FK
        NUMERIC confiance_priorite
    }
    proposition_priorite {
        BIGINT id_proposition PK
        TIMESTAMPTZ date
        TIMESTAMPTZ echeance_detectee
        TEXT justification
        TEXT fournisseur
        TEXT modele_llm
        INT jetons_entree
        INT jetons_sortie
        INT duree_ms
        BIGINT id_evenement FK, UK
        TEXT code_priorite FK
    }
    utilisateur {
        BIGINT id_utilisateur PK
        TEXT courriel_pro UK
        TEXT nom_affiche
        TEXT mot_de_passe_hache "Argon2id"
        TEXT role
        BOOLEAN actif
        TIMESTAMPTZ date_desactivation "facultatif"
        TIMESTAMPTZ derniere_connexion
        TEXT code_equipe FK "facultatif"
    }
    decision {
        BIGINT id_decision PK
        TIMESTAMPTZ date
        TEXT action
        TEXT commentaire "masqué"
        BIGINT id_utilisateur FK
        BIGINT id_prediction FK "XT"
        BIGINT id_proposition FK "XT"
        TEXT code_categorie FK "retenue, facultatif"
        TEXT code_type FK "retenu, facultatif"
        TEXT code_priorite FK "retenue, facultatif"
    }

    ticket ||--o{ prediction : recoit
    version_modele ||--o{ prediction : produit
    evenement ||--o| proposition_priorite : declenche
    utilisateur ||--o{ decision : prend
    prediction |o--o{ decision : "porte sur"
    proposition_priorite |o--o{ decision : tranche
    equipe |o--o{ utilisateur : "membre de"
```

**Description.** `prediction` pointe vers son ticket, sa version du modèle et les trois étiquettes proposées, chacune avec sa confiance. `proposition_priorite` pointe vers le message qui l'a déclenchée (unique) et la priorité proposée. `decision` pointe vers son auteur, vers une prédiction **ou** une proposition (contrainte `CHECK`), et vers les étiquettes retenues. `utilisateur` pointe facultativement vers son équipe.

### MLD, partie 3 : taxonomie et routage

```mermaid
erDiagram
    accTitle: MLD, partie 3, taxonomie et routage
    accDescr: Tables categorie, type_ticket, priorite, equipe, regle_routage et les trois tables de liaison des conditions. Description dans le texte qui suit.

    categorie {
        TEXT code PK
        TEXT libelle
        TEXT description
    }
    type_ticket {
        TEXT code PK
        TEXT libelle
    }
    priorite {
        TEXT code PK
        TEXT libelle
        INT rang UK
    }
    equipe {
        TEXT code PK
        TEXT libelle
    }
    regle_routage {
        BIGINT id_regle PK
        INT ordre UK
        BOOLEAN active
        TEXT description
        TEXT code_equipe FK
    }
    regle_categorie {
        BIGINT id_regle PK, FK
        TEXT code_categorie PK, FK
    }
    regle_type {
        BIGINT id_regle PK, FK
        TEXT code_type PK, FK
    }
    regle_priorite {
        BIGINT id_regle PK, FK
        TEXT code_priorite PK, FK
    }

    equipe ||--o{ regle_routage : "affectée par"
    regle_routage ||--o{ regle_categorie : exige
    categorie ||--o{ regle_categorie : "exigée par"
    regle_routage ||--o{ regle_type : exige
    type_ticket ||--o{ regle_type : "exigé par"
    regle_routage ||--o{ regle_priorite : exige
    priorite ||--o{ regle_priorite : "exigée par"
    categorie |o--o{ ticket : classe
    type_ticket |o--o{ ticket : type
    priorite |o--o{ ticket : priorite
    equipe |o--o{ ticket : affecte
```

**Description.** Les quatre tables de taxonomie ont un code lisible comme clé. `regle_routage` pointe vers l'équipe affectée. Les trois tables de liaison listent les conditions de chaque règle : une règle sans ligne dans `regle_categorie` accepte toutes les catégories. Les références depuis `prediction`, `proposition_priorite` et `decision` sont décrites dans la partie 2.

### MLD, partie 4 : produits et sécurité

```mermaid
erDiagram
    accTitle: MLD, partie 4, produits et sécurité
    accDescr: Tables produit, version_produit, avis_securite, cve, probleme_connu et leurs tables de liaison, plus ticket_produit. Description dans le texte qui suit.

    produit {
        TEXT code PK
        TEXT libelle
        TEXT famille
    }
    version_produit {
        BIGINT id_version_produit PK
        TEXT version
        TEXT libelle
        DATE date_sortie
        DATE fin_support_actif
        DATE fin_support_securite
        BOOLEAN lts
        TEXT code_produit FK
    }
    avis_securite {
        TEXT reference PK
        TEXT titre
        TEXT resume
        DATE date_publication
        TEXT url
    }
    cve {
        TEXT identifiant PK
        TEXT url
    }
    probleme_connu {
        TEXT id_probleme PK
        TEXT titre
        TEXT statut
        TEXT kb_origine
        TEXT kb_correctif
        DATE date_publication
        TEXT url
    }
    avis_version {
        TEXT reference PK, FK
        BIGINT id_version_produit PK, FK
    }
    avis_cve {
        TEXT reference PK, FK
        TEXT identifiant PK, FK
    }
    probleme_version {
        TEXT id_probleme PK, FK
        BIGINT id_version_produit PK, FK
    }
    ticket_produit {
        BIGINT id PK
        BIGINT id_ticket FK
        TEXT code_produit FK
        TEXT version_citee "facultatif"
    }

    produit ||--|{ version_produit : "a pour versions"
    avis_securite ||--|{ avis_version : concerne
    version_produit ||--o{ avis_version : "visée par"
    avis_securite ||--|{ avis_cve : cite
    cve ||--o{ avis_cve : "citée par"
    probleme_connu ||--|{ probleme_version : affecte
    version_produit ||--o{ probleme_version : "touchée par"
    ticket ||--o{ ticket_produit : cite
    produit ||--o{ ticket_produit : "cité par"
```

**Description.** `version_produit` pointe vers son produit (unique par couple produit et version). Les avis, les CVE et les problèmes connus sont reliés aux versions par des tables de liaison. `ticket_produit` garde les produits cités par chaque ticket, avec le texte de la version citée.

### MLD, partie 5 : comptes, sessions et accès aux identités

```mermaid
erDiagram
    accTitle: MLD, partie 5, comptes, sessions et accès aux identités
    accDescr: Tables utilisateur (complétée), jeton_rafraichissement, journal_acces_identite et journal_administration, avec leurs clés. Description dans le texte qui suit.

    utilisateur {
        BIGINT id_utilisateur PK
        TEXT role "client, technicien, responsable, administrateur"
        BIGINT id_client FK "obligatoire pour client, interdit sinon"
        TEXT code_equipe FK "technicien seulement"
        BOOLEAN doit_changer_mot_de_passe "mot de passe provisoire"
    }
    jeton_rafraichissement {
        BIGINT id_jeton PK
        TEXT jti_hache UK "SHA-256 de l'identifiant du jeton"
        UUID id_famille "une famille par session"
        TIMESTAMPTZ date_emission
        TIMESTAMPTZ date_expiration
        TIMESTAMPTZ date_utilisation "facultatif"
        TIMESTAMPTZ date_revocation "facultatif"
        BIGINT id_utilisateur FK
    }
    journal_acces_identite {
        BIGINT id_acces PK
        TIMESTAMPTZ date
        BIGINT id_utilisateur FK
        BIGINT id_demandeur FK
    }
    journal_administration {
        BIGINT id_action PK
        TIMESTAMPTZ date
        TEXT action
        TEXT_ARRAY champs "noms des champs, jamais de valeur"
        BIGINT id_auteur FK
        BIGINT id_compte FK
    }

    client |o--o{ utilisateur : "est le compte de"
    utilisateur ||--o{ jeton_rafraichissement : ouvre
    utilisateur ||--o{ journal_acces_identite : effectue
    demandeur ||--o{ journal_acces_identite : "fait l'objet de"
    utilisateur ||--o{ journal_administration : "fait"
    utilisateur ||--o{ journal_administration : "est concerné par"
```

**Description.** `utilisateur` reçoit une clé étrangère facultative `id_client`, liée au rôle par la contrainte `utilisateur_client_selon_role` : `(role = 'client') = (id_client IS NOT NULL)`. La contrainte `utilisateur_equipe_technicien` réserve `code_equipe` aux techniciens. `jeton_rafraichissement` et `journal_acces_identite` pointent vers l'utilisateur ; le journal pointe aussi vers le demandeur lu (sans clé étrangère vers l'identité, qui peut être purgée). `journal_administration` pointe deux fois vers `utilisateur` : l'auteur de l'action et le compte concerné.

## MPD : choix pour PostgreSQL

| Sujet | Choix | Raison | Alternative écartée |
|---|---|---|---|
| Moteur | PostgreSQL 18 (dernière version mineure, image Docker épinglée) | Gratuit, prévu dans la stack, contraintes riches (`CHECK`, `UNIQUE NULLS NOT DISTINCT`) | MariaDB : déjà utilisé par GLPI, mais moins riche en contraintes |
| Identifiants des grosses tables | `BIGINT GENERATED ALWAYS AS IDENTITY` | Norme SQL ; empêche d'insérer un numéro à la main par erreur | `SERIAL` : ancienne syntaxe propre à PostgreSQL |
| Textes | `TEXT`, avec un `CHECK` de longueur quand une limite a un sens | Mêmes performances que `VARCHAR(n)` en PostgreSQL | `VARCHAR(255)` partout : limite arbitraire |
| Dates | `TIMESTAMPTZ`, stocké en UTC | Pas d'ambiguïté d'heure d'été ; même convention que le Parquet | `TIMESTAMP` sans fuseau |
| Listes fixes (statut, nature, rôle, action…) | `CHECK (colonne IN (…))` | Simple, lisible, modifiable par une migration | Type `ENUM` : difficile à modifier ; table de référence : trop lourd pour 3 à 5 valeurs internes |
| Colonnes chiffrées | `BYTEA` | Le chiffré n'est pas du texte | Texte en base64 : un tiers plus gros |
| **Chiffrement** | **Dans l'application Python** (bibliothèque `cryptography`, AES-GCM, clé dans `.env`) | La base ne voit jamais la clé ni le texte clair : une sauvegarde volée ou un administrateur de la base ne lit que des octets | `pgcrypto` dans PostgreSQL : la clé passe dans chaque requête et peut finir dans les journaux du serveur |
| Index | Sur chaque clé étrangère, plus `ticket (statut, date_ouverture)`, deux index de tri pour la liste de l'API (migration 005) et un index partiel sur `evenement (cle_correlation)` quand elle est remplie | PostgreSQL n'indexe **pas** les clés étrangères tout seul : sans index, jointures et contrôles de suppression sont lents | Tout indexer : ralentit les écritures |
| Suppressions | `ON DELETE CASCADE` seulement vers `identite_demandeur` et `evenement_original` ; `RESTRICT` ailleurs | On ne supprime jamais un ticket par accident en supprimant un client | `CASCADE` partout : pertes en chaîne |
| Rôles | `triage_owner` (crée les tables), `triage_app` (lecture et écriture), `triage_readonly` (lecture **sans** `identite_demandeur` ni `evenement_original`) | Moindre privilège ; les données personnelles restent hors de portée du rôle de lecture | Un seul compte : une fuite donne tout |
| Scripts et migrations | `sql/schema/NNN_*.sql`, numérotés, versionnés, joués **une seule fois** par `scripts/init_database.py` (suivi dans `migration_jouee`) | Lisible par le jury, se défend ligne par ligne, même résultat sur une base neuve et sur une base existante | Alembic : un outil de plus, avec des fichiers Python générés ; reconsidéré avec l'API, écarté parce que SQLAlchemy ne crée pas le schéma (voir ci-dessous) |
| Accès depuis l'API | SQLAlchemy 2.0 (ORM) : les classes **décrivent** les tables existantes, jamais `create_all` ; un test compare les classes et la base | Une seule source de vérité pour le schéma (le SQL), requêtes lisibles et paramétrées | SQL écrit à la main dans l'API : plus long et plus sujet aux erreurs ; ORM qui crée le schéma : deux sources de vérité à synchroniser |
| pgvector | **Non installé** | La recherche de cas similaires a été écartée le 23 octobre 2026 ; le référentiel n'exige pas de base vectorielle. Piste d'évolution : une table d'embeddings s'ajouterait sans toucher au reste | Installer pgvector avec une table vide : sans usage dans le projet |

## Installation et exploitation

Cette section se suit dans l'ordre, sur un poste neuf. Les mots de passe ne sont jamais écrits dans un fichier versionné : ils vont dans `.env`, ignoré par Git.

### Prérequis

- Docker avec Compose, et [uv](https://docs.astral.sh/uv/) ;
- les dépendances Python : `uv sync` ;
- le fichier `.env` créé à partir de `.env.example`, avec les variables PostgreSQL remplies.

| Variable | Rôle |
|---|---|
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` | Adresse et nom de la base (port 5433 par défaut, car 5432 peut être occupé) |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | Compte administrateur du conteneur, utilisé seulement pour créer les rôles et le schéma |
| `POSTGRES_OWNER_PASSWORD`, `POSTGRES_APP_PASSWORD`, `POSTGRES_READONLY_PASSWORD` | Un mot de passe par rôle du projet, 16 caractères minimum, tous différents |
| `DB_ENCRYPTION_KEY` | Clé AES-256 (64 caractères hexadécimaux) qui chiffre les identités des demandeurs, nécessaire à l'import (voir [IMPORT.md](https://github.com/timdazayous/Projet_Simplon_FIN_ETUDES/blob/main/IMPORT.md)) |

### Les trois commandes

Depuis la racine du dépôt :

```text
docker compose --env-file .env -f infra/postgres/docker-compose.yml up -d
uv run python scripts/init_database.py
uv run python scripts/load_taxonomy.py
```

1. La première démarre PostgreSQL 18.6 (image officielle épinglée, port `127.0.0.1:5433`, volume nommé, plafond de 512 Mo, contrôle de santé `pg_isready`).
2. `init_database.py` joue, dans l'ordre, `sql/schema/000_roles.sql` (création des trois rôles), la pose des mots de passe depuis `.env`, les **migrations** pas encore jouées (`001_init.sql`, `003_...`, `004_...`) puis `002_grants.sql` (les droits). Il est **rejouable** : une migration déjà jouée n'est pas rejouée, seuls les mots de passe et les droits sont remis à l'état voulu. Sur un conteneur neuf, la création prend moins d'une seconde. Voir [Migrations](#migrations).
3. `load_taxonomy.py` remplit les référentiels depuis `config/taxonomy.yaml` (catégories, types, priorités, équipes, règles de routage et leurs conditions) et depuis `config/contracts.yaml` (niveaux de contrat et SLA). Le sens est unique, du YAML vers la base. Il est **idempotent** : relancé sans changement du YAML, il ne modifie aucune ligne (le rapport affiche 0). Une règle de routage sans condition est la règle par défaut.

4. L'import des données agrégées (étape 4, après la base et la taxonomie) est décrit dans [IMPORT.md](https://github.com/timdazayous/Projet_Simplon_FIN_ETUDES/blob/main/IMPORT.md) : `uv run python scripts/import_aggregated.py`. Il demande en plus la variable `DB_ENCRYPTION_KEY` (clé AES-256 des identités chiffrées).

Pour repartir de zéro : `docker compose --env-file .env -f infra/postgres/docker-compose.yml down -v` (le `-v` supprime le volume, donc toutes les données).

### Migrations

Une **migration** est un fichier SQL numéroté de `sql/schema/` qui fait évoluer le schéma. `init_database.py` les joue dans l'ordre, **chacune une seule fois**, et inscrit son nom dans la table `migration_jouee` (nom du fichier, date). Chaque migration et son inscription forment une seule transaction : une erreur n'en laisse aucune trace, et la migration sera rejouée après correction.

| Fichier | Rôle |
|---|---|
| `000_roles.sql` | Rôles (rejoué à chaque exécution, sans effet s'ils existent) |
| `001_init.sql` | Schéma initial (31 tables) |
| `002_grants.sql` | Droits des rôles : **rejoué à chaque exécution**, après les migrations, pour que toute nouvelle table reçoive ses droits |
| `003_unique_reference_origine.sql` | Contrainte `UNIQUE (reference_origine)` sur `ticket` (Issue #84) |
| `004_comptes_et_sessions.sql` | Rôle `client`, colonne `utilisateur.id_client`, tables `jeton_rafraichissement` et `journal_acces_identite` (Issue #86) |
| `005_index_liste_tickets.sql` | Index `ticket (date_ouverture DESC, id_ticket DESC)` et `ticket (id_client, date_ouverture DESC, id_ticket DESC)` ; l'ancien index sur `id_client` seul disparaît (Issue #87, mesures dans [Requêtes et performances de l'API](../api/requetes.md)) |
| `006_date_creation_demandeur.sql` | Colonne `demandeur.date_creation` (obligatoire, défaut `now()`), pour la purge des demandeurs sans ticket (Issue #80) |
| `007_journal_administration.sql` | Colonne `utilisateur.doit_changer_mot_de_passe` (faux pour les comptes existants) et table `journal_administration` (Issue #114) |

**Base existante (celle du poste, déjà remplie).** Elle a été créée avant le suivi des migrations : `migration_jouee` n'existe pas. `init_database.py` la crée, constate que la table `ticket` est déjà là, **inscrit `001_init.sql` comme jouée sans l'exécuter**, puis joue 003, 004, 005, 006 et 007. Le journal l'écrit explicitement : « 001_init.sql inscrite sans être rejouée », puis « jouée » pour les seules migrations réellement exécutées (défaut corrigé dans l'Issue #87). Aucune donnée n'est touchée. Un test rejoue exactement ce scénario (base créée avec 001 et 002, tickets importés, puis migrations).

**Migration 006 sur une base remplie.** La colonne est ajoutée vide, remplie, puis déclarée obligatoire, dans une seule transaction. **Valeur de reprise** : pour un demandeur qui a des tickets, la date d'ouverture de son plus ancien ticket (il existait au moins depuis ce jour) ; pour un demandeur sans ticket, la **date de la migration** (on ignore depuis quand il existe : on repart de zéro plutôt que de risquer une suppression trop précoce). Alternative écartée : une date fixe très ancienne pour tous, qui ferait supprimer d'un coup l'identité de tous les demandeurs sans ticket au premier passage de la purge. Pour les nouveaux demandeurs, la base pose la date d'insertion (`DEFAULT now()`) : l'import n'a pas besoin de la fournir. Aucune identité ne peut donc être supprimée à ce titre avant 3 ans après la migration.

**Avant la migration 003 : contrôle des doublons.** La migration refuse de s'appliquer si un doublon existe (message : le nombre de doublons, jamais une référence). Pour les voir avant, lancer à la main :

```sql
SELECT reference_origine, count(*) FROM ticket
WHERE reference_origine IS NOT NULL
GROUP BY reference_origine HAVING count(*) > 1;
```

Une ligne par référence en double ; aucun résultat = la migration passera. La contrainte permet plusieurs références vides (`NULL`), car un ticket saisi dans l'application n'a pas de référence d'origine.

**Import et contrainte d'unicité.** L'import (IMPORT.md) lit déjà les références présentes avant d'insérer, puis insère avec `COPY`. Trois options ont été mesurées le 1ᵉʳ décembre 2026 sur 100 000 tickets (PostgreSQL 18.6 en conteneur, poste de développement, mesures indicatives) :

| Option | Durée pour 100 000 lignes neuves | Remarque |
|---|---|---|
| `COPY` sans contrainte (avant la migration 003) | 1,9 s | Référence |
| `COPY` avec la contrainte `UNIQUE` | 2,1 à 2,8 s | Environ 10 à 40 % de plus : il faut maintenir l'index d'unicité |
| `COPY` dans une table temporaire, puis `INSERT ... ON CONFLICT (reference_origine) DO NOTHING` | 2,7 s (lot neuf), 0,5 s (lot déjà présent) | `COPY` ne sait pas faire `ON CONFLICT` : il faut une table temporaire et une copie de plus |
| Lecture préalable des références (méthode actuelle) | 0,06 s pour 100 000 références | Quelques Mo de mémoire pour 383 000 références |

**Choix : garder la lecture préalable**, et laisser la contrainte comme **filet de sécurité** (un second import lancé par erreur, ou une insertion à la main). Raisons : la lecture coûte moins de 0,1 s, l'import a de toute façon besoin de savoir quels tickets sont nouveaux pour lier leurs événements et produits, et `ON CONFLICT` obligerait à passer par une table temporaire sans rien simplifier. **Alternative écartée** : `ON CONFLICT DO NOTHING` seul, plus court à écrire mais plus lent sur un lot neuf et qui masque silencieusement les lignes ignorées au lieu de les compter.

### Les trois rôles

| Rôle | Droits | Usage |
|---|---|---|
| `triage_owner` | Propriétaire de la base et des tables | Création du schéma seulement, jamais utilisé par l'application |
| `triage_app` | Lecture et écriture sur toutes les tables | API, chargement de la taxonomie, purge |
| `triage_readonly` | Lecture sur toutes les tables **sauf** `identite_demandeur`, `evenement_original` et `jeton_rafraichissement` ; le haché des mots de passe (`utilisateur.mot_de_passe_hache`) est aussi masqué | Analyses, tableaux de bord |

Aucun « droit par défaut » n'est posé sur les futures tables : une nouvelle table ne doit jamais être lisible par erreur. Après chaque migration qui ajoute des tables, rejouer `002_grants.sql` (via `init_database.py`).

### Valeurs choisies pour les listes fixes

Le MLD note qu'une colonne est une liste fixe sans toujours donner ses valeurs. Elles sont fixées dans `001_init.sql` ; en changer une demande une migration.

| Colonne | Valeurs autorisées |
|---|---|
| `ticket.nature` | `ticket`, `alerte` |
| `ticket.canal` | les six sources de `config/taxonomy.yaml` (`monitoring_connector`, `monitoring_email`, `support_email`, `admin_email`, `client_portal`, `internal`) |
| `ticket.statut` | `nouveau`, `en_cours`, `en_attente`, `resolu`, `clos` |
| `evenement.nature` | `message_client`, `reponse_technicien`, `note`, `alerte` |
| `evenement.etat_alerte` | `probleme`, `resolu` |
| `equipement.criticite` | `faible`, `moyenne`, `haute`, `critique` |
| `prediction.mode` | `automatique` (confiance suffisante), `exception` (cas incertain soumis à un humain) |
| `proposition_priorite.fournisseur` | `groq`, `ollama` |
| `version_modele.statut` | `candidate`, `active`, `archivee` |
| `utilisateur.role` | `client`, `technicien`, `responsable`, `administrateur` |
| `decision.action` | `accepte`, `corrige`, `refuse` |

### Purge RGPD

`scripts/purge_personal_data.py` se lance **une fois par mois**. Avec `--dry-run`, il compte sans rien modifier.

| Règle | Effet |
|---|---|
| Identité d'un demandeur : tous ses tickets sont finis et le plus récent date de plus de 3 ans (dernière date parmi ouverture, résolution et clôture ; pour un ticket résolu non clos, la résolution + 30 jours) | `identite_demandeur` supprimée ; le demandeur, son pseudonyme et ses tickets restent (`identites_supprimees`) |
| Identité d'un demandeur **sans aucun ticket**, créé il y a plus de 3 ans (`date_creation`) | Même effet (`identites_sans_ticket_supprimees`) |
| Contenu original d'un message : ticket clos depuis plus de 3 ans, ou résolu depuis plus de 3 ans et 30 jours | `evenement_original` supprimé ; le contenu masqué reste |
| Compte utilisateur désactivé depuis plus d'un an (`date_desactivation`) | Nom et courriel remplacés par « Utilisateur supprimé n° X », mot de passe vidé ; les décisions restent rattachées |
| Jeton de rafraîchissement expiré depuis plus de 30 jours | Ligne supprimée (`jetons_supprimes`) |
| Ligne du journal des accès aux identités de plus d'un an | Ligne supprimée (`acces_identite_supprimes`) |
| Ligne du journal d'administration des comptes de plus d'un an | Ligne supprimée (`actions_administration_supprimees`) |

Le rapport ne contient que sept compteurs (`identites_supprimees`, `identites_sans_ticket_supprimees`, `contenus_originaux_supprimes`, `comptes_anonymises`, `jetons_supprimes`, `acces_identite_supprimes`, `actions_administration_supprimees`), jamais de contenu ni d'identité. Exemple de rapport en simulation :

```text
Mode : simulation (--dry-run), rien n'est modifié
identites_supprimees : 0
identites_sans_ticket_supprimees : 0
contenus_originaux_supprimes : 0
comptes_anonymises : 0
jetons_supprimes : 0
acces_identite_supprimes : 0
actions_administration_supprimees : 0
```

**Ticket résolu jamais clos : lu comme clos, ou clôture automatique ?** Sur le terrain, les tickets passent à « résolu » et y restent. Deux solutions ont été comparées :

| | Lu comme clos par la purge (retenu) | Clôture automatique |
|---|---|---|
| Données métier | Aucune modifiée | `statut` et `date_cloture` écrits par un script |
| Statistiques (délais, volumes par statut) | Inchangées | Changent : une clôture automatique n'est pas une clôture décidée |
| Effet sur la purge | Les 3 ans courent dès la résolution + 30 jours | Les 3 ans courent dès la clôture automatique |
| Complexité | Une expression SQL, testée | Un second script, ses droits, ses tests, un journal |
| Réversibilité | Changer la valeur et relancer la purge | Un statut modifié ne se retrouve pas sans historique |

**Recommandation** : lire comme clos (retenu ici). Une clôture automatique reste une bonne pratique de service desk (GLPI la propose) mais c'est une décision métier du MSP, à prendre pour le confort des techniciens, pas pour la conformité. **N = 30 jours, validé le 2 décembre 2026.** Assez long pour qu'un client rouvre un ticket résolu, assez court pour ne pas retarder la purge de plus d'un mois sur une durée de 3 ans. Un ticket « résolu » sans date de résolution reste protégé : dans le doute, on ne purge pas.

Les durées de conservation qui ne concernent pas la base (texte masqué, pseudonyme, corpus, modèles, Parquet, sauvegardes, journaux) sont fixées dans le [registre des traitements](../rgpd/registre-traitements.md#durees-de-conservation-validees) (validées le 2 décembre 2026).

Pour l'automatiser sur le serveur de pré-production : une tâche planifiée mensuelle (cron ou planificateur du système) qui lance la commande sans `--dry-run` ; le choix de l'hébergeur reste ouvert.

### Tests

Les tests PostgreSQL sont dans `tests/test_database.py` (schéma, droits, purge), `tests/test_migrations.py` (migrations sur base neuve et sur base existante remplie, doublons, contraintes des comptes), `tests/test_import.py` (import, chiffrement), `tests/test_api_models.py` (classes ORM et tables) et `tests/test_api.py` (API). Ils utilisent les fixtures de `tests/conftest.py`. Ils créent une base temporaire, la suppriment à la fin, et sont **sautés** sans serveur. Pour les lancer en local, il faut un **serveur de test jetable**, jamais le conteneur `triage-postgres` (port 5433) : les rôles `triage_*` sont communs à tout le serveur, et les tests changent leur mot de passe, ce qui casserait la connexion de l'application. Par exemple, sur le port 5544 :

```text
docker run -d --rm --name triage-pg-test -e POSTGRES_PASSWORD=test -p 127.0.0.1:5544:5432 postgres:18.6
TEST_POSTGRES_HOST=127.0.0.1 TEST_POSTGRES_PORT=5544 TEST_POSTGRES_USER=postgres TEST_POSTGRES_PASSWORD=test uv run pytest tests/test_database.py tests/test_migrations.py tests/test_import.py tests/test_api_models.py tests/test_api.py -o addopts=
docker stop triage-pg-test
```

Le mot de passe `test` n'est pas un secret : le conteneur n'écoute que sur la machine locale et disparaît à l'arrêt (`--rm`). Sous PowerShell, définir les variables avec `$env:TEST_POSTGRES_PORT = "5544"` (une par ligne) avant `uv run pytest`.

Ils vérifient les 34 tables, un index sur chaque clé étrangère, la partition XT de `decision`, l'unicité de `proposition_priorite`, `NULLS NOT DISTINCT` de `ticket_produit`, `RESTRICT` à la suppression d'un client, `CASCADE` de l'identité et du contenu original, le refus de `triage_readonly` sur les deux tables personnelles, l'idempotence du chargement et la purge (lignes touchées, tickets résolus jamais clos, demandeurs sans ticket, `--dry-run`, rapport sans donnée). `tests/test_migrations.py` vérifie aussi la reprise de `date_creation` sur une base remplie. En CI, le job `postgres-tests` utilise un conteneur de service `postgres:18.6`, le même tag que le Compose.
