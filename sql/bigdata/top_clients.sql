-- Les 10 clients les plus demandeurs sur une periode, avec la repartition des priorites
-- (Issue #63, competence C2).
-- Besoin du tri : identifier les clients qui pesent le plus sur la file et ceux dont la part
-- de P1 / P2 est anormalement haute.
-- Parametres : :first_month, :last_month (elagage), :since, :until (periode exacte, UTC).
-- Colonnes lues : client_id, priority, created_at (3 colonnes sur 13).
-- Repartition en colonnes par SUM(CASE ...) : une seule passe, contrairement a 4 requetes
-- COUNT filtrees. Ordre secondaire sur client_id : resultat deterministe en cas d'egalite.
SELECT
    client_id,
    COUNT(*) AS tickets,
    SUM(CASE WHEN priority = 'P1' THEN 1 ELSE 0 END) AS p1,
    SUM(CASE WHEN priority = 'P2' THEN 1 ELSE 0 END) AS p2,
    SUM(CASE WHEN priority = 'P3' THEN 1 ELSE 0 END) AS p3,
    SUM(CASE WHEN priority = 'P4' THEN 1 ELSE 0 END) AS p4
FROM tickets
WHERE month BETWEEN :first_month AND :last_month
  AND created_at >= CAST(:since AS TIMESTAMP)
  AND created_at <  CAST(:until AS TIMESTAMP)
GROUP BY client_id
ORDER BY tickets DESC, client_id
LIMIT 10
