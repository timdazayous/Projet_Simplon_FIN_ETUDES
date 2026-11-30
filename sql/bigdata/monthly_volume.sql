-- Volume mensuel par categorie et par type (Issue #63, competence C2).
-- Besoin du tri : suivre la charge par categorie pour dimensionner les equipes et
-- reperer une categorie qui derive.
-- Parametres : :first_month, :last_month (AAAA-MM).
-- Colonnes lues : month (nom du dossier, aucune lecture de fichier), category, type.
-- Filtre sur la colonne de partition `month` : seuls les dossiers de la periode sont lus.
SELECT month, category, type, COUNT(*) AS tickets
FROM tickets
WHERE month BETWEEN :first_month AND :last_month
GROUP BY month, category, type
ORDER BY month, category, type
