-- jeu_fictif_mesures.sql : 500 000 tickets FICTIFS pour mesurer les requêtes de l'API (Issue #87).
--
-- À lancer UNIQUEMENT sur une base jetable, jamais sur celle qui porte les vraies données :
--   docker run -d --rm --name triage-pg-mesures -e POSTGRES_PASSWORD=test -p 127.0.0.1:5548:5432 postgres:18.6
--   (créer la base, jouer les migrations et charger la taxonomie : docs/api/requetes.md)
--   psql -h 127.0.0.1 -p 5548 -U postgres -d mesures -f sql/api/jeu_fictif_mesures.sql
--
-- Tout vient de generate_series et de random() : aucune donnée réelle, aucun texte de ticket.
-- La graine fixe rend le jeu reproductible à la valeur près pour une même version de PostgreSQL.

-- Garde-fou : refuse de s'exécuter si la base contient déjà des tickets ou des clients
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM ticket) OR EXISTS (SELECT 1 FROM client) THEN
        RAISE EXCEPTION 'base non vide : ce script ne doit tourner que sur une base jetable';
    END IF;
END
$$;

SELECT setseed(0.42);

-- 60 entreprises fictives, réparties sur les trois niveaux de contrat
INSERT INTO client (raison_sociale, date_souscription, code_contrat)
SELECT 'Client fictif ' || g, DATE '2023-01-01',
       (ARRAY['essential', 'standard', 'premium'])[1 + g % 3]
FROM generate_series(1, 60) g;

-- 500 000 tickets ouverts sur trois ans (du 2023-12-01 au 2026-11-30), 80 % résolus en 60 h
-- au plus, échéance à 1, 4, 24 ou 72 h de l'ouverture, valeurs tirées au hasard
INSERT INTO ticket (reference_origine, nature, canal, objet, statut, date_ouverture,
                    date_resolution, echeance, id_client, code_categorie, code_type,
                    code_priorite, code_equipe)
SELECT 'fictif-' || g, 'ticket', 'support_email', 'Objet fictif ' || g,
       CASE WHEN r < 0.8 THEN 'resolu' ELSE 'en_cours' END,
       opened,
       CASE WHEN r < 0.8 THEN opened + (random() * 60) * interval '1 hour' END,
       opened + (ARRAY[1, 4, 24, 72])[1 + (random() * 3)::int] * interval '1 hour',
       1 + (random() * 59)::int,
       (SELECT array_agg(code ORDER BY code) FROM categorie)[1 + (random() * 11)::int],
       (ARRAY['incident', 'service_request', 'information'])[1 + (random() * 2)::int],
       (ARRAY['P1', 'P2', 'P3', 'P3', 'P4'])[1 + (random() * 4)::int],
       (ARRAY['service_desk', 'systems_network', 'cloud_collab'])[1 + (random() * 2)::int]
FROM (SELECT g, random() AS r,
             TIMESTAMPTZ '2023-12-01' + (random() * 1095) * interval '1 day' AS opened
      FROM generate_series(1, 500000) g) t;

-- Un message pour un ticket sur trois
INSERT INTO evenement (nature, date, contenu, id_ticket)
SELECT 'message_client', date_ouverture + interval '5 minutes', 'Message fictif', id_ticket
FROM ticket WHERE id_ticket % 3 = 0;

VACUUM ANALYZE ticket;
VACUUM ANALYZE evenement;
