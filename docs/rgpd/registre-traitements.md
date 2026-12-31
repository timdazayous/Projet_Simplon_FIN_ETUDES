# Registre des traitements et procédures de tri (RGPD)

Cette page est le **registre des traitements** de données personnelles (article 30 du RGPD) de l'application de triage des tickets, avec les **procédures de tri** (purge, masquage, demandes des personnes). Elle répond à la compétence C4 du bloc E1 : une base de données conforme au RGPD.

**Statut : brouillon rédigé le 1ᵉʳ décembre 2026, à relire et valider par le développeur.** Les bases légales et les durées de conservation sont des **hypothèses argumentées**, pas un avis juridique. Les points non confirmés sont listés dans la section [Points ouverts](#points-ouverts).

## Responsable de traitement et périmètre

- **Responsable de traitement** : le MSP fictif commanditaire du projet (une trentaine de personnes, une soixantaine de PME clientes). Voir la [note de cadrage](../cadrage.md).
- **Rôle du MSP** : il traite les tickets de ses clients pour leur rendre le service de support. Pour ces données, il agit en pratique comme **sous-traitant de ses clients** (article 28). Pour les comptes de ses propres techniciens, il est responsable de traitement. Ce double rôle est une hypothèse à faire valider.
- **Délégué à la protection des données (DPO)** : ce rôle existe dans le cadrage du projet. Il tient ce registre et traite les demandes des personnes.
- **Personnes concernées** : les demandeurs (employés des PME clientes), les techniciens et les responsables du MSP.

**Hors périmètre** : les sources publiques sans personne (dates de fin de support de endoflife.date, avis du CERT-FR, problèmes connus de Windows, produits, versions, CVE) ne contiennent pas de donnée personnelle. Elles ne figurent pas au registre.

**Données de test** : tous les tickets du projet sont fictifs ou issus de jeux publics. Ce registre décrit le fonctionnement prévu **avec de vrais tickets**.

## Vue d'ensemble

| N° | Traitement | Finalité en une phrase |
|---|---|---|
| T1 | [Gestion des tickets et des demandeurs](#t1-gestion-des-tickets-et-des-demandeurs) | Recevoir, classer et suivre les demandes de support |
| T2 | [Comptes des utilisateurs et traçabilité des décisions](#t2-comptes-des-utilisateurs-et-tracabilite-des-decisions) | Authentifier les techniciens et garder la trace de ce qu'ils décident |
| T3 | [Entraînement et évaluation du classifieur](#t3-entrainement-et-evaluation-du-classifieur) | Apprendre à classer les tickets |
| T4 | [Réévaluation de la priorité par le LLM](#t4-reevaluation-de-la-priorite-par-le-llm) | Proposer une hausse de priorité sur message client |
| T5 | [Extraction depuis GLPI](#t5-extraction-depuis-glpi) | Alimenter la base à partir de l'outil de ticketing |
| T6 | [Journaux et monitoring](#t6-journaux-et-monitoring) | Surveiller le service sans lire les tickets |

## Conventions des fiches

- **Pseudonymisation** : un identifiant est remplacé par un HMAC à clé (`PSEUDONYMIZATION_KEY`, dans `.env`), impossible à inverser sans la clé. **Une donnée pseudonymisée reste une donnée personnelle** au sens du RGPD, car la clé permet de relier le pseudonyme à la personne.
- **Chiffrement** : réversible, fait dans l'application (AES-GCM). La clé n'est jamais dans la base.
- **Masquage** : le texte libre est nettoyé à l'import (noms, courriels, téléphones et secrets remplacés par une balise). Il peut laisser passer des cas non prévus : le texte masqué est **moins risqué, mais pas anonyme**. Voir [Masquage des noms](../donnees/masquage-noms.md) et [Extraction SQL des tickets GLPI](../donnees/glpi-extraction-sql.md).
- **Base légale** : toujours une hypothèse argumentée, d'après l'article 6 du RGPD.

## T1 Gestion des tickets et des demandeurs

| Rubrique | Contenu |
|---|---|
| Finalité | Recevoir les tickets et alertes, les classer (catégorie, urgence, équipe), les router et les suivre jusqu'à la clôture |
| Base légale (hypothèse) | Exécution du contrat de support entre le MSP et ses clients (article 6, 1, b), complétée par l'intérêt légitime du MSP à tenir un historique de support (article 6, 1, f). Argument : le support ne peut pas être rendu sans traiter l'identité du demandeur |
| Personnes concernées | Demandeurs : employés des PME clientes |
| Catégories de données | Identité du demandeur (nom, prénom, courriel, téléphone) ; pseudonyme ; texte du ticket (objet et messages) ; contenu original des messages ; dates ; nom d'hôte des équipements |
| Source | Courriels, portail client, connecteurs de supervision, import depuis GLPI (T5) |
| Destinataires | Techniciens et responsables du MSP. Le rôle d'analyse en lecture seule n'accède ni aux identités ni aux contenus originaux. Via l'API de données (Issue #87), un compte « client » ne lit que les tickets de son entreprise (autorisation au niveau de l'objet) |
| Transfert hors UE | Aucun. La base PostgreSQL est hébergée par le MSP. L'hébergeur de pré-production reste à choisir (voir [Points ouverts](#points-ouverts)) |
| Durée de conservation | Identité : 3 ans après le dernier ticket du demandeur. Contenu original : 3 ans après la clôture du ticket. Texte masqué, pseudonyme et métadonnées : pas de durée fixée (voir points ouverts). Secrets : jamais stockés |
| Mesures de sécurité | Identité et contenu original dans des tables séparées, **chiffrés** dans l'application. Nom d'hôte des équipements pseudonymisé. Texte d'analyse **masqué**. Rôles PostgreSQL séparés (`triage_app`, `triage_readonly`). Secrets collés dans un ticket détectés et masqués à l'import. **API de données** : réponses limitées par des modèles qui excluent pseudonymes, chiffrés et contenus originaux ; l'identité n'est déchiffrée qu'à la demande, pour les rôles responsable et administrateur seulement, et **chaque lecture est inscrite** dans le journal des accès (qui, quand, quel demandeur, jamais la valeur) ; texte des tickets jamais écrit dans les journaux (testé) |

## T2 Comptes des utilisateurs et traçabilité des décisions

| Rubrique | Contenu |
|---|---|
| Finalité | Authentifier les techniciens, responsables et administrateurs ; garder la trace des décisions (exception traitée, revue de priorité, correction) pour la sécurité, l'audit et le ré-entraînement |
| Base légale (hypothèse) | Intérêt légitime du MSP à sécuriser l'accès à l'outil et à tracer les décisions (article 6, 1, f). Argument : sans compte nominatif, pas de traçabilité |
| Personnes concernées | Techniciens, responsables, administrateurs du MSP ; **contacts des entreprises clientes** qui ont un compte « client » (Issue #86) |
| Catégories de données | Courriel professionnel, nom affiché, mot de passe haché, rôle, entreprise (comptes client), état actif, date de désactivation, dernière connexion ; décisions (date, action, commentaire masqué) ; **jetons de rafraîchissement** (empreinte de l'identifiant, dates, famille de session) ; **journal des accès aux identités** (utilisateur, demandeur lu, date : jamais la valeur lue) ; **journal d'administration des comptes** (auteur, compte concerné, date, action, noms des champs modifiés : jamais leurs valeurs) |
| Source | Création du compte par un administrateur (API d'administration ou `scripts/create_user.py`), jamais d'inscription publique |
| Destinataires | Administrateurs. Les décisions servent à l'entraînement (T3) sans l'identité de leur auteur. Un compte « client » ne voit que les tickets de son entreprise |
| Transfert hors UE | Aucun |
| Durée de conservation | Compte actif : tant que la personne travaille au MSP. Après le départ : désactivé le jour du départ, puis **anonymisé un an plus tard** (« Utilisateur supprimé n° X », mot de passe vidé). Les décisions restent rattachées au compte anonyme. **Jetons de rafraîchissement** : supprimés 30 jours après leur expiration (7 jours de validité). **Journal des accès aux identités** : une ligne est supprimée 1 an après sa date (durée validée le 2 décembre 2026, dans la fourchette de 6 mois à 1 an recommandée par la CNIL). **Journal d'administration des comptes** : 1 an, durée alignée sur celle du journal des accès (durée validée le 31 décembre 2026) |
| Mesures de sécurité | Mot de passe provisoire tiré au hasard, affiché une seule fois et à changer avant tout accès ; dernier administrateur protégé ; chaque action sur un compte journalisée. Mot de passe haché en Argon2id, jamais réversible ; haché et table des jetons masqués pour le rôle en lecture seule ; commentaires de décision masqués ; accès par rôle ; jetons signés (HS256), courts (15 minutes pour l'accès), rotation et détection de réutilisation ; jamais le jeton lui-même en base (empreinte SHA-256) ; limitation à 5 tentatives de connexion par minute et par adresse IP ; réponse identique pour un compte inconnu et un mauvais mot de passe ; ni mot de passe, ni jeton, ni courriel dans les journaux (testé) |

## T3 Entraînement et évaluation du classifieur

| Rubrique | Contenu |
|---|---|
| Finalité | Entraîner, évaluer et ré-entraîner le classifieur maison (catégorie, urgence, équipe) à partir de tickets, y compris les corrections des techniciens |
| Base légale (hypothèse) | Intérêt légitime du MSP à améliorer la qualité de son tri (article 6, 1, f), avec compatibilité de finalité avec le support (article 6, 4). Argument : seuls des textes masqués sont utilisés et les personnes ne sont pas visées. À confirmer, avec une analyse d'impact si de vrais tickets sont utilisés |
| Personnes concernées | Demandeurs (par leurs textes), techniciens (par leurs corrections) |
| Catégories de données | Texte masqué des tickets, étiquettes (catégorie, type, priorité), corrections. Aucune identité, aucun contenu original |
| Source | Jeux publics traduits, tickets générés, extraction GLPI (T5), décisions des techniciens |
| Destinataires | Développeur, CI GitHub Actions (entraînement sur CPU), MLflow local. Les données ne sont pas dans le dépôt public |
| Transfert hors UE | Aucun pour les données du MSP en local. Le runner GitHub Actions est un service américain : tant que le corpus contient seulement des données publiques et générées, aucune donnée personnelle n'y passe. **Point ouvert** pour le ré-entraînement sur de vrais tickets |
| Durée de conservation | Non fixée pour le corpus et les versions du modèle (voir points ouverts) |
| Mesures de sécurité | Pseudonymisation et masquage **avant** tout traitement ; aucun jeu de données dans le dépôt ; DVC pour les versions ; accès restreint |

## T4 Réévaluation de la priorité par le LLM

| Rubrique | Contenu |
|---|---|
| Finalité | Quand un client écrit sur un ticket ouvert, proposer une hausse de priorité avec échéance et justification, soumise à la revue de priorité d'un humain. Aucune action automatique |
| Base légale (hypothèse) | Intérêt légitime du MSP à repérer les urgences (article 6, 1, f). Pas de décision automatisée à effet juridique, puisqu'un humain valide toujours (article 22 non applicable, à confirmer) |
| Personnes concernées | Demandeurs (par leurs messages) |
| Catégories de données | **Texte masqué et pseudonymisé** du message et du ticket. Ni identité, ni contenu original, ni secret |
| Source | Base de l'application (texte masqué) |
| Destinataires | **Groq** (fournisseur principal, sous-traitant ultérieur) ; **Ollama** en local (repli, aucun envoi externe) |
| Transfert hors UE | **Oui pour Groq.** D'après la documentation officielle de Groq, les données conservées le sont aux États-Unis, et le contrat de traitement prévoit les clauses contractuelles types de l'Union (voir [Groq : ce qui est confirmé](#groq-ce-qui-est-confirme-et-ce-qui-reste-a-verifier)). L'envoi est limité au texte masqué. Une donnée pseudonymisée **reste une donnée personnelle** : le transfert doit donc être encadré |
| Durée de conservation | Côté application : la proposition est conservée avec le ticket. Côté Groq : par défaut, pas de conservation des données d'inférence ; des journaux temporaires peuvent être gardés jusqu'à 30 jours dans des cas limités (détail plus bas) |
| Mesures de sécurité | Masquage et pseudonymisation **avant tout envoi** (règle du projet) ; clé d'API dans `.env` ; contenu des requêtes et réponses **jamais journalisé** ; erreurs 429 gérées ; repli Ollama désactivable ; option de conservation nulle (Zero Data Retention) à activer dans la console Groq |

**État de mise en œuvre** : le client LLM existe, mais le script de mesure n'utilise que des textes fictifs. L'envoi de vrais tickets masqués n'est pas encore en place (phase 3). Voir [Service LLM](../service-llm.md).

## T5 Extraction depuis GLPI

| Rubrique | Contenu |
|---|---|
| Finalité | Lire les tickets de l'outil de ticketing et les verser, déjà protégés, dans la chaîne de données |
| Base légale (hypothèse) | Celle de T1 : exécution du contrat de support et intérêt légitime. L'extraction ne crée pas de nouvelle finalité |
| Personnes concernées | Demandeurs et techniciens présents dans GLPI |
| Catégories de données | Lues : tickets (objet, texte, dates, catégorie), liens vers les demandeurs. Écrites : texte masqué, pseudonymes. Les colonnes personnelles inutiles ne sont pas lues |
| Source | Base MariaDB de GLPI, par le compte `glpi_reader` |
| Destinataires | La chaîne de données du projet (fichiers Parquet, puis base PostgreSQL) |
| Transfert hors UE | Aucun (GLPI et sa base sont locaux) |
| Durée de conservation | Aucune donnée brute écrite sur disque. Les fichiers produits suivent les durées de T1 et T3 |
| Mesures de sécurité | Compte en **lecture seule** (droits SQL limités, transaction en lecture seule) ; colonnes listées une à une (minimisation) ; pseudonymisation par HMAC et masquage **avant l'écriture** ; noms inconnus de GLPI masqués par règles, liste de prénoms et modèle de langue ; journaux limités à des compteurs et codes d'erreur (testé) |

## T6 Journaux et monitoring

| Rubrique | Contenu |
|---|---|
| Finalité | Suivre la disponibilité, les erreurs et les performances du service, détecter les dérives du modèle, alerter |
| Base légale (hypothèse) | Intérêt légitime du MSP à garantir la sécurité et le bon fonctionnement du service (article 6, 1, f) |
| Personnes concernées | Aucune n'est visée. Des données personnelles indirectes sont possibles (identifiant de compte, adresse IP de connexion : l'API journalise l'adresse IP d'un échec de connexion, pour repérer une attaque, sans courriel ni mot de passe) |
| Catégories de données | Métadonnées : fournisseur, modèle, latence, tokens, code d'erreur, numéro de tentative, compteurs. **Jamais** : contenu de ticket, prompt, réponse du LLM, clé d'API, message d'erreur du fournisseur |
| Source | Journaux de l'application et du service LLM, métriques Prometheus |
| Destinataires | Développeur, administrateurs (Grafana, Loki) |
| Transfert hors UE | Aucun (outils auto-hébergés) |
| Durée de conservation | **À fixer** avec le bloc E5 (voir points ouverts) |
| Mesures de sécurité | Interdiction de journaliser un contenu de ticket ; les tests vérifient l'absence de texte de ticket dans les journaux de l'extraction ; l'accès aux journaux de l'API (comptes, adresses IP) est à décrire au bloc E5 |

**À confirmer avec E5** : cette fiche décrit l'intention du projet. Les journaux de l'API et du monitoring de production n'existent pas encore.

## Groq : ce qui est confirmé et ce qui reste à vérifier

Sources officielles consultées le 1ᵉʳ décembre 2026 :

- [Your Data in GroqCloud](https://console.groq.com/docs/your-data) (documentation de Groq) ;
- [Data Processing Addendum for GroqCloud Services](https://console.groq.com/docs/legal/customer-data-processing-addendum) (contrat de traitement des données de Groq).

| Sujet | Ce que disent ces sources | Statut |
|---|---|---|
| Conservation | Par défaut, Groq ne conserve pas les données des requêtes d'inférence. Des entrées et sorties peuvent être journalisées temporairement dans des cas limités (fiabilité du service, enquête sur un abus), pendant 30 jours au plus. Les métadonnées d'usage sont toujours conservées | Confirmé par la documentation |
| Option de conservation nulle | Zero Data Retention activable dans les réglages « Data Controls » de la console | Confirmé. **À activer** avant tout envoi réel |
| Localisation | Les données conservées le sont dans des espaces de stockage Google Cloud situés aux États-Unis | Confirmé par la documentation |
| Mécanisme de transfert | Le contrat indique que Groq peut traiter les données aux États-Unis et dans d'autres pays où lui-même ou ses sous-traitants opèrent. Il prévoit les clauses contractuelles types de l'Union : module 2 (responsable de traitement vers sous-traitant) et module 3 (sous-traitant vers sous-traitant ultérieur). Pour les tickets, le MSP étant sous-traitant de ses clients (hypothèse ci-dessus), c'est le **module 3** qui s'appliquerait. Clauses réputées signées à la conclusion du contrat, régies par le droit irlandais | Confirmé comme texte. **Applicabilité à l'offre gratuite non vérifiée** (voir ci-dessous) |
| Sous-traitants ultérieurs | Liste publiée sur [trust.groq.com/subprocessors](https://trust.groq.com/subprocessors) ; préavis de 15 jours avant un changement | Non relue, à consulter |

**Ce que ces sources ne permettent pas d'affirmer** :

- que le contrat de traitement couvre un compte de l'**offre gratuite** : le texte dit « en concluant le contrat », sans préciser pour quelle offre ;
- la liste des pays où Groq et ses sous-traitants traitent les données pendant l'inférence : le contrat ne les nomme pas ;
- l'existence d'une analyse d'impact du transfert et des mesures complémentaires prévues.

Ces points sont repris dans les [Points ouverts](#points-ouverts). Rien dans cette page ne doit être présenté comme une garantie de conformité de Groq.

## Procédures de tri

Un « tri » désigne ici toute règle qui limite, supprime ou masque des données personnelles. Les procédures automatisées sont décrites par leur script. Les autres sont des procédures humaines, avec un rôle responsable.

### Procédures automatisées

| Donnée | Règle | Fréquence | Outil | Preuve |
|---|---|---|---|---|
| Identité du demandeur (nom, prénom, courriel, téléphone chiffrés) | Supprimée quand **tous** ses tickets sont finis et que le plus récent a plus de 3 ans (dernière date parmi ouverture, résolution, clôture). Un ticket **résolu mais jamais clos** compte comme clos 30 jours après sa résolution (validé le 2 décembre 2026). Le demandeur, son pseudonyme et ses tickets restent | Mensuelle | `scripts/purge_personal_data.py`, règle `identites_supprimees` | Rapport de la purge (compteur seul) ; tests PostgreSQL de la purge |
| Identité d'un demandeur **sans aucun ticket** | Supprimée 3 ans après la création du demandeur (`demandeur.date_creation`, migration 006) | Mensuelle | Même script, règle `identites_sans_ticket_supprimees` | Rapport de la purge ; tests |
| Contenu original chiffré d'un message | Supprimé 3 ans après la clôture du ticket (ou 3 ans et 30 jours après la résolution d'un ticket jamais clos). Le texte masqué reste | Mensuelle | Même script, règle `contenus_originaux_supprimes` | Rapport de la purge ; tests |
| Compte d'un utilisateur | Anonymisé un an après sa désactivation : nom et courriel remplacés par « Utilisateur supprimé n° X », mot de passe vidé. Les décisions restent | Mensuelle | Même script, règle `comptes_anonymises` | Rapport de la purge ; tests |
| Secrets collés dans un ticket (mots de passe, clés, certificats) | Détectés et remplacés par une balise à l'import. **Jamais stockés**, même chiffrés | À chaque import | `src/data/pseudonymize.py` | Tests du masquage (17 formats de courriel, téléphone et secret) |
| Courriels et téléphones dans le texte libre | Remplacés par une balise à l'import | À chaque import | `src/data/pseudonymize.py` | Mêmes tests |
| Noms de personnes dans le texte libre | Masqués : noms connus de la source, règles de mise en page, liste de prénoms, modèle spaCy, propagation | À chaque import | `src/data/name_masking.py` | Mesures de [Masquage des noms](../donnees/masquage-noms.md) |
| Identifiants de personnes | Remplacés par un HMAC à clé | À chaque import | `src/data/pseudonymize.py` | Tests de stabilité et d'absence de collision |
| Jetons de rafraîchissement expirés | Supprimés 30 jours après leur expiration | Mensuelle | Même script, règle `jetons_supprimes` | Rapport de la purge ; tests |
| Journal des accès aux identités | Lignes de plus d'un an supprimées | Mensuelle | Même script, règle `acces_identite_supprimes` | Rapport de la purge ; tests |
| Journal d'administration des comptes | Lignes de plus d'un an supprimées | Mensuelle | Même script, règle `actions_administration_supprimees` | Rapport de la purge ; tests |
| Contenu de ticket dans les journaux | Interdit | En continu | Conception du code de journalisation | Tests de l'extraction et du client LLM |

Le script de purge accepte l'option `--dry-run` pour **compter sans rien modifier**. Son rapport ne contient que sept compteurs, jamais un contenu ni une identité. En pré-production, une tâche planifiée mensuelle lance la commande ; l'hébergeur n'est pas encore choisi. Le détail est dans le [modèle de données](../donnees/modele-donnees.md), section « Purge RGPD ».

### Procédures non automatisées

Ces procédures n'ont pas encore d'outil. Elles sont décrites pour que chacune ait un responsable et une trace. Les fréquences et les rôles sont des propositions.

| Situation | Règle | Fréquence | Qui fait quoi | Preuve |
|---|---|---|---|---|
| Demande d'accès d'une personne | Répondre dans le mois (article 12, 3 du RGPD). Retrouver la personne par son courriel : le **pseudonyme** (HMAC du courriel en minuscules) permet de retrouver ses tickets sans déchiffrer la table des identités | Au fil des demandes | Le DPO enregistre la demande et vérifie l'identité du demandeur ; un administrateur lance la recherche ; le DPO envoie la réponse | Ligne dans un journal des demandes (date, nature, réponse), sans contenu |
| Demande d'effacement d'une personne | Supprimer son identité et les contenus originaux de ses messages sans attendre 3 ans, sauf obligation de conserver. Les tickets, leur texte masqué et le pseudonyme restent. **Aucun script n'existe** : opération faite par un administrateur avec le rôle d'application | Au fil des demandes | Le DPO instruit et décide ; un administrateur exécute ; le DPO confirme à la personne | Journal des demandes ; vérification de la suppression |
| Départ d'un technicien | Désactiver le compte **le jour du départ** (`actif` à faux, `date_desactivation` remplie). L'anonymisation suit un an plus tard par la purge | À chaque départ | Le responsable d'équipe prévient un administrateur ; l'administrateur désactive le compte (`POST /api/v1/admin/utilisateurs/{id}/desactivation`, qui remplit la date et révoque les sessions) et retire les accès (clés, outils) | Date de désactivation en base ; liste des accès retirés |
| Revue des comptes actifs | Vérifier que chaque compte actif correspond à une personne présente et que son rôle est juste | Trimestrielle (proposition) | Un administrateur prépare la liste ; le responsable d'équipe valide | Liste commentée dans un ticket |
| Contrôle de la purge | Lire le rapport mensuel, lancer `--dry-run` en cas de doute, vérifier qu'aucun compteur n'est anormal | Mensuelle | Un administrateur | Rapport archivé (compteurs seuls) |
| Remplacement de la clé de pseudonymisation | En cas de fuite de la clé : changer la clé et refaire une extraction complète (`--full`). Les anciens pseudonymes ne se rapprochent plus des nouveaux | À la demande | Un administrateur, avec le développeur | Entrée du journal du projet |

### Durées de conservation validées

Ces durées complètent la purge de la base. Proposées par le développeur assisté par l'IA, elles ont été **validées par le développeur le 2 décembre 2026** (dans un vrai MSP, elles le seraient aussi par le DPO). Références vérifiées : la recommandation de la CNIL sur la journalisation (2021) conseille de garder les journaux de 6 mois à 1 an ; l'article 2224 du Code civil fixe la prescription de droit commun à 5 ans. Les données publiques et générées du corpus ne sont pas des données personnelles : seules comptent les données issues de vrais tickets, masqués ou non.

| Donnée | Durée | Pourquoi | Alternative écartée | Procédure et fréquence |
|---|---|---|---|---|
| Texte masqué des tickets (`ticket.objet`, `evenement.contenu`) | 5 ans après la clôture, puis remplacé par la mention « [purgé] » | Utile aux statistiques et au ré-entraînement ; le masquage n'est pas parfait (voir [Masquage des noms](../donnees/masquage-noms.md)), donc une durée limitée. 5 ans = prescription civile : un litige avec un client reste possible jusque-là | Conserver sans limite : masquage imparfait. Supprimer avec l'identité (3 ans) : perd l'historique utile au modèle | **Non automatisée aujourd'hui** : une règle de plus dans la purge mensuelle, prévue par l'Issue #103 |
| Pseudonyme du demandeur | Même durée que le texte masqué : 5 ans après son dernier ticket, puis remplacé par une valeur aléatoire | Tant que les tickets existent, le pseudonyme permet les statistiques par demandeur et la réponse à une demande d'accès. Ensuite, il ne sert plus et permettrait de retrouver la personne avec la clé | Détruire la clé de pseudonymisation : casserait aussi les pseudonymes encore utiles. Supprimer le demandeur : les tickets perdraient leur lien | **Non automatisée** : même règle future que ci-dessus (#103). Mensuelle |
| Corpus d'entraînement issu de vrais tickets masqués | Reconstruit à chaque ré-entraînement depuis la base ; les tickets déjà purgés n'y entrent plus. Chaque corpus est supprimé 12 mois après l'archivage de la version de modèle qu'il a produite | Un modèle doit pouvoir être reproduit pendant sa vie, pas au-delà. Les jeux publics et générés ne sont pas concernés | Garder tous les corpus : les tickets purgés survivraient dans les anciens corpus | **Manuelle**, à chaque archivage de modèle : supprimer le corpus et son entrée dans le cache DVC (`dvc gc`). Jamais dans le dépôt Git (déjà ignoré) |
| Versions du modèle (`version_modele`, artefacts MLflow) | Version active + 2 précédentes pour revenir en arrière ; une version archivée est supprimée après 12 mois | Un modèle appris sur des textes masqués peut en mémoriser des fragments (risque faible avec TF-IDF et régression logistique, à réévaluer pour CamemBERT). Garder trop de versions grossit ce risque sans bénéfice | Garder toutes les versions : utile à la traçabilité (E3), mais contraire à la limitation de durée. La trace (métriques, rapport) reste, pas l'artefact | **Manuelle**, à chaque ré-entraînement : supprimer les versions hors fenêtre dans MLflow |
| Fichiers Parquet de l'historique et extractions brutes (`data/raw/`, `data/processed/`) | Extractions brutes : 30 jours après un import réussi. Parquet : 5 ans au plus, et recréés depuis la source plutôt que conservés | Ce sont des copies de la base : elles rendraient inutile la purge si elles restaient. La source (GLPI) reste la référence | Conserver pour rejouer l'import : possible en réextrayant | **Manuelle**, mensuelle, **juste après la purge** : supprimer les fichiers de plus de 30 jours (`find data/raw -mtime +30` sous Linux), noter le nombre dans le contrôle mensuel |
| Sauvegardes de la base | 30 jours, chiffrées. Au plus 30 jours après une purge, une identité purgée n'existe plus dans aucune sauvegarde | Une sauvegarde est la copie qui contourne la purge. Après une **restauration**, rejouer la purge aussitôt (sinon les identités déjà purgées reviennent) | Une sauvegarde annuelle longue durée : exposerait des identités supprimées pendant un an | **Non automatisée** (aucune sauvegarde planifiée aujourd'hui sur le poste) : `pg_dump` quotidien, rotation à 30 jours, à mettre en place avec la pré-production |
| Journaux techniques (API, Loki, conteneurs) | 90 jours | Suffisant pour déboguer un incident (E5). Ne contiennent ni contenu de ticket ni identité ; une adresse IP ou un identifiant de compte reste une donnée personnelle | 1 an : inutile pour le débogage. 7 jours : trop court pour une enquête | À caler avec l'E5 : réglage de rétention de Loki, vérifié lors du contrôle mensuel |
| Journaux d'authentification (connexions, échecs) | 6 mois | Dans la fourchette de 6 mois à 1 an recommandée par la CNIL pour les journaux (2021). Utile à la détection d'intrusion | 1 an : pas nécessaire ici | Même mécanisme que ci-dessus |
| Journal des accès aux identités | 1 an (déjà en place) | Contrôle des abus de lecture ; durée alignée sur les journaux de sécurité | Aucune | **Automatisée** : règle `acces_identite_supprimes` |
| Métriques (Prometheus) | 30 jours | Pas de donnée personnelle ; durée de débogage | Aucune | Option `--storage.tsdb.retention.time=30d`, à poser avec l'E5 |

**Contrôle mensuel de la conservation** (ajouté aux procédures non automatisées) : lancer la purge, supprimer les fichiers hors durée, noter les compteurs dans un ticket. Un administrateur, le jour de la purge.

## Points ouverts

À traiter avant l'usage de vrais tickets ou du service Groq.

### Cas non couverts par la purge

- **Décisions d'un technicien anonymisé** : elles restent rattachées au compte anonyme. À confirmer que cela suffit pour l'audit.
- **Durées ci-dessus** : validées le 2 décembre 2026. Deux demandent encore du développement : la purge du texte masqué et du pseudonyme (#103) et la sauvegarde avec rotation (avec la pré-production).
- **Journaux de l'API et monitoring** : la durée est proposée (90 jours, 6 mois pour l'authentification) ; le contenu exact des journaux (identifiant de compte, adresse IP) reste à décrire avec le bloc E5.

### Transfert vers Groq

- **Contrat de traitement et offre gratuite** : faire confirmer par Groq que le contrat de traitement, avec ses clauses contractuelles types, s'applique à l'offre gratuite. Sans cette confirmation, l'usage de Groq avec de vrais tickets n'est pas défendable et le repli Ollama devient le seul chemin.
- **Zero Data Retention** : l'activer dans la console avant le premier envoi réel, et le noter dans le journal du projet.
- **Pays de traitement** : le contrat ne les nomme pas. Consulter la [liste des sous-traitants de Groq](https://trust.groq.com/subprocessors) et décider si elle est acceptable.
- **Analyse d'impact du transfert** : à documenter si le projet utilise de vrais tickets (hypothèse : exigence issue de la jurisprudence européenne sur les transferts, à faire confirmer).
- **Information des clients** : le MSP devrait informer ses clients que leurs tickets peuvent être traités par un sous-traitant ultérieur hors UE, selon son contrat. Aucun contrat client n'existe dans ce projet fictif.
- **Alternative non tranchée** : n'envoyer à Groq que des textes sans pseudonyme, ou utiliser Ollama seul.

### Autres points

- **Bases légales** : toutes sont des hypothèses. Le double rôle du MSP (sous-traitant de ses clients, responsable de traitement pour ses techniciens) est à faire valider.
- **Analyse d'impact (AIPD)** : à examiner si le traitement de vrais tickets, la réévaluation par un LLM ou le suivi des décisions des techniciens la rendent nécessaire.
- **Hébergeur de pré-production** : sa localisation et son contrat de sous-traitance sont à vérifier une fois choisi.
- **Runner GitHub Actions** : le ré-entraînement sur de vrais tickets masqués passerait par un service américain, à évaluer.

## Pages liées

| Page | Ce qu'elle apporte à ce registre |
|---|---|
| [Modèle de données (Merise)](../donnees/modele-donnees.md) | Traitement RGPD de chaque attribut, règles de gestion, rôles PostgreSQL, purge |
| [Extraction SQL des tickets GLPI](../donnees/glpi-extraction-sql.md) | Compte en lecture seule, pseudonymisation, masquage |
| [Masquage des noms](../donnees/masquage-noms.md) | Noms absents de GLPI |
| [Service LLM](../service-llm.md) | Données envoyées, journalisation, repli Ollama |
| [Assemblage du corpus](../donnees/corpus.md) | Données d'entraînement |
| [Note de cadrage](../cadrage.md) | Rôles et exigences RGPD |
