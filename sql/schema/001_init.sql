-- 001_init.sql : schéma PostgreSQL (MPD) de l'application de triage des tickets MSP.
--
-- Source de vérité : docs/donnees/modele-donnees.md (MCD, MLD de 31 tables, choix du MPD).
-- Exécuté par scripts/init_database.py sous le rôle triage_owner, dans une seule transaction :
-- une erreur n'en laisse aucune trace. Pensé pour une base NEUVE (pas de DROP : on ne détruit
-- jamais des données par mégarde). Les droits des rôles sont dans 002_grants.sql.
--
-- Conventions :
--   - clés primaires des grosses tables : BIGINT GENERATED ALWAYS AS IDENTITY (norme SQL) ;
--   - référentiels : code TEXT lisible (network, P1, windows-server) ;
--   - clé étrangère NOT NULL pour une cardinalité (1,1), facultative pour (0,1) ;
--   - ON DELETE CASCADE seulement vers identite_demandeur et evenement_original, RESTRICT ailleurs ;
--   - listes fixes : CHECK (colonne IN (...)) ; colonnes chiffrées : BYTEA ; dates : TIMESTAMPTZ ;
--   - index sur chaque clé étrangère (PostgreSQL ne le fait pas seul).

-- ============================================================================ 1. Taxonomie
-- Tables remplies depuis config/taxonomy.yaml par scripts/load_taxonomy.py, jamais à la main.

CREATE TABLE categorie (
    code        TEXT PRIMARY KEY,
    libelle     TEXT NOT NULL,
    description TEXT
);

CREATE TABLE type_ticket (
    code    TEXT PRIMARY KEY,
    libelle TEXT NOT NULL
);

CREATE TABLE priorite (
    code    TEXT PRIMARY KEY,
    libelle TEXT NOT NULL,
    rang    INTEGER NOT NULL UNIQUE CHECK (rang >= 1)  -- 1 = la plus urgente
);

CREATE TABLE equipe (
    code    TEXT PRIMARY KEY,
    libelle TEXT NOT NULL
);

-- Règle de routage : la première règle active (par ordre croissant) qui correspond l'emporte.
CREATE TABLE regle_routage (
    id_regle    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ordre       INTEGER NOT NULL UNIQUE CHECK (ordre >= 1),
    active      BOOLEAN NOT NULL DEFAULT TRUE,
    description TEXT,
    code_equipe TEXT NOT NULL REFERENCES equipe (code) ON DELETE RESTRICT
);
CREATE INDEX idx_regle_routage_equipe ON regle_routage (code_equipe);

-- Conditions d'une règle. Aucune ligne dans une table de liaison = « n'importe quelle valeur ».
CREATE TABLE regle_categorie (
    id_regle       BIGINT NOT NULL REFERENCES regle_routage (id_regle) ON DELETE RESTRICT,
    code_categorie TEXT   NOT NULL REFERENCES categorie (code) ON DELETE RESTRICT,
    PRIMARY KEY (id_regle, code_categorie)
);
CREATE INDEX idx_regle_categorie_categorie ON regle_categorie (code_categorie);

CREATE TABLE regle_type (
    id_regle  BIGINT NOT NULL REFERENCES regle_routage (id_regle) ON DELETE RESTRICT,
    code_type TEXT   NOT NULL REFERENCES type_ticket (code) ON DELETE RESTRICT,
    PRIMARY KEY (id_regle, code_type)
);
CREATE INDEX idx_regle_type_type ON regle_type (code_type);

CREATE TABLE regle_priorite (
    id_regle      BIGINT NOT NULL REFERENCES regle_routage (id_regle) ON DELETE RESTRICT,
    code_priorite TEXT   NOT NULL REFERENCES priorite (code) ON DELETE RESTRICT,
    PRIMARY KEY (id_regle, code_priorite)
);
CREATE INDEX idx_regle_priorite_priorite ON regle_priorite (code_priorite);

-- ============================================================================ 2. Contrats et clients

CREATE TABLE niveau_contrat (
    code             TEXT PRIMARY KEY,
    libelle          TEXT NOT NULL,
    plage_couverture TEXT NOT NULL
);

