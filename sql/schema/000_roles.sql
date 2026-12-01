-- 000_roles.sql : rôles PostgreSQL du projet (modèle : docs/donnees/modele-donnees.md, « MPD »).
--
-- Exécuté par scripts/init_database.py avec le compte administrateur du conteneur, AVANT 001_init.sql.
-- Les mots de passe ne sont JAMAIS dans ce fichier : le script Python les pose ensuite avec
-- ALTER ROLE, à partir des variables d'environnement (voir .env.example).
--
-- Trois rôles, par moindre privilège :
--   triage_owner    propriétaire de la base et des tables (crée le schéma, jamais utilisé par l'application)
--   triage_app      lecture et écriture (API, scripts de chargement et de purge)
--   triage_readonly lecture seule, SANS accès aux tables de données personnelles (voir 002_grants.sql)
--
-- Rejouable : un rôle déjà présent n'est pas recréé.

DO $$
DECLARE
    nom_role TEXT;
BEGIN
    FOREACH nom_role IN ARRAY ARRAY['triage_owner', 'triage_app', 'triage_readonly'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = nom_role) THEN
            -- Ni superutilisateur, ni création de base ou de rôle : droits minimaux
            EXECUTE format(
                'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT',
                nom_role
            );
        END IF;
    END LOOP;
END
$$;

-- Le propriétaire de la base peut créer des objets dans le schéma public (PostgreSQL 15 et plus :
-- ce droit n'est plus donné à tout le monde).
DO $$
BEGIN
    EXECUTE format('ALTER DATABASE %I OWNER TO triage_owner', current_database());
    -- Seuls les trois rôles du projet peuvent se connecter (le groupe PUBLIC est écarté)
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO triage_app, triage_readonly', current_database()
    );
END
$$;
