-- 006_date_creation_demandeur.sql : date de création du demandeur (Issue #80).
--
-- Joué une seule fois par scripts/init_database.py, sous le rôle triage_owner, dans une
-- transaction.
--
-- Pourquoi : la purge RGPD supprime l'identité d'un demandeur 3 ans après son dernier ticket.
-- Un demandeur qui n'a jamais eu de ticket n'a pas de « dernier ticket » : sans date de référence
-- son identité resterait indéfiniment. La règle devient : 3 ans après sa date de création.
--
-- Valeur de reprise pour les demandeurs déjà en base : la date d'ouverture de leur premier
-- ticket (ils existaient au moins depuis ce jour-là) ; à défaut, la date de cette migration
-- (on ne sait pas, on repart de zéro plutôt que de risquer une suppression trop précoce).
-- Pour les nouveaux : la date d'insertion, posée par la base (DEFAULT).

ALTER TABLE demandeur ADD COLUMN date_creation TIMESTAMPTZ;

UPDATE demandeur d
SET date_creation = COALESCE(
    (SELECT min(t.date_ouverture) FROM ticket t WHERE t.id_demandeur = d.id_demandeur),
    now()
);

ALTER TABLE demandeur ALTER COLUMN date_creation SET DEFAULT now();
ALTER TABLE demandeur ALTER COLUMN date_creation SET NOT NULL;
