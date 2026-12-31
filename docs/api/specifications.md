# Spécifications de l'API de données

Cette page fixe **ce que l'API REST renvoie**, avant son écriture (Issue #87, compétence C5 du bloc E1). Le code la suit, et les tests vérifient chaque ligne : données renvoyées, filtres, rôles autorisés, codes de réponse. Le schéma OpenAPI complet, généré par FastAPI, est publié avec ce site : [openapi.json](openapi.json). L'accès direct à la base est décrit dans [Accès direct à la base](acces-base.md).

**Périmètre décidé le 1ᵉʳ décembre 2026** : l'API est en **lecture seule** pour les données métier ; les seules écritures sont celles des [comptes](#administration-des-comptes) (Issue #114). Elle expose quatre familles de données : les tickets (et leurs événements), les clients, les référentiels et les statistiques, plus l'identité des demandeurs sous contrôle strict. L'authentification et les rôles sont décrits dans [la page du socle](index.md).

## Règles communes

### Adresses, format et versions

- Toutes les routes sont sous `/api/v1`. Les réponses sont en JSON, en UTF-8.
- Les dates sont au format ISO 8601 (`2026-03-14` pour une date, `2026-03-14T09:30:00Z` pour un instant).
- Les noms des champs sont ceux de la base (français, sans accent), pour que l'API et le [modèle de données](../donnees/modele-donnees.md) se lisent ensemble.

### Authentification et rôles

Toutes les routes de données exigent `Authorization: Bearer <jeton d'accès>`. Quatre rôles existent : `client`, `technicien`, `responsable`, `administrateur`. Dans les tableaux ci-dessous, « Tous » désigne ces quatre rôles.

**Compte client (OWASP API1)** : un compte `client` ne voit que les données de **son entreprise**. Le filtre vient du compte authentifié, jamais d'un paramètre. Un objet d'une autre entreprise répond **404**, comme un objet qui n'existe pas : l'appelant ne peut pas deviner qu'il existe. Le client ne voit pas non plus les événements de nature `note` (notes internes des techniciens).

### Pagination (OWASP API4)

Toute liste dont la taille n'est pas bornée par construction est paginée.

| Paramètre | Règle | Défaut |
|---|---|---|
| `page` | Entier de 1 à 10 000 | 1 |
| `page_size` | Entier dès 1 ; **ramené à 100** au-delà | 20 |

Réponse d'une liste paginée :

```json
{"items": [], "total": 0, "page": 1, "page_size": 20, "pages": 0}
```

`total` est le nombre d'éléments après filtres, `pages` le nombre de pages. Un `page_size` supérieur à 100 est **ramené à 100, et signalé** : la réponse donne la taille appliquée (`page_size`) et porte l'en-tête `X-Page-Size-Adjusted: 100`. L'appelant reçoit des données et sait combien de pages demander ensuite. *Alternative écartée* : refuser la demande (`422`), plus strict mais sans donnée pour l'appelant ; ramener à 100 en silence, qui lui ferait croire qu'il a tout (décision du développeur du 2 décembre 2026). Les listes de référentiels fixes (catégories, types, priorités, équipes, niveaux de contrat) ont au plus 12 éléments par construction : elles ne sont pas paginées.

### Validation des paramètres

