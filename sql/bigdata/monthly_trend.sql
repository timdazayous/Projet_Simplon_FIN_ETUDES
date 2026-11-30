-- Evolution d'un mois a l'autre, par categorie (Issue #63, competence C2) : requete AVEC FENETRE.
-- Besoin du tri : reperer une categorie dont le volume bondit (incident de masse, campagne de
-- phishing) pour alerter l'encadrement.
-- Parametres : :first_month, :last_month (AAAA-MM).
-- On agrege d'abord par (categorie, mois), puis la fenetre LAG lit le mois precedent de la
--   meme categorie : elle ne porte que sur quelques centaines de lignes, pas sur les tickets.
-- Le premier mois de chaque categorie n'a pas de mois precedent : previous_month et
--   change_pct valent NULL (et non 0, qui serait une fausse information).
WITH monthly AS (
    SELECT category, month, COUNT(*) AS tickets
    FROM tickets
    WHERE month BETWEEN :first_month AND :last_month
    GROUP BY category, month
)
SELECT
    category,
    month,
    tickets,
    LAG(tickets) OVER w AS previous_month,
    CAST(ROUND(100.0 * (tickets - LAG(tickets) OVER w) / LAG(tickets) OVER w, 1) AS DOUBLE)
        AS change_pct
FROM monthly
WINDOW w AS (PARTITION BY category ORDER BY month)
ORDER BY category, month