-- SLA : délai de résolution garanti par niveau de contrat et par priorité (association 24)
CREATE TABLE sla (
    code_contrat       TEXT    NOT NULL REFERENCES niveau_contrat (code) ON DELETE RESTRICT,
    code_priorite      TEXT    NOT NULL REFERENCES priorite (code) ON DELETE RESTRICT,
    delai_resolution_h INTEGER NOT NULL CHECK (delai_resolution_h > 0),
    PRIMARY KEY (code_contrat, code_priorite)
);
CREATE INDEX idx_sla_priorite ON sla (code_priorite);

CREATE TABLE client (
    id_client         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raison_sociale    TEXT    NOT NULL,
    secteur           TEXT,
    date_souscription DATE    NOT NULL,
    actif             BOOLEAN NOT NULL DEFAULT TRUE,
    code_contrat      TEXT    NOT NULL REFERENCES niveau_contrat (code) ON DELETE RESTRICT
);
CREATE INDEX idx_client_contrat ON client (code_contrat);

-- ============================================================================ 3. Produits et sécurité
-- Sources : endoflife.date (versions), CERT-FR (avis), Microsoft Learn (problèmes connus).

CREATE TABLE produit (
    code    TEXT PRIMARY KEY,
    libelle TEXT NOT NULL,
    famille TEXT
);

CREATE TABLE version_produit (
    id_version_produit   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version              TEXT    NOT NULL,
    libelle              TEXT,
    date_sortie          DATE,
    fin_support_actif    DATE,
    fin_support_securite DATE,
    lts                  BOOLEAN NOT NULL DEFAULT FALSE,
    code_produit         TEXT    NOT NULL REFERENCES produit (code) ON DELETE RESTRICT,
    UNIQUE (code_produit, version)  -- sert aussi d'index sur code_produit
);

CREATE TABLE avis_securite (
    reference        TEXT PRIMARY KEY,
    titre            TEXT NOT NULL,
    resume           TEXT,
    date_publication DATE,
    url              TEXT
);

CREATE TABLE cve (
    identifiant TEXT PRIMARY KEY,
    url         TEXT
);

CREATE TABLE probleme_connu (
    id_probleme      TEXT PRIMARY KEY,
    titre            TEXT NOT NULL,
    statut           TEXT,
    kb_origine       TEXT,
    kb_correctif     TEXT,
    date_publication DATE,
    url              TEXT
);

CREATE TABLE avis_version (
    reference          TEXT   NOT NULL REFERENCES avis_securite (reference) ON DELETE RESTRICT,
    id_version_produit BIGINT NOT NULL
                       REFERENCES version_produit (id_version_produit) ON DELETE RESTRICT,
    PRIMARY KEY (reference, id_version_produit)
);
CREATE INDEX idx_avis_version_version ON avis_version (id_version_produit);

CREATE TABLE avis_cve (
    reference   TEXT NOT NULL REFERENCES avis_securite (reference) ON DELETE RESTRICT,
    identifiant TEXT NOT NULL REFERENCES cve (identifiant) ON DELETE RESTRICT,
    PRIMARY KEY (reference, identifiant)
);
CREATE INDEX idx_avis_cve_cve ON avis_cve (identifiant);

CREATE TABLE probleme_version (
    id_probleme        TEXT   NOT NULL REFERENCES probleme_connu (id_probleme) ON DELETE RESTRICT,
    id_version_produit BIGINT NOT NULL
                       REFERENCES version_produit (id_version_produit) ON DELETE RESTRICT,
    PRIMARY KEY (id_probleme, id_version_produit)
);
CREATE INDEX idx_probleme_version_version ON probleme_version (id_version_produit);

-- ============================================================================ 4. Demandeurs, équipements

CREATE TABLE demandeur (
    id_demandeur BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pseudonyme   TEXT    NOT NULL UNIQUE,  -- HMAC du courriel en minuscules (index aveugle)
    actif        BOOLEAN NOT NULL DEFAULT TRUE,
    id_client    BIGINT  NOT NULL REFERENCES client (id_client) ON DELETE RESTRICT
);
CREATE INDEX idx_demandeur_client ON demandeur (id_client);

