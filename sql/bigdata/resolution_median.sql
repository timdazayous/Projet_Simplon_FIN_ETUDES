-- Delai de resolution median par equipe et par priorite (Issue #63, competence C2).
-- Besoin du tri : comparer les delais reels aux engagements (SLA) de chaque priorite et
-- reperer l'equipe qui deborde.
-- Parametres : :first_month, :last_month (AAAA-MM).
-- Colonnes lues : team, priority, created_at, resolved_at, month.
-- Condition : resolved_at IS NOT NULL, car un ticket encore ouvert n'a pas de delai ; il
--   est exclu du calcul (sinon la mediane serait faussee) mais pas des autres requetes.
-- Mediane approchee (percentile_approx, precision par defaut 10 000) : la mediane exacte
--   demande de trier toutes les valeurs d'un groupe ; l'approximation tient en memoire bornee.
SELECT
    team,
    priority,
    COUNT(*) AS resolved_tickets,
    ROUND(
        percentile_approx((unix_timestamp(resolved_at) - unix_timestamp(created_at)) / 3600.0, 0.5),
        2
    ) AS median_hours
FROM tickets
WHERE resolved_at IS NOT NULL
  AND month BETWEEN :first_month AND :last_month
GROUP BY team, priority
ORDER BY team, priority
