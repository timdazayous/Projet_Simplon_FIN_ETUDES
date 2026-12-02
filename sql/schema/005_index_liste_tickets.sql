-- 005_index_liste_tickets.sql : index pour la liste des tickets de l'API (Issue #87).
--
-- Joué une seule fois par scripts/init_database.py, sous le rôle triage_owner, dans une
-- transaction. Mesures avant et après : docs/api/requetes.md.
--
-- La liste de l'API trie toujours par « date d'ouverture décroissante, puis identifiant
-- décroissant » et ne garde qu'une page. Sans index sur cet ordre, PostgreSQL lit tous les tickets
-- pour trouver les 20 plus récents. Avec un index dans le même ordre, il lit 20 entrées.
--
-- Un index ordinaire (sans CONCURRENTLY) verrouille les écritures sur `ticket` pendant sa
-- construction : quelques secondes pour 400 000 tickets, acceptable ici (aucune écriture
-- concurrente : l'import et l'API sont arrêtés pendant les migrations). Sur une base en service
-- continu, on utiliserait CREATE INDEX CONCURRENTLY, qui ne peut pas s'exécuter dans une
-- transaction et sortirait donc du schéma « une migration = une transaction ».

-- Toute la file, et les filtres par période
CREATE INDEX idx_ticket_ouverture ON ticket (date_ouverture DESC, id_ticket DESC);

-- Compte client : tickets d'une entreprise, du plus récent au plus ancien. Cet index commence par
-- id_client : il couvre aussi la clé étrangère (jointures, contrôle des suppressions) et rend
-- l'ancien index sur id_client seul redondant.
CREATE INDEX idx_ticket_client_ouverture
    ON ticket (id_client, date_ouverture DESC, id_ticket DESC);
DROP INDEX idx_ticket_client;