-- Identité (entité faible) : table séparée, chiffrée par l'application (AES-GCM), purgée après 3 ans.
-- La clé primaire est aussi la clé étrangère. CASCADE : supprimer le demandeur emporte l'identité.
CREATE TABLE identite_demandeur (
    id_demandeur BIGINT PRIMARY KEY REFERENCES demandeur (id_demandeur) ON DELETE CASCADE,
    nom          BYTEA,
    prenom       BYTEA,
    courriel     BYTEA,
    telephone    BYTEA
);

CREATE TABLE equipement (
    id_equipement        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nom_hote             TEXT    NOT NULL,  -- HMAC du nom d'hôte
    type                 TEXT,
    criticite            TEXT    NOT NULL DEFAULT 'moyenne'
                         CHECK (criticite IN ('faible', 'moyenne', 'haute', 'critique')),
    gere_par_msp         BOOLEAN NOT NULL DEFAULT TRUE,
    date_mise_en_service DATE,
    id_client            BIGINT  NOT NULL REFERENCES client (id_client) ON DELETE RESTRICT,
    id_version_produit   BIGINT  REFERENCES version_produit (id_version_produit) ON DELETE RESTRICT
);
CREATE INDEX idx_equipement_client ON equipement (id_client);
CREATE INDEX idx_equipement_version ON equipement (id_version_produit);

-- ============================================================================ 5. Tickets et événements

CREATE TABLE ticket (
    id_ticket         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference_origine TEXT,  -- identifiant dans l'outil d'origine (GLPI, supervision...)
    nature            TEXT NOT NULL CHECK (nature IN ('ticket', 'alerte')),
    -- Canaux de config/taxonomy.yaml (sources) : une nouvelle source = une migration
    canal             TEXT CHECK (canal IN ('monitoring_connector', 'monitoring_email',
                          'support_email', 'admin_email', 'client_portal', 'internal')),
    objet             TEXT NOT NULL,  -- texte masqué (balises [NAME], [SECRET]...)
    statut            TEXT NOT NULL DEFAULT 'nouveau'
                      CHECK (statut IN ('nouveau', 'en_cours', 'en_attente', 'resolu', 'clos')),
    date_ouverture    TIMESTAMPTZ NOT NULL,
    date_resolution   TIMESTAMPTZ,
    date_cloture      TIMESTAMPTZ,
    echeance          TIMESTAMPTZ,  -- calculée à l'ouverture (date + délai du SLA), puis figée
    id_client         BIGINT NOT NULL REFERENCES client (id_client) ON DELETE RESTRICT,
    id_demandeur      BIGINT REFERENCES demandeur (id_demandeur) ON DELETE RESTRICT,
    id_equipement     BIGINT REFERENCES equipement (id_equipement) ON DELETE RESTRICT,
    code_categorie    TEXT REFERENCES categorie (code) ON DELETE RESTRICT,
    code_type         TEXT REFERENCES type_ticket (code) ON DELETE RESTRICT,
    code_priorite     TEXT REFERENCES priorite (code) ON DELETE RESTRICT,
    code_equipe       TEXT REFERENCES equipe (code) ON DELETE RESTRICT
);
CREATE INDEX idx_ticket_client ON ticket (id_client);
CREATE INDEX idx_ticket_demandeur ON ticket (id_demandeur);
CREATE INDEX idx_ticket_equipement ON ticket (id_equipement);
CREATE INDEX idx_ticket_categorie ON ticket (code_categorie);
CREATE INDEX idx_ticket_type ON ticket (code_type);
CREATE INDEX idx_ticket_priorite ON ticket (code_priorite);
CREATE INDEX idx_ticket_equipe ON ticket (code_equipe);
-- File de travail : tickets ouverts triés par date
CREATE INDEX idx_ticket_statut_ouverture ON ticket (statut, date_ouverture);

