-- 007_journal_administration.sql : administration des comptes par l'API (Issue #114).
--
-- Joué une seule fois par scripts/init_database.py, sous le rôle triage_owner, dans une
-- transaction. Les droits de la nouvelle table sont posés par 002_grants.sql, rejoué ensuite.

-- ============================================================================ 1. Mot de passe provisoire
-- Un compte créé par l'API reçoit un mot de passe provisoire : tant qu'il n'est pas changé, il
-- n'ouvre rien d'autre. Les comptes déjà en base prennent la valeur FALSE : rien ne change pour eux.

ALTER TABLE utilisateur ADD COLUMN doit_changer_mot_de_passe BOOLEAN NOT NULL DEFAULT FALSE;

-- ============================================================================ 2. Journal d'administration
-- Qui a créé, modifié ou désactivé quel compte, quand, et quels champs. Seuls des NOMS de champs
-- sont écrits, jamais leur valeur : la contrainte CHECK interdit tout autre texte, donc ni
-- courriel ni mot de passe ne peuvent s'y trouver.

CREATE TABLE journal_administration (
    id_action  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    date       TIMESTAMPTZ NOT NULL DEFAULT now(),
    action     TEXT NOT NULL CHECK (
        action IN ('creation', 'modification', 'desactivation', 'changement_mot_de_passe')
    ),
    champs     TEXT[] NOT NULL CHECK (
        champs <@ ARRAY['courriel_pro', 'nom_affiche', 'role', 'id_client', 'code_equipe',
                        'actif', 'mot_de_passe']::TEXT[]
    ),
    id_auteur  BIGINT NOT NULL REFERENCES utilisateur (id_utilisateur) ON DELETE RESTRICT,
    id_compte  BIGINT NOT NULL REFERENCES utilisateur (id_utilisateur) ON DELETE RESTRICT
);
CREATE INDEX idx_admin_auteur ON journal_administration (id_auteur);
CREATE INDEX idx_admin_compte ON journal_administration (id_compte);
-- La purge supprime les lignes de plus d'un an
CREATE INDEX idx_admin_date ON journal_administration (date);
