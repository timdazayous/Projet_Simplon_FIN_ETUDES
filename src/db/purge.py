"""Purge RGPD des données personnelles, à lancer une fois par mois (Issue #76).

Trois règles, issues des « Règles de gestion » de docs/donnees/modele-donnees.md :

1. l'identité d'un demandeur est supprimée 3 ans après son dernier ticket (le demandeur, son
   pseudonyme et ses tickets restent, pour les statistiques) ;
2. le contenu original chiffré d'un message est supprimé 3 ans après la clôture de son ticket ;
3. un compte utilisateur désactivé depuis plus d'un an est anonymisé (« Utilisateur supprimé
   n° X ») : les décisions restent rattachées au compte anonyme ;
4. un jeton de rafraîchissement expiré depuis plus de 30 jours est supprimé (Issue #86) ;
5. une ligne du journal des accès aux identités de plus d'un an est supprimée (Issue #86).

Le résultat ne contient que des compteurs : aucun contenu, aucune identité.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

# Un ticket « récent ou encore ouvert » protège l'identité de son demandeur. Dernière activité
# d'un ticket = la plus tardive de ses trois dates (GREATEST ignore les dates absentes).
_IDENTITY_FILTER = """
    FROM identite_demandeur i
    WHERE EXISTS (SELECT 1 FROM ticket t WHERE t.id_demandeur = i.id_demandeur)
      AND NOT EXISTS (
        SELECT 1 FROM ticket t
        WHERE t.id_demandeur = i.id_demandeur
          AND (t.statut <> 'clos'
               OR GREATEST(t.date_ouverture, t.date_resolution, t.date_cloture)
                  >= %(now)s::timestamptz - interval '3 years')
      )
"""

_ORIGINAL_FILTER = """
    FROM evenement_original o
    WHERE o.id_evenement IN (
        SELECT e.id_evenement FROM evenement e JOIN ticket t ON t.id_ticket = e.id_ticket
        WHERE t.statut = 'clos' AND t.date_cloture < %(now)s::timestamptz - interval '3 years'
    )
"""

_USER_FILTER = """
    FROM utilisateur u
    WHERE NOT u.actif
      AND u.date_desactivation < %(now)s::timestamptz - interval '1 year'
      AND u.courriel_pro <> 'Utilisateur supprimé n° ' || u.id_utilisateur
"""

_TOKEN_FILTER = """
    FROM jeton_rafraichissement j
    WHERE j.date_expiration < %(now)s::timestamptz - interval '30 days'
"""

_ACCESS_LOG_FILTER = """
    FROM journal_acces_identite a
    WHERE a.date < %(now)s::timestamptz - interval '1 year'
"""

# (compteur, filtre, instruction de purge). Chaque instruction réutilise le même filtre que le
# comptage du mode --dry-run : ce que l'on annonce est exactement ce que l'on modifie.
_RULES = (
    (
        "identites_supprimees",
        _IDENTITY_FILTER,
        "DELETE FROM identite_demandeur WHERE id_demandeur IN (SELECT i.id_demandeur {filter})",
    ),
    (
        "contenus_originaux_supprimes",
        _ORIGINAL_FILTER,
        "DELETE FROM evenement_original WHERE id_evenement IN (SELECT o.id_evenement {filter})",
    ),
    (
        "comptes_anonymises",
        _USER_FILTER,
        "UPDATE utilisateur SET nom_affiche = 'Utilisateur supprimé n° ' || id_utilisateur, "
        "courriel_pro = 'Utilisateur supprimé n° ' || id_utilisateur, mot_de_passe_hache = '' "
        "WHERE id_utilisateur IN (SELECT u.id_utilisateur {filter})",
    ),
    (
        "jetons_supprimes",
        _TOKEN_FILTER,
        "DELETE FROM jeton_rafraichissement WHERE id_jeton IN (SELECT j.id_jeton {filter})",
    ),
    (
        "acces_identite_supprimes",
        _ACCESS_LOG_FILTER,
        "DELETE FROM journal_acces_identite WHERE id_acces IN (SELECT a.id_acces {filter})",
    ),
)


def purge(conn, now: datetime | None = None, dry_run: bool = False) -> Counter:
    """Applique les trois règles. Retourne les compteurs ; ne modifie rien en ``dry_run``.

    ``now`` sert aux tests (date de référence) ; par défaut, l'instant présent. La transaction est
    validée par l'appelant.
    """
    params = {"now": now or datetime.now(UTC)}
    counts: Counter = Counter()
    with conn.cursor() as cursor:
        for name, row_filter, statement in _RULES:
            if dry_run:
                cursor.execute(f"SELECT count(*) {row_filter}", params)
                counts[name] = cursor.fetchone()[0]
            else:
                cursor.execute(statement.format(filter=row_filter), params)
                counts[name] = cursor.rowcount
    return counts
