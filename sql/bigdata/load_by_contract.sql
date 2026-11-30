-- Charge de tickets par niveau de contrat (Issue #63, competence C2) : requete AVEC JOINTURE.
-- Besoin du tri : verifier que les contrats premium ne generent pas une charge hors
-- proportion (tickets par poste) avant de fixer des regles de priorite par contrat.
-- Parametres : :first_month, :last_month (AAAA-MM).
-- Jointure interne sur client_id vers la petite table de reference `clients` (60 lignes) :
--   chaque ticket a un client, chaque client existe dans la table. L'indice BROADCAST envoie
--   la petite table a chaque tache : pas de melange (shuffle) des 500 000 tickets.
-- On agrege d'abord par client (CTE), puis on joint : 60 lignes a joindre au lieu de 500 000.
WITH per_client AS (
    SELECT client_id, COUNT(*) AS tickets
    FROM tickets
    WHERE month BETWEEN :first_month AND :last_month
    GROUP BY client_id
)
SELECT /*+ BROADCAST(c) */
    c.contract,
    COUNT(*) AS clients,
    SUM(p.tickets) AS tickets,
    CAST(ROUND(SUM(p.tickets) / SUM(c.seats), 2) AS DOUBLE) AS tickets_per_seat
FROM per_client AS p
JOIN clients AS c ON c.client_id = p.client_id
GROUP BY c.contract
ORDER BY c.contract
