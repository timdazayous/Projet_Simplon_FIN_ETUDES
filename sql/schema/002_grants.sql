-- 002_grants.sql : droits des rôles sur les tables créées par 001_init.sql.
--
-- Exécuté par scripts/init_database.py sous le rôle triage_owner, APRÈS 001_init.sql.
-- Rejouable : à relancer après chaque nouvelle migration qui ajoute des tables, car aucun
-- « droit par défaut » n'est posé (une nouvelle table ne doit jamais être lisible par erreur).

-- Les rôles de l'application n'ont que l'usage du schéma, pas le droit d'y créer quoi que ce soit
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO triage_app, triage_readonly;

-- triage_app : lecture et écriture partout (la purge supprime et anonymise)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO triage_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO triage_app;

-- triage_readonly : lecture de toutes les tables SAUF celles qui contiennent des données
-- personnelles chiffrées (RGPD : identite_demandeur et evenement_original) et la table des
-- jetons de rafraîchissement (sécurité : elle ne regarde que l'API).
-- La liste est construite à partir du catalogue pour ne rien oublier si une table s'ajoute.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM triage_readonly;
DO $$
DECLARE
    nom_table TEXT;
BEGIN
    FOR nom_table IN
        SELECT tablename FROM pg_tables
        WHERE schemaname = 'public'
          AND tablename NOT IN ('identite_demandeur', 'evenement_original', 'jeton_rafraichissement')
    LOOP
        EXECUTE format('GRANT SELECT ON public.%I TO triage_readonly', nom_table);
    END LOOP;
END
$$;

-- Durcissement : même en lecture seule, le haché du mot de passe des utilisateurs reste invisible.
-- On retire le droit sur la table entière, puis on le redonne colonne par colonne sauf celle-là.
REVOKE SELECT ON public.utilisateur FROM triage_readonly;
DO $$
DECLARE
    colonnes TEXT;
BEGIN
    SELECT string_agg(format('%I', column_name), ', ' ORDER BY ordinal_position)
    INTO colonnes
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'utilisateur'
      AND column_name <> 'mot_de_passe_hache';
    EXECUTE format('GRANT SELECT (%s) ON public.utilisateur TO triage_readonly', colonnes);
END
$$;