CREATE TABLE evenement (
    id_evenement      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nature            TEXT NOT NULL
                      CHECK (nature IN ('message_client', 'reponse_technicien', 'note', 'alerte')),
    date              TIMESTAMPTZ NOT NULL,
    contenu           TEXT NOT NULL,  -- texte masqué
    outil_supervision TEXT,
    gravite_origine   TEXT,
    etat_alerte       TEXT CHECK (etat_alerte IN ('probleme', 'resolu')),
    cle_correlation   TEXT,  -- une alerte qui revient sur un ticket ouvert ajoute un événement
    id_ticket         BIGINT NOT NULL REFERENCES ticket (id_ticket) ON DELETE RESTRICT,
    id_demandeur      BIGINT REFERENCES demandeur (id_demandeur) ON DELETE RESTRICT,
    id_equipement     BIGINT REFERENCES equipement (id_equipement) ON DELETE RESTRICT
);
CREATE INDEX idx_evenement_ticket ON evenement (id_ticket);
CREATE INDEX idx_evenement_demandeur ON evenement (id_demandeur);
CREATE INDEX idx_evenement_equipement ON evenement (id_equipement);
-- Index partiel : la plupart des événements n'ont pas de clé de corrélation
CREATE INDEX idx_evenement_correlation ON evenement (cle_correlation)
    WHERE cle_correlation IS NOT NULL;

-- Contenu original (non masqué), chiffré par l'application, purgé 3 ans après la clôture du ticket.
-- Table à part pour donner les droits par table et purger par un simple DELETE.
CREATE TABLE evenement_original (
    id_evenement BIGINT PRIMARY KEY REFERENCES evenement (id_evenement) ON DELETE CASCADE,
    contenu      BYTEA NOT NULL
);

CREATE TABLE ticket_produit (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_ticket     BIGINT NOT NULL REFERENCES ticket (id_ticket) ON DELETE RESTRICT,
    code_produit  TEXT   NOT NULL REFERENCES produit (code) ON DELETE RESTRICT,
    version_citee TEXT,
    -- NULLS NOT DISTINCT (PostgreSQL 15) : deux citations sans version sont des doublons.
    -- Cet index commence par id_ticket : il sert aussi d'index sur la clé étrangère id_ticket.
    UNIQUE NULLS NOT DISTINCT (id_ticket, code_produit, version_citee)
);
CREATE INDEX idx_ticket_produit_produit ON ticket_produit (code_produit);

-- ============================================================================ 6. IA et décisions humaines

CREATE TABLE version_modele (
    id_version        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    numero            TEXT NOT NULL UNIQUE,
    algorithme        TEXT NOT NULL,
    date_entrainement TIMESTAMPTZ NOT NULL,
    id_run_mlflow     TEXT,
    empreinte_donnees TEXT,  -- empreinte des données d'entraînement (DVC)
    macro_f1_test     NUMERIC(5, 4) CHECK (macro_f1_test BETWEEN 0 AND 1),
    seuil_confiance   NUMERIC(5, 4) CHECK (seuil_confiance BETWEEN 0 AND 1),
    statut            TEXT NOT NULL DEFAULT 'candidate'
                      CHECK (statut IN ('candidate', 'active', 'archivee'))
);

CREATE TABLE prediction (
    id_prediction       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    date                TIMESTAMPTZ NOT NULL,
    mode                TEXT NOT NULL CHECK (mode IN ('automatique', 'exception')),
    duree_inference_ms  INTEGER CHECK (duree_inference_ms >= 0),
    id_ticket           BIGINT NOT NULL REFERENCES ticket (id_ticket) ON DELETE RESTRICT,
    id_version          BIGINT NOT NULL REFERENCES version_modele (id_version) ON DELETE RESTRICT,
    code_categorie      TEXT NOT NULL REFERENCES categorie (code) ON DELETE RESTRICT,
    confiance_categorie NUMERIC(5, 4) NOT NULL CHECK (confiance_categorie BETWEEN 0 AND 1),
    code_type           TEXT NOT NULL REFERENCES type_ticket (code) ON DELETE RESTRICT,
    confiance_type      NUMERIC(5, 4) NOT NULL CHECK (confiance_type BETWEEN 0 AND 1),
    code_priorite       TEXT NOT NULL REFERENCES priorite (code) ON DELETE RESTRICT,
    confiance_priorite  NUMERIC(5, 4) NOT NULL CHECK (confiance_priorite BETWEEN 0 AND 1)
);
CREATE INDEX idx_prediction_ticket ON prediction (id_ticket);
CREATE INDEX idx_prediction_version ON prediction (id_version);
CREATE INDEX idx_prediction_categorie ON prediction (code_categorie);
CREATE INDEX idx_prediction_type ON prediction (code_type);
CREATE INDEX idx_prediction_priorite ON prediction (code_priorite);