- Les valeurs de listes fixes sont vérifiées : statut, nature, catégorie, type, priorité et équipe (issues de `config/taxonomy.yaml`), regroupement des statistiques. Une valeur inconnue répond **422**.
- Les dates doivent être valides ; `date_from` ne peut pas dépasser `date_to`.
- **Période des statistiques bornée** : 1 100 jours au plus par défaut (environ trois ans, la profondeur de l'historique), réglable par la variable `STATS_MAX_PERIOD_DAYS` (entre 31 et 3 660 jours). Sans paramètres, la période est les 365 derniers jours. Cette borne protège la base (OWASP API4) : plus la période est longue, plus la requête lit de tickets. Elle est sans lien avec les durées de conservation du RGPD : la purge efface les identités et les textes originaux, jamais les tickets, donc les statistiques restent complètes. Elle sera relevée quand l'historique dépassera trois ans, après mesure (décision du développeur du 2 décembre 2026).
- Les identifiants numériques sont des entiers positifs.
- Une erreur `422` donne le champ et le motif, jamais la valeur reçue.

### Codes de réponse communs

| Code | Sens |
|---|---|
| 200 | Succès |
| 401 | Jeton absent, invalide ou expiré |
| 403 | Rôle insuffisant pour cette route |
| 404 | Objet inexistant **ou** appartenant à une autre entreprise que celle du compte client |
| 422 | Paramètre invalide |
| 503 | Service indisponible (clé de déchiffrement non configurée, pour l'identité seulement) |

Corps d'une erreur : `{"detail": "texte"}`.

### Ce qu'aucune réponse ne contient (OWASP API3)

Chaque réponse est décrite par un modèle Pydantic qui liste les champs autorisés. Ne sortent jamais : le haché d'un mot de passe, le **pseudonyme** d'un demandeur, un nom d'hôte pseudonymisé, une valeur chiffrée, le contenu original des événements (`evenement_original`), les jetons de session, la clé de corrélation des alertes. Les textes (`objet`, `contenu`) sont ceux **déjà masqués** à l'import (balises `[NAME]`, `[SECRET]`…).

## Tickets

| Méthode et chemin | Rôles | Réponse |
|---|---|---|
| `GET /api/v1/tickets` | Tous (client limité à son entreprise) | Liste paginée de tickets |
| `GET /api/v1/tickets/{id_ticket}` | Tous (404 hors de l'entreprise du client) | Détail : ticket, 100 premiers événements, produits cités |
| `GET /api/v1/tickets/{id_ticket}/evenements` | Tous (404 hors de l'entreprise du client) | Liste paginée des événements |

### `GET /tickets`

Filtres (tous facultatifs, combinés par ET) :

| Paramètre | Type | Effet |
|---|---|---|
| `statut` | `nouveau`, `en_cours`, `en_attente`, `resolu`, `clos` | Statut du ticket |
| `categorie` | code de catégorie de la taxonomie | `code_categorie` |
| `type` | code de type de la taxonomie | `code_type` |
| `priorite` | `P1` à `P4` | `code_priorite` |
| `equipe` | code d'équipe de la taxonomie | `code_equipe` |
| `nature` | `ticket` ou `alerte` | `nature` |
| `id_client` | entier | Entreprise. Pour un compte client, seule sa propre entreprise est acceptée (**404** pour une autre) |
| `date_from`, `date_to` | date | `date_ouverture` du jour `date_from` au jour `date_to` inclus |
| `page`, `page_size` | entiers | Pagination |

Tri fixe : du plus récent au plus ancien (`date_ouverture` décroissante, puis `id_ticket` décroissant, pour un ordre stable d'une page à l'autre).

Champs de chaque ticket : `id_ticket`, `reference_origine`, `nature`, `canal`, `objet`, `statut`, `date_ouverture`, `date_resolution`, `date_cloture`, `echeance`, `id_client`, `code_categorie`, `code_type`, `code_priorite`, `code_equipe`.

### `GET /tickets/{id_ticket}`

Les champs du ticket, plus :

| Champ | Contenu |
|---|---|
| `id_demandeur` | Identifiant interne du demandeur (jamais son pseudonyme). **Absent (`null`) pour un compte client** |
| `nombre_evenements` | Nombre total d'événements visibles par l'appelant |
| `evenements` | Les **100 premiers** événements, du plus ancien au plus récent ; les suivants sont dans `/evenements` |
| `produits` | Produits cités : `code_produit`, `libelle`, `version_citee` |

Champs d'un événement : `id_evenement`, `nature` (`message_client`, `reponse_technicien`, `note`, `alerte`), `date`, `contenu` (texte masqué), `outil_supervision`, `gravite_origine`, `etat_alerte`.

Réponses : 200, 401, 404 (ticket inexistant ou d'une autre entreprise, **même message**), 422 (identifiant non numérique).

### `GET /tickets/{id_ticket}/evenements`

Paramètres : `page`, `page_size`. Tri : du plus ancien au plus récent. Mêmes champs d'événement et mêmes règles d'accès que le détail. Réponses : 200, 401, 404, 422.

## Clients

| Méthode et chemin | Rôles | Réponse |
|---|---|---|
| `GET /api/v1/clients` | Tous (un compte client ne reçoit que **son** entreprise) | Liste paginée |
| `GET /api/v1/clients/{id_client}` | Tous (404 pour une autre entreprise) | Détail |

Filtres de la liste : `actif` (booléen), `code_contrat` (`essential`, `standard`, `premium`), `page`, `page_size`. Tri par raison sociale.

Champs : `id_client`, `raison_sociale`, `secteur`, `date_souscription`, `actif`, `code_contrat`. Le détail ajoute `contrat` (libellé du niveau et plage de couverture).

## Référentiels

Données non personnelles, communes à toutes les entreprises (taxonomie, contrats, sources publiques). **Tous les rôles** les lisent, y compris un compte client : ces listes lui servent à comprendre les codes de ses propres tickets.

| Méthode et chemin | Réponse | Paginée |
|---|---|---|
| `GET /api/v1/referentiels/categories` | `code`, `libelle`, `description` | Non (12 au plus) |
| `GET /api/v1/referentiels/types` | `code`, `libelle` | Non (3) |
| `GET /api/v1/referentiels/priorites` | `code`, `libelle`, `rang` (1 = la plus urgente) | Non (4) |
| `GET /api/v1/referentiels/equipes` | `code`, `libelle` | Non (6) |
| `GET /api/v1/referentiels/contrats` | Niveaux de contrat : `code`, `libelle`, `plage_couverture`, `sla` (délai de résolution garanti en heures, par priorité) | Non (3) |
| `GET /api/v1/referentiels/produits` | `code`, `libelle`, `famille` ; filtre `famille` | Oui |
| `GET /api/v1/referentiels/produits/{code}/versions` | `version`, `libelle`, `date_sortie`, `fin_support_actif`, `fin_support_securite`, `lts` ; **404** si le produit n'existe pas | Oui |
| `GET /api/v1/referentiels/avis-securite` | Avis du CERT-FR : `reference`, `titre`, `date_publication`, `url` ; filtres `date_from`, `date_to`, `produit` (code produit concerné) | Oui |
| `GET /api/v1/referentiels/avis-securite/{reference}` | L'avis complet : `resume`, `cves` (identifiants), `versions` concernées (`code_produit`, `version`) ; **404** si inconnu | Non |
| `GET /api/v1/referentiels/problemes-connus` | Problèmes connus de Windows : `id_probleme`, `titre`, `statut`, `date_publication`, `url` ; filtres `statut`, `date_from`, `date_to` | Oui |
| `GET /api/v1/referentiels/problemes-connus/{id_probleme}` | Le problème complet : `kb_origine`, `kb_correctif`, `versions` concernées ; **404** si inconnu | Non |

Tri : par code ou référence ; les avis et problèmes, du plus récent au plus ancien. Réponses : 200, 401, 404 (détails), 422.

## Statistiques

Calculées **dans la base** par des agrégats SQL (`GROUP BY`, `count`, `avg`), jamais en chargeant les tickets en mémoire. Les requêtes, leurs index et leurs plans d'exécution sont dans [Requêtes et performances](requetes.md).

| Méthode et chemin | Rôles | Réponse |
|---|---|---|
| `GET /api/v1/statistiques/volumes` | Tous (un compte client : son entreprise) | Nombre de tickets par regroupement |
| `GET /api/v1/statistiques/delais-resolution` | Tous (idem) | Délai moyen de résolution, en heures |
| `GET /api/v1/statistiques/sla` | Tous (idem) | Respect de l'échéance (SLA) |

Paramètres communs : `date_from`, `date_to` (sur `date_ouverture`, période bornée, voir plus haut) et `id_client` (un compte client qui en donne un autre que le sien reçoit **404**).

- **`/volumes`** : `group_by` obligatoire parmi `mois`, `categorie`, `priorite`, `client`. Réponse : `items` de `{cle, libelle, nombre}`, plus `total` (somme des nombres). Le regroupement par client est limité aux 100 premiers (les plus gros volumes).
- **`/delais-resolution`** : `group_by` facultatif (`priorite` ou `categorie`, sinon un seul résultat global). Éléments : `{cle, libelle, nombre_tickets, delai_moyen_heures}`. Seuls les tickets **résolus** comptent (durée entre `date_ouverture` et `date_resolution`).
- **`/sla`** : un élément par priorité : `{code_priorite, nombre_tickets, respectes, taux_respect}`. Un ticket résolu **respecte** son SLA si `date_resolution` ≤ `echeance`. Les tickets sans échéance (alertes) ou non résolus ne sont pas comptés.

Réponses : 200, 401, 404 (`id_client` d'une autre entreprise pour un compte client), 422 (période trop longue, regroupement inconnu).

## Identité d'un demandeur

| Méthode et chemin | Rôles | Réponse |
|---|---|---|
| `GET /api/v1/demandeurs/{id_demandeur}/identite` | **`responsable` et `administrateur` seulement** | `nom`, `prenom`, `courriel`, `telephone` en clair |

L'identité est stockée **chiffrée** (AES-GCM, clé hors de la base). L'API la déchiffre à la demande avec la clé de l'environnement (`DB_ENCRYPTION_KEY`).

- **Journal des accès** : chaque lecture réussie ajoute une ligne à `journal_acces_identite` (qui, quand, quel demandeur ; **jamais la valeur lue**). L'écriture du journal et la lecture sont validées ensemble : pas de lecture sans trace.
- Réponses : 200, 401, 403 (technicien ou client), 404 (demandeur inconnu ou identité déjà purgée), 503 (clé de déchiffrement absente de la configuration).
- Les identités sont fictives en développement ; en production, ce sont des données personnelles : voir le [registre des traitements](../rgpd/registre-traitements.md).

## Administration des comptes

Partie API de l'[US-14](../specifications/user-stories.md#us-14-administration-des-comptes) (Issue #114). Toutes ces routes sont réservées au rôle **`administrateur`** : `401` sans jeton valide, `403` pour un `client`, un `technicien` ou un `responsable`.

| Méthode et chemin | Effet | Réponses |
|---|---|---|
| `GET /api/v1/admin/utilisateurs` | Liste paginée des comptes, par identifiant | 200, 401, 403, 422 |
| `GET /api/v1/admin/utilisateurs/{id}` | Détail d'un compte | 200, 401, 403, 404, 422 |
| `POST /api/v1/admin/utilisateurs` | Créer un compte avec un mot de passe provisoire | 201, 401, 403, 409, 422 |
| `PATCH /api/v1/admin/utilisateurs/{id}` | Modifier `nom_affiche`, `role`, `code_equipe` ou `id_client` | 200, 401, 403, 404, 409, 422 |
| `POST /api/v1/admin/utilisateurs/{id}/desactivation` | Désactiver le compte et révoquer ses sessions | 200, 401, 403, 404, 409, 422 |

Et, pour tous les rôles : `POST /api/v1/auth/mot-de-passe` (`mot_de_passe_actuel`, `nouveau_mot_de_passe` de 12 à 256 caractères) : 204, 401, 422, 429.

**Champs d'un compte renvoyés** : `id_utilisateur`, `courriel_pro`, `nom_affiche`, `role`, `actif`, `doit_changer_mot_de_passe`, `date_desactivation`, `derniere_connexion`, `id_client`, `code_equipe`. Jamais le haché. La réponse de création ajoute `mot_de_passe_provisoire`, **une seule fois**.

**Règles** :

- `id_client` est obligatoire pour le rôle `client` et interdit sinon ; `code_equipe` n'est permis qu'à un `technicien`. Une combinaison invalide, une entreprise ou une équipe inconnue répondent `422` avec la raison.
- `PATCH` ne change que les champs envoyés. **Tout autre champ est refusé** (`422`), y compris `actif`, `courriel_pro` et `id_utilisateur`. En quittant le rôle `client` ou `technicien`, envoyer `id_client` ou `code_equipe` à `null`.
- Un courriel déjà utilisé, quelle que soit sa casse, répond `409`.
- Le **dernier administrateur actif** ne peut ni se désactiver ni perdre son rôle (`409`).
- Un compte anonymisé par la purge ne peut plus être modifié (`409`) : lui redonner un nom y remettrait une donnée personnelle.
- La désactivation est rejouable : la date de désactivation, point de départ de la purge, ne change pas.
- Un changement de rôle ou d'entreprise s'applique dès la requête suivante, même avec un jeton déjà émis.

**Pas de `DELETE`** : un compte ne se supprime pas. Il se désactive, puis la [purge RGPD](../donnees/modele-donnees.md#purge-rgpd) l'anonymise un an après. Le supprimer casserait la trace de ses décisions et de ses actions, que les clés étrangères protègent.

**Journal d'administration** : chaque création, modification, désactivation et changement de mot de passe ajoute une ligne à `journal_administration` (quand, `id_auteur`, `id_compte`, action, **noms** des champs), dans la même transaction que le changement. Aucune valeur n'y est écrite : ni courriel ni mot de passe. Une ligne est supprimée après 1 an, comme celles du journal des accès aux identités. Ce journal se lit par l'[accès direct](acces-base.md) ; aucune route ne l'expose. Les comptes créés par les scripts sur le serveur n'y figurent pas.

## Exemples

Se connecter puis lire les tickets urgents d'une entreprise (les mots de passe viennent de `scripts/create_demo_users.py`) :

```text
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/token -d "username=technicien@demo.msp.example" -d "password=<mot de passe>"
curl -s -H "Authorization: Bearer <jeton>" "http://127.0.0.1:8000/api/v1/tickets?priorite=P1&statut=en_cours&page_size=10"
curl -s -H "Authorization: Bearer <jeton>" "http://127.0.0.1:8000/api/v1/statistiques/volumes?group_by=mois&date_from=2026-01-01&date_to=2026-06-30"
```

## Correspondance avec les critères

| Exigence (C5) | Où la voir |
|---|---|
| Spécifications des moyens d'accès : API REST et accès direct | Cette page et [Accès direct à la base](acces-base.md) |
| Requêtes conformes aux spécifications | Tests `tests/test_api_data.py` : un test par ligne des tableaux ci-dessus |
| Autorisation au niveau objet | Règle « compte client » ; test de chaque route qui prend un identifiant |
| Toutes les données prévues récupérables | Quatre familles ci-dessus ; l'identité et les statistiques sous contrôle de rôle |
| Documentation OpenAPI de tous les endpoints | [openapi.json](openapi.json), page `/docs` de l'API |
