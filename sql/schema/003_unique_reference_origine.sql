-- 003_unique_reference_origine.sql : un ticket importé n'existe qu'une fois (Issue #84).
--
-- Joué une seule fois par scripts/init_database.py (suivi dans la table migration_jouee), sous le
-- rôle triage_owner, dans une transaction : une erreur n'en laisse aucune trace.
--
-- Avant la contrainte, on vérifie qu'aucun doublon n'existe. La requête de contrôle équivalente,
-- à lancer à la main avant la migration (docs/donnees/modele-donnees.md, « Migrations ») :
--     SELECT reference_origine, count(*) FROM ticket
--     WHERE reference_origine IS NOT NULL
--     GROUP BY reference_origine HAVING count(*) > 1;
--
-- Plusieurs valeurs vides (NULL) restent permises : un ticket saisi dans l'application n'a pas
-- de référence d'origine. C'est le comportement normal de UNIQUE en PostgreSQL.

DO $$
DECLARE
    nombre_doublons BIGINT;
BEGIN
    SELECT count(*) INTO nombre_doublons FROM (
        SELECT reference_origine FROM ticket
        WHERE reference_origine IS NOT NULL
        GROUP BY reference_origine HAVING count(*) > 1
    ) AS doublons;
    IF nombre_doublons > 0 THEN
        -- Seul le nombre est donné : jamais de valeur
        RAISE EXCEPTION 'migration 003 refusée : % référence(s) d''origine en double dans ticket',
            nombre_doublons;
    END IF;
END
$$;

ALTER TABLE ticket
    ADD CONSTRAINT ticket_reference_origine_key UNIQUE (reference_origine);
