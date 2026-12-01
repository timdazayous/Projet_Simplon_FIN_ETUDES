# Requêtes SQL de l'API et performances

Cette page documente les **requêtes que l'API envoie à PostgreSQL**, les **index** qu'elles utilisent et les **plans d'exécution** mesurés (Issue #87, compétence C5). Elle répond à la partie « requêtes SQL documentées, avec choix et optimisations » du bloc E1. Les requêtes de **l'historique big data** (Spark SQL) sont documentées à part dans [la page big data](../donnees/bigdata.md).

## Avertissement sur les mesures

Les mesures ci-dessous viennent d'un **jeu fictif de 500 000 tickets** fabriqué par `sql/api/jeu_fictif_mesures.sql` (`generate_series` et `random()`, graine fixe) dans un **conteneur PostgreSQL 18.6 jetable**, sur le poste de développement. Ce ne sont **pas** les données réelles du poste, auxquelles les mesures n'ont jamais touché. 500 000 est l'ordre de grandeur de l'historique visé (voir [l'historique big data](../donnees/bigdata.md)). Les durées sont celles de `EXPLAIN (ANALYZE)` côté serveur, en millisecondes, **cache chaud** (troisième passage). Le poste sert à d'autres tâches pendant les mesures : une même requête varie jusqu'à un facteur deux d'une série à l'autre ; seuls les **ordres de grandeur** comptent.

## Principes

1. **Une requête SQL par besoin**, paramétrée par SQLAlchemy : aucune valeur n'est collée dans le texte SQL (pas d'injection).
2. **Le filtre sur l'entreprise est dans la requête** (`WHERE id_client = …`), pas appliqué après coup en Python : un compte client ne fait jamais sortir les données d'une autre entreprise de la base.
3. **La pagination est faite par la base** (`LIMIT` et `OFFSET`) : l'API ne charge jamais plus d'une page.
4. **Les statistiques sont des agrégats SQL** (`GROUP BY`, `count`, `avg`) : l'API ne reçoit que quelques lignes, jamais les tickets.

## Les requêtes

### Liste des tickets

```sql
-- page (les filtres présents s'ajoutent au WHERE, combinés par AND)
SELECT ticket.id_ticket, ticket.reference_origine, ... , ticket.code_equipe
FROM ticket
WHERE ticket.id_client = :entreprise_du_compte      -- seulement pour un compte client
  AND ticket.code_priorite = :priorite              -- filtre facultatif
ORDER BY ticket.date_ouverture DESC, ticket.id_ticket DESC
LIMIT :page_size OFFSET :decalage;

-- total (même filtres, sans tri ni limite)
SELECT count(*) FROM (SELECT ... FROM ticket WHERE ...) AS filtres;
```

- **Tri fixe** sur `date_ouverture` puis `id_ticket` : le second critère rend l'ordre **stable** (deux tickets ouverts à la même seconde ne changent pas de page d'un appel à l'autre).
- **Index utilisés** (migration `005_index_liste_tickets.sql`) : `idx_ticket_ouverture (date_ouverture DESC, id_ticket DESC)` pour toute la file, `idx_ticket_client_ouverture (id_client, date_ouverture DESC, id_ticket DESC)` pour un compte client. Dans les deux cas PostgreSQL lit les 20 premières entrées de l'index **déjà dans l'ordre demandé**, sans trier.
- **Alternative écartée pour la pagination** : la pagination par curseur (« après ce ticket »), plus rapide pour les pages lointaines, mais qui interdit « aller à la page 40 » et complique le front. Le `OFFSET` est borné (`page` ≤ 10 000, `page_size` ≤ 100) pour limiter son coût.
- **Alternative écartée pour le total** : ne pas le calculer (« page suivante ? » seulement). Le front a besoin du nombre de pages, et le `count(*)` coûte 1 à 30 ms ici (voir les mesures).

### Détail d'un ticket

Quatre petites requêtes, toutes sur clé primaire ou sur clé étrangère indexée : le ticket (`WHERE id_ticket = :id [AND id_client = :entreprise]`), les 100 premiers événements (`idx_evenement_ticket`), les produits cités (`ticket_produit`, index unique commençant par `id_ticket`), le nombre d'événements. Moins de 0,1 ms chacune.

### Statistiques

```sql
-- volumes par catégorie : on COMPTE d'abord, on joint les libellés ensuite
SELECT anon_1.cle, categorie.libelle, anon_1.nombre
FROM (SELECT coalesce(ticket.code_categorie, 'non_classe') AS cle, count(*) AS nombre
      FROM ticket
      WHERE ticket.date_ouverture >= :debut AND ticket.date_ouverture < :fin
        AND ticket.id_client = :entreprise_du_compte   -- seulement pour un compte client
      GROUP BY coalesce(ticket.code_categorie, 'non_classe')) AS anon_1
LEFT JOIN categorie ON categorie.code = anon_1.cle
ORDER BY anon_1.cle;

-- respect des SLA : un ticket résolu respecte son échéance s'il est résolu avant
SELECT code_priorite, count(*) AS nombre,
       count(*) FILTER (WHERE date_resolution <= echeance) AS respectes
FROM ticket
WHERE date_resolution IS NOT NULL AND echeance IS NOT NULL
  AND date_ouverture >= :debut AND date_ouverture < :fin
GROUP BY code_priorite;

-- délai moyen de résolution (en heures), global ou par priorité ou catégorie
SELECT code_priorite, count(*),
       avg(extract(epoch FROM date_resolution - date_ouverture)) / 3600
FROM ticket
WHERE date_resolution IS NOT NULL AND date_ouverture >= :debut AND date_ouverture < :fin
GROUP BY code_priorite;
```

Le regroupement par mois utilise `to_char(timezone('UTC', date_ouverture), 'YYYY-MM')` : les mois sont ceux de l'heure UTC, quel que soit le fuseau de la session (la base stocke en UTC).

**Optimisation retenue : agréger avant de joindre.** La première version joignait `categorie` (ou `priorite`, `client`) à chaque ticket puis comptait : PostgreSQL triait alors des centaines de milliers de lignes jointes, parfois sur disque. Compter d'abord sur la seule table `ticket`, puis joindre les libellés aux quelques lignes obtenues, supprime ce tri.

**Alternative écartée : une table de statistiques précalculées** (vue matérialisée). Rapide mais à rafraîchir, donc des chiffres périmés ; inutile tant que 500 000 tickets s'agrègent en une fraction de seconde. À reconsidérer si le volume était multiplié par dix.

### Autres requêtes

Les référentiels sont de simples `SELECT` sur des tables de 3 à quelques centaines de lignes, avec `ORDER BY` sur la clé primaire. Les avis de sécurité se filtrent par produit avec un `IN (SELECT ...)` sur `avis_version` et `version_produit` (clés étrangères indexées). L'identité d'un demandeur est lue par clé primaire (`identite_demandeur`, `demandeur`) puis déchiffrée dans l'application.

## Mesures avant et après

« **Avant** » : index de la migration 001 seulement, et statistiques qui joignaient les libellés avant de compter. « **Après** » : migration 005 et statistiques réécrites. Durée d'exécution côté serveur (ms), 500 000 tickets fictifs.

| Requête | Avant | Après | Ce qui change |
|---|---|---|---|
| Liste, première page, sans filtre | 136 | **0,02** | Lecture de 20 entrées d'index au lieu de lire et trier tous les tickets |
| Liste, total, sans filtre | 103 | 28 | Balayage d'index seul (parallèle) au lieu d'un balayage de table |
| Liste, un mois, page | 81 | **0,04** | Index de tri |
| Liste, un mois, total | 75 | 1,7 | Parcours d'une plage d'index |
| Liste, compte client, page | 15 | **0,05** | Index `(id_client, date_ouverture…)` |
| Liste, priorité P1 et en cours, page | 28 | 0,09 | Index de tri |
| Liste, priorité P1 et en cours, total | 46 | 22 | Peu de gain : il faut compter environ 12 000 lignes quel que soit l'index |
| Détail d'un ticket (4 requêtes) | < 0,1 | < 0,1 | Déjà sur clés indexées |
| Volumes par mois, 365 jours | 160 | 109 | Parcours d'index seul, tri de 166 000 lignes restant |
| Volumes par catégorie, 3 ans | **1 108** | **82** | Compter avant de joindre |
| Volumes par client, 3 ans | 559 | 113 | Compter avant de joindre |
| Délai de résolution par priorité, 365 jours | 224 | 55 | Compter avant de joindre |
| Respect des SLA, 365 jours | 320 | 48 | Compter avant de joindre |
| Respect des SLA, compte client | 31 | 3 | Index client et compter avant de joindre |

Taille des index sur 500 000 tickets : `idx_ticket_ouverture` 15 Mo, `idx_ticket_client_ouverture` 19 Mo. Construction des deux index (migration 005) : moins d'une seconde.

**Ce que les index ne font pas.** Une statistique sur trois ans lit forcément tous les tickets de la période : environ 80 à 110 ms ici, quelle que soit la requête. Il n'y a pas d'index qui évite de lire ce qu'il faut compter. Le plafond de 1 100 jours par requête borne ce coût.

**Coût en écriture, mesuré.** Chaque index ajouté ralentit les insertions. La migration en ajoute deux et en supprime un (`idx_ticket_client`, devenu redondant : l'index composite commence par `id_client` et couvre la clé étrangère). Insertion de 100 000 tickets dans la base de 500 000 (deux essais chacun) : 2,3 s avec les nouveaux index, 2,1 s avec l'ancien, soit environ **8 % de plus**. La file de tickets entrants (quelques centaines par jour) n'est pas concernée ; seul l'import en masse le ressent un peu.

### Plans d'exécution

Liste, première page, **avant** (balayage de toute la table, puis tri partiel) :

```text
Limit (actual time=51.425..58.001 rows=20)
  ->  Gather Merge
        ->  Sort  Sort Key: date_ouverture DESC, id_ticket DESC
              Sort Method: top-N heapsort  Memory: 33kB
              ->  Parallel Seq Scan on ticket (rows=166666 loops=3)
Execution Time: 58.055 ms
```

Liste, première page, **après** (20 entrées d'index, aucun tri) :

```text
Limit (actual time=0.009..0.052 rows=20)
  ->  Index Scan using idx_ticket_ouverture on ticket (actual time=0.008..0.050 rows=20)
Execution Time: 0.062 ms
```

Liste d'un compte client, **après** :

```text
Limit (actual time=0.008..0.018 rows=20)
  ->  Index Scan using idx_ticket_client_ouverture on ticket (actual time=0.008..0.016 rows=20)
Execution Time: 0.026 ms
```

Volumes par catégorie, **après** (comptage par table de hachage, puis jointure sur 12 lignes) :

```text
Finalize GroupAggregate
  ->  Gather Merge
        ->  Sort  Sort Key: COALESCE(ticket.code_categorie, 'non_classe')
              ->  Partial HashAggregate
                    ->  Parallel Seq Scan on ticket (rows=166666 loops=3)
  ->  Index Scan using categorie_pkey on categorie
Execution Time: 81.8 ms
```

Volumes par catégorie, **avant** : le tri portait sur 500 000 lignes jointes (`Sort Method: external merge  Disk: 7920kB`), d'où les 1 108 ms.

## Reproduire les mesures

À faire sur un **conteneur jetable**, jamais sur le conteneur `triage-postgres` qui porte les vraies données :

```text
docker run -d --rm --name triage-pg-mesures -e POSTGRES_PASSWORD=test -p 127.0.0.1:5548:5432 postgres:18.6
```

1. Créer une base vide et y jouer les migrations et la taxonomie. Le plus simple : reprendre les fixtures de `tests/conftest.py` (fonctions `initialize` de `src/db/schema.py` et `load_reference_data` de `src/db/taxonomy_loader.py`) dans un court script Python qui se connecte au port 5548.
2. Charger le jeu fictif : `psql -h 127.0.0.1 -p 5548 -U postgres -d mesures -f sql/api/jeu_fictif_mesures.sql` (environ 40 secondes). Le script **refuse de s'exécuter** si la base contient déjà des tickets ou des clients.
3. Mesurer : `EXPLAIN (ANALYZE, BUFFERS)` devant la requête voulue (les requêtes ci-dessus avec des valeurs à la place des paramètres). Répéter trois fois et garder la dernière.
4. Arrêter le conteneur : `docker stop triage-pg-mesures`.

## Tests

`tests/test_api_data.py` vérifie sur un petit jeu aux chiffres connus que chaque statistique donne le résultat attendu à la main (volumes par mois, catégorie, priorité, client ; délais ; SLA), qu'un compte client n'agrège que son entreprise, et qu'un appel de statistiques n'émet qu'**une requête d'agrégation** sur `ticket` (`GROUP BY` et `count`, aucun ticket lu). `tests/test_database.py` vérifie la présence des index de la migration 005, et `tests/test_migrations.py` rejoue la migration sur une base neuve et sur une base existante remplie.
