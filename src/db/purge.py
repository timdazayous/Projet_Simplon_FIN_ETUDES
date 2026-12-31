"""Purge RGPD des données personnelles, à lancer une fois par mois (Issue #76).

Sept règles, issues des « Règles de gestion » de docs/donnees/modele-donnees.md :

1. l'identité d'un demandeur est supprimée 3 ans après son dernier ticket (le demandeur, son
   pseudonyme et ses tickets restent, pour les statistiques) ;
2. l'identité d'un demandeur qui n'a aucun ticket est supprimée 3 ans après sa création (#80) ;
3. le contenu original chiffré d'un message est supprimé 3 ans après la clôture de son ticket ;
4. un compte utilisateur désactivé depuis plus d'un an est anonymisé (« Utilisateur supprimé
   n° X ») : les décisions restent rattachées au compte anonyme ;
5. un jeton de rafraîchissement expiré depuis plus de 30 jours est supprimé (Issue #86) ;
6. une ligne du journal des accès aux identités de plus d'un an est supprimée (Issue #86) ;
7. une ligne du journal d'administration des comptes de plus d'un an est supprimée (Issue #114).

Un ticket « résolu » mais jamais clos est considéré comme clos pour la purge, N jours après sa
résolution (``RESOLVED_GRACE_DAYS``, Issue #80) : le ticket n'est pas modifié, seule la purge
le lit ainsi.

Le résultat ne contient que des compteurs : aucun contenu, aucune identité.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

# Un ticket résolu mais jamais clos est considéré comme clos ``RESOLVED_GRACE_DAYS`` jours après sa
# résolution : les techniciens oublient de passer les tickets à « clos » (Issue #80). Alternative
# écartée : clore automatiquement ces tickets, ce qui modifierait des données métier.
RESOLVED_GRACE_DAYS = 30

# Dernière activité d'un ticket fini : la plus tardive de ses dates (GREATEST ignore les dates
# absentes). NULL = ticket pas fini (ouvert, ou « résolu » sans date de résolution : dans le doute
# on protège). Un ticket résolu compte comme fini à sa date de résolution + le délai de grâce.
_TICKET_END = """CASE
    WHEN t.statut = 'clos'
        THEN GREATEST(t.date_ouverture, t.date_resolution, t.date_cloture)
    WHEN t.statut = 'resolu' AND t.date_resolution IS NOT NULL
        THEN GREATEST(t.date_ouverture,
                      t.date_resolution + make_interval(days => %(grace)s),
                      t.date_cloture)
END"""

# Date de clôture « effective » d'un ticket, pour le contenu original des messages.
_TICKET_CLOSED_AT = """CASE
    WHEN t.statut = 'clos' THEN t.date_cloture
    WHEN t.statut = 'resolu' THEN t.date_resolution + make_interval(days => %(grace)s)
END"""

# Un ticket récent ou pas fini protège l'identité de son demandeur.
_IDENTITY_FILTER = f"""
    FROM identite_demandeur i
    WHERE EXISTS (SELECT 1 FROM ticket t WHERE t.id_demandeur = i.id_demandeur)
      AND NOT EXISTS (
        SELECT 1 FROM ticket t
        WHERE t.id_demandeur = i.id_demandeur
          AND (({_TICKET_END}) IS NULL
               OR ({_TICKET_END}) >= %(now)s::timestamptz - interval '3 years')
      )
"""

# Demandeur sans aucun ticket : la date de référence est sa date de création (migration 006).
_IDENTITY_NO_TICKET_FILTER = """
    FROM identite_demandeur i
    JOIN demandeur d ON d.id_demandeur = i.id_demandeur
    WHERE NOT EXISTS (SELECT 1 FROM ticket t WHERE t.id_demandeur = i.id_demandeur)
      AND d.date_creation < %(now)s::timestamptz - interval '3 years'
"""

_ORIGINAL_FILTER = f"""
    FROM evenement_original o
    WHERE o.id_evenement IN (
        SELECT e.id_evenement FROM evenement e JOIN ticket t ON t.id_ticket = e.id_ticket
        WHERE ({_TICKET_CLOSED_AT}) < %(now)s::timestamptz - interval '3 years'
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

# Même durée que le journal des accès aux identités
_ADMIN_LOG_FILTER = """
    FROM journal_administration g
    WHERE g.date < %(now)s::timestamptz - interval '1 year'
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
        "identites_sans_ticket_supprimees",
        _IDENTITY_NO_TICKET_FILTER,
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
    (
        "actions_administration_supprimees",
        _ADMIN_LOG_FILTER,
        "DELETE FROM journal_administration WHERE id_action IN (SELECT g.id_action {filter})",
    ),
)


def purge(conn, now: datetime | None = None, dry_run: bool = False) -> Counter:
    """Applique les règles. Retourne les compteurs ; ne modifie rien en ``dry_run``.

    ``now`` sert aux tests (date de référence) ; par défaut, l'instant présent. La transaction est
    validée par l'appelant.
    """
    params = {"now": now or datetime.now(UTC), "grace": RESOLVED_GRACE_DAYS}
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
