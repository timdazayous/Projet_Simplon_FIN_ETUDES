-- Extraction de l'historique au schema commun (Issue #62, competence C1).
-- Parametres (marqueurs nommes de Spark, jamais concatenes) :
--   :first_month, :last_month  bornes AAAA-MM du filtre de partition (elagage)
--   :since, :until             bornes exactes sur created_at (since inclus, until exclu, UTC)
--
-- Choix : le filtre sur `month` ne lit que les dossiers utiles (elagage des partitions) ;
--   le filtre sur created_at affine a la seconde ; les colonnes sont listees une a une.
SELECT
    id,
    'bigdata'  AS source,
    id         AS origin_id,
    created_at,
    resolved_at,
    channel,
    subject,
    body,
    'fr'       AS language_source,
    category,
    type,
    priority,
    team,
    'generator' AS label_origin,
    client_id,
    status,
    month
FROM tickets
WHERE month BETWEEN :first_month AND :last_month
  AND created_at >= CAST(:since AS TIMESTAMP)
  AND created_at <  CAST(:until AS TIMESTAMP)
