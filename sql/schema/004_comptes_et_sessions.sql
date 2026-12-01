-- 004_comptes_et_sessions.sql : comptes client, jetons de rafraîchissement, journal des accès
-- aux identités (Issue #86, socle de l'API de données).
--
-- Joué une seule fois par scripts/init_database.py, sous le rôle triage_owner, dans une
-- transaction. Les droits des nouvelles tables sont posés par 002_grants.sql, rejoué ensuite.

-- ============================================================================ 1. Comptes client
-- Un compte « client » (comme le profil Self-Service de GLPI) est rattaché à son entreprise et ne
-- voit que ses tickets. id_client est donc obligatoire pour ce rôle et interdit pour les autres.

ALTER TABLE utilisateur DROP CONSTRAINT IF EXISTS utilisateur_role_check;
ALTER TABLE utilisateur ADD CONSTRAINT utilisateur_role_check
    CHECK (role IN ('client', 'technicien', 'responsable', 'administrateur'));

ALTER TABLE utilisateur
    ADD COLUMN id_client BIGINT REFERENCES client (id_client) ON DELETE RESTRICT;
CREATE INDEX idx_utilisateur_client ON utilisateur (id_client);

ALTER TABLE utilisateur ADD CONSTRAINT utilisateur_client_selon_role
    CHECK ((role = 'client') = (id_client IS NOT NULL));
-- Une équipe n'a de sens que pour un technicien
ALTER TABLE utilisateur ADD CONSTRAINT utilisateur_equipe_technicien
    CHECK (code_equipe IS NULL OR role = 'technicien');

-- ============================================================================ 2. Jetons de rafraîchissement
-- Un jeton = une ligne. Une « famille » regroupe les jetons d'une même session : chaque
-- rafraîchissement en émet un nouveau (rotation) et marque l'ancien comme utilisé. Présenter un
-- jeton déjà utilisé ou révoqué prouve qu'il a fuité : toute la famille est alors révoquée.
-- On ne stocke JAMAIS le jeton, seulement l'empreinte SHA-256 de son identifiant (jti).

CREATE TABLE jeton_rafraichissement (
    id_jeton         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    jti_hache        TEXT NOT NULL UNIQUE,
    id_famille       UUID NOT NULL,
    date_emission    TIMESTAMPTZ NOT NULL,
    date_expiration  TIMESTAMPTZ NOT NULL,
    date_utilisation TIMESTAMPTZ,  -- rempli quand le jeton a servi à en obtenir un nouveau
    date_revocation  TIMESTAMPTZ,  -- déconnexion ou réutilisation détectée
    id_utilisateur   BIGINT NOT NULL REFERENCES utilisateur (id_utilisateur) ON DELETE RESTRICT,
    CHECK (date_expiration > date_emission)
);
CREATE INDEX idx_jeton_utilisateur ON jeton_rafraichissement (id_utilisateur);
CREATE INDEX idx_jeton_famille ON jeton_rafraichissement (id_famille);
-- La purge supprime les jetons expirés depuis longtemps
CREATE INDEX idx_jeton_expiration ON jeton_rafraichissement (date_expiration);

-- ============================================================================ 3. Journal des accès aux identités
-- Chaque lecture d'une identité déchiffrée (par un responsable) laisse une ligne : qui, quelle
-- identité, quand. Jamais la valeur lue.

CREATE TABLE journal_acces_identite (
    id_acces       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    date           TIMESTAMPTZ NOT NULL DEFAULT now(),
    id_utilisateur BIGINT NOT NULL REFERENCES utilisateur (id_utilisateur) ON DELETE RESTRICT,
    id_demandeur   BIGINT NOT NULL REFERENCES demandeur (id_demandeur) ON DELETE RESTRICT
);
CREATE INDEX idx_acces_utilisateur ON journal_acces_identite (id_utilisateur);
CREATE INDEX idx_acces_demandeur ON journal_acces_identite (id_demandeur);
CREATE INDEX idx_acces_date ON journal_acces_identite (date);