-- Proposition du LLM pour réévaluer la priorité. Au plus une par message (UNIQUE sur id_evenement).
CREATE TABLE proposition_priorite (
    id_proposition    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    date              TIMESTAMPTZ NOT NULL,
    echeance_detectee TIMESTAMPTZ,
    justification     TEXT,
    fournisseur       TEXT NOT NULL CHECK (fournisseur IN ('groq', 'ollama')),
    modele_llm        TEXT,
    jetons_entree     INTEGER CHECK (jetons_entree >= 0),
    jetons_sortie     INTEGER CHECK (jetons_sortie >= 0),
    duree_ms          INTEGER CHECK (duree_ms >= 0),
    id_evenement      BIGINT NOT NULL UNIQUE REFERENCES evenement (id_evenement) ON DELETE RESTRICT,
    code_priorite     TEXT NOT NULL REFERENCES priorite (code) ON DELETE RESTRICT
);
CREATE INDEX idx_proposition_priorite ON proposition_priorite (code_priorite);

CREATE TABLE utilisateur (
    id_utilisateur     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    courriel_pro       TEXT NOT NULL UNIQUE,
    nom_affiche        TEXT NOT NULL,
    mot_de_passe_hache TEXT NOT NULL,  -- Argon2id ; vide une fois le compte anonymisé
    role               TEXT NOT NULL CHECK (role IN ('technicien', 'responsable', 'administrateur')),
    actif              BOOLEAN NOT NULL DEFAULT TRUE,
    date_desactivation TIMESTAMPTZ,  -- anonymisation un an après (scripts/purge_personal_data.py)
    derniere_connexion TIMESTAMPTZ,
    code_equipe        TEXT REFERENCES equipe (code) ON DELETE RESTRICT,
    -- Un compte désactivé a une date de désactivation
    CHECK (actif OR date_desactivation IS NOT NULL)
);
CREATE INDEX idx_utilisateur_equipe ON utilisateur (code_equipe);

CREATE TABLE decision (
    id_decision    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    date           TIMESTAMPTZ NOT NULL,
    action         TEXT NOT NULL CHECK (action IN ('accepte', 'corrige', 'refuse')),
    commentaire    TEXT,  -- texte masqué
    id_utilisateur BIGINT NOT NULL REFERENCES utilisateur (id_utilisateur) ON DELETE RESTRICT,
    id_prediction  BIGINT REFERENCES prediction (id_prediction) ON DELETE RESTRICT,
    id_proposition BIGINT REFERENCES proposition_priorite (id_proposition) ON DELETE RESTRICT,
    code_categorie TEXT REFERENCES categorie (code) ON DELETE RESTRICT,  -- étiquettes retenues
    code_type      TEXT REFERENCES type_ticket (code) ON DELETE RESTRICT,
    code_priorite  TEXT REFERENCES priorite (code) ON DELETE RESTRICT,
    -- Partition XT : exactement une des deux colonnes est remplie (ni aucune, ni les deux)
    CONSTRAINT decision_xt CHECK ((id_prediction IS NULL) <> (id_proposition IS NULL))
);
CREATE INDEX idx_decision_utilisateur ON decision (id_utilisateur);
CREATE INDEX idx_decision_prediction ON decision (id_prediction);
CREATE INDEX idx_decision_proposition ON decision (id_proposition);
CREATE INDEX idx_decision_categorie ON decision (code_categorie);
CREATE INDEX idx_decision_type ON decision (code_type);
CREATE INDEX idx_decision_priorite ON decision (code_priorite);
