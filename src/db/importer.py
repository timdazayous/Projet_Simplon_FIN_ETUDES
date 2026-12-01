"""Import des données agrégées dans PostgreSQL (Issue #82, compétence C4).

Entrées : ``tickets.parquet`` et ``products.parquet`` (sortie de l'agrégation, voir
``docs/donnees/agregation.md``). Sorties : les tables du modèle
(``docs/donnees/modele-donnees.md``).

Ordre : référentiels (produits, versions, avis, problèmes connus), clients fictifs, demandeurs
fictifs (pseudonyme HMAC + identité chiffrée AES-GCM), puis tickets par lots, chacun avec son
premier événement et ses produits cités.

Choix de conception (détails dans ``IMPORT.md``) :

- seuls les tickets « du MSP » sont importés (historique, générateur, GLPI) ; les jeux publics
  restent un corpus d'entraînement en fichiers ;
- insertion par lots avec ``COPY`` (mesures dans ``IMPORT.md``) ;
- **rejouable** : la clé est ``ticket.reference_origine`` (l'identifiant de l'agrégat) ; une
  référence déjà en base est ignorée, les autres sont insérées ;
- chaque lot de tickets est une transaction : une panne laisse un nombre entier de lots, et
  relancer reprend où l'import s'est arrêté ;
- aucun texte de ticket n'est journalisé ni rapporté : seulement des compteurs.
"""

from __future__ import annotations

import csv
import hashlib
import io
import random
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml
from psycopg2 import Binary
from psycopg2.extras import execute_values

from src.data.fictive import COMPANY_KINDS, Client, build_clients
from src.data.generator import DEFAULT_CONFIG_PATH
from src.data.history import clients_table
from src.data.pseudonymize import Pseudonymizer
from src.db.crypto import Cipher

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT_DIR = ROOT / "data" / "processed" / "aggregated"
BATCH_SIZE = 20_000
ADVISORY_LOCK_KEY = 8_200_082  # une seule importation à la fois (verrou consultatif PostgreSQL)

# Sources importées : les jeux publics (sans date ni client) sont écartés, voir IMPORT.md
IMPORTED_SOURCES = ("bigdata", "generator", "glpi")

TICKET_COLUMNS = (
    "id",
    "source",
    "kind",
    "created_at",
    "channel",
    "subject",
    "body",
    "category",
    "type",
    "priority",
    "team",
    "products",
    "client_ref",
    "status",
    "resolved_at",
)

# Correspondance des statuts d'origine vers la liste fixe de la base (documentée dans IMPORT.md)
GLPI_STATUS = {
    "1": "nouveau",  # Nouveau
    "2": "en_cours",  # En cours (attribué)
    "3": "en_cours",  # En cours (planifié)
    "4": "en_attente",  # En attente
    "5": "resolu",  # Résolu
    "6": "clos",  # Clos
}
HISTORY_STATUS = {"open": "en_cours", "resolved": "clos"}
DEFAULT_STATUS = "nouveau"  # alertes et tickets du générateur : aucun statut dans la source

# Secteur d'activité déduit du type d'entreprise du nom fictif (ex. « Pharmacie Fournilune »)
SECTOR_BY_KIND = {
    "Cabinet": "Services",
    "Ateliers": "Artisanat",
    "Maison": "Commerce",
    "Transports": "Transport",
    "Boulangerie": "Alimentation",
    "Clinique vétérinaire": "Santé",
    "Imprimerie": "Industrie",
    "Bureau d'études": "Services",
    "Menuiserie": "Artisanat",
    "Négoce": "Commerce",
    "Pharmacie": "Santé",
    "Agence": "Services",
}
SUBSCRIPTION_START = date(2015, 1, 1)
SUBSCRIPTION_END = date(2023, 11, 30)  # avant le début de l'historique (2023-12-01)

NULL_MARKER = "\\N"
CHANNELS = frozenset(
    {
        "monitoring_connector",
        "monitoring_email",
        "support_email",
        "admin_email",
        "client_portal",
        "internal",
    }
)


class ImportInputError(Exception):
    """Fichier d'entrée absent ou à un format qui ne correspond pas à l'agrégation actuelle."""


class ImportBusyError(Exception):
    """Un autre import tourne déjà sur cette base."""


# ------------------------------------------------------------------------------ clients fictifs


@dataclass(frozen=True)
class ClientProfile:
    """Client fictif prêt à être inséré : ``client_id`` (C001...) relie l'agrégat à la base."""

    client_id: str
    company: Client
    sector: str
    subscribed: date
    contract: str


def client_profiles(seed: int = 42, config_path: Path = DEFAULT_CONFIG_PATH) -> list[ClientProfile]:
    """Les 60 clients fictifs, avec le même tirage que le générateur et l'historique.

    ``C001`` est la première entreprise de ``build_clients`` avec la graine ``seed`` : c'est ce qui
    relie un ticket (``client_ref = C007``) à sa raison sociale, et les entités GLPI (qui portent
    le nom de l'entreprise) aux mêmes clients. Le niveau de contrat vient de la table
    ``clients_table`` de l'historique ; le secteur et la date de souscription sont tirés avec une
    graine propre (reproductibles).
    """
    with open(config_path, encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle)["clients"]
    companies = build_clients(
        random.Random(f"{seed}:clients"), cfg["count"], cfg["users_per_client"]
    )
    table = clients_table(seed, len(companies))
    contracts = dict(
        zip(table["client_id"].to_pylist(), table["contract"].to_pylist(), strict=True)
    )
    rng = random.Random(f"{seed}:client-profiles")
    span = (SUBSCRIPTION_END - SUBSCRIPTION_START).days
    profiles = []
    for company in companies:
        kind = next(k for k in COMPANY_KINDS if company.name.startswith(k))
        profiles.append(
            ClientProfile(
                client_id=company.client_id,
                company=company,
                sector=SECTOR_BY_KIND[kind],
                subscribed=SUBSCRIPTION_START + timedelta(days=rng.randint(0, span)),
                contract=contracts[company.client_id],
            )
        )
    return profiles


# ------------------------------------------------------------------------------ une ligne


@dataclass
class Lookups:
    """Ce que la base connaît déjà : codes valides, clients, SLA, demandeurs."""

    categories: set[str]
    types: set[str]
    priorities: set[str]
    teams: set[str]
    client_ids: dict[str, int] = field(default_factory=dict)  # C001 ou raison sociale -> id
    client_contract: dict[int, str] = field(default_factory=dict)  # id_client -> niveau
    sla_hours: dict[tuple[str, str], int] = field(default_factory=dict)  # (niveau, priorité)
    requesters: dict[int, list[int]] = field(default_factory=dict)  # id_client -> id_demandeur


@dataclass
class TicketRow:
    reference: str
    nature: str
    channel: str | None
    subject: str
    status: str
    opened: datetime
    resolved: datetime | None
    closed: datetime | None
    due: datetime | None
    id_client: int
    id_requester: int | None
    category: str | None
    type: str | None
    priority: str | None
    team: str | None
    body: str
    products: list[tuple[str, str | None]]


def map_status(source: str, raw: str | None, counters: Counter) -> str:
    """Statut de la base à partir du statut d'origine (voir ``GLPI_STATUS``, ``HISTORY_STATUS``)."""
    table = {"glpi": GLPI_STATUS, "bigdata": HISTORY_STATUS}.get(source)
    if table is None or raw is None:
        return DEFAULT_STATUS
    if raw not in table:
        counters["statut_inconnu"] += 1
        return DEFAULT_STATUS
    return table[raw]


def pick_requester_index(reference: str, count: int) -> int:
    """Demandeur d'un ticket : déterministe (le même identifiant donne toujours le même rang)."""
    return int(hashlib.sha256(reference.encode()).hexdigest()[:8], 16) % count


def map_ticket(row: dict[str, Any], lookups: Lookups, counters: Counter) -> TicketRow | None:
    """Ligne de l'agrégat vers ligne de la table ``ticket``, ou ``None`` (motif compté)."""
    opened = row["created_at"]
    if opened is None:
        counters["ecarte_sans_date"] += 1
        return None
    id_client = lookups.client_ids.get(row.get("client_ref") or "")
    if id_client is None:
        counters["ecarte_client_inconnu"] += 1
        return None

    status = map_status(row["source"], row.get("status"), counters)
    resolved = row.get("resolved_at")
    if resolved is not None and resolved < opened:
        counters["resolution_avant_ouverture_ignoree"] += 1
        resolved = None
    if status not in ("resolu", "clos"):
        resolved = None  # une résolution n'a de sens que pour un ticket résolu ou clos
    elif resolved is None:
        counters["resolu_sans_date"] += 1
    closed = resolved if status == "clos" else None

    def known(value: str | None, valid: set[str], label: str) -> str | None:
        if value is None:
            return None
        if value not in valid:
            counters[f"{label}_inconnu_vide"] += 1
            return None
        return value

    channel = row.get("channel")
    if channel is not None and channel not in CHANNELS:
        counters["canal_inconnu_vide"] += 1
        channel = None
    priority = known(row.get("priority"), lookups.priorities, "priorite")

    # Échéance : date d'ouverture + délai de résolution du SLA du contrat du client
    due = None
    contract = lookups.client_contract.get(id_client)
    hours = lookups.sla_hours.get((contract, priority)) if priority else None
    if hours is not None:
        due = opened + timedelta(hours=hours)

    # Une alerte vient d'un outil de supervision : pas de demandeur
    requester = None
    is_alert = row["kind"] == "alert"
    candidates = lookups.requesters.get(id_client)
    if not is_alert and candidates:
        requester = candidates[pick_requester_index(row["id"], len(candidates))]

    products: list[tuple[str, str | None]] = []
    for item in row.get("products") or []:
        pair = (item["product"], item.get("version"))
        if pair not in products:
            products.append(pair)

    return TicketRow(
        reference=row["id"],
        nature="alerte" if is_alert else "ticket",
        channel=channel,
        subject=row["subject"],
        status=status,
        opened=opened,
        resolved=resolved,
        closed=closed,
        due=due,
        id_client=id_client,
        id_requester=requester,
        category=known(row.get("category"), lookups.categories, "categorie"),
        type=known(row.get("type"), lookups.types, "type"),
        priority=priority,
        team=known(row.get("team"), lookups.teams, "equipe"),
        body=row["body"],
        products=products,
    )


# ------------------------------------------------------------------------------ COPY


def _cell(value: Any) -> Any:
    if value is None:
        return NULL_MARKER
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        value = value.replace("\x00", "")  # PostgreSQL refuse le caractère nul
        return value + " " if value == NULL_MARKER else value
    return value


def copy_rows(cursor, table: str, columns: tuple[str, ...], rows: Iterable[tuple]) -> int:
    """``COPY`` d'un lot de lignes (CSV en mémoire). Retourne le nombre de lignes envoyées."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    count = 0
    for row in rows:
        writer.writerow([_cell(value) for value in row])
        count += 1
    if count:
        buffer.seek(0)
        cursor.copy_expert(
            f"COPY {table} ({', '.join(columns)}) "
            f"FROM STDIN WITH (FORMAT csv, NULL '{NULL_MARKER}')",
            buffer,
        )
    return count


# ------------------------------------------------------------------------------ référentiels


_WINDOWS_PART_SPLIT = re.compile(r"\s+et\s+", re.IGNORECASE)


def windows_version_slugs(label: str) -> list[tuple[str, str]]:
    """Versions endoflife.date citées par un libellé de problème connu de Windows.

    « Windows 11, version 24H2 » donne ``("windows", "11-24h2")`` ; « Windows Server 2022 » donne
    ``("windows-server", "2022")`` ; « Windows 10, version 1809 et Windows Server 2019 » donne les
    deux. Un libellé non reconnu ne donne rien (le lien n'est alors pas créé, et compté).
    """
    result = []
    for part in _WINDOWS_PART_SPLIT.split(label):
        words = re.findall(r"[a-z0-9]+", part.lower())
        server = "server" in words
        words = [w for w in words if w not in ("windows", "version", "server")]
        if words:
            result.append(("windows-server" if server else "windows", "-".join(words)))
    return result


def import_references(cursor, products: list[dict[str, Any]], counters: Counter) -> None:
    """Produits, versions, avis de sécurité, problèmes connus et leurs liens (rejouable)."""
    eol = [r for r in products if r["record_type"] == "eol"]
    inserted = execute_values(
        cursor,
        "INSERT INTO produit (code, libelle) VALUES %s ON CONFLICT (code) DO NOTHING RETURNING 1",
        [(code, code) for code in sorted({r["product"] for r in eol})],
        fetch=True,
    )
    counters["produit"] += len(inserted)

    inserted = execute_values(
        cursor,
        "INSERT INTO version_produit (code_produit, version, libelle, date_sortie, "
        "fin_support_securite) VALUES %s "
        "ON CONFLICT (code_produit, version) DO NOTHING RETURNING 1",
        [
            (r["product"], r["version"], r["label"], r["date"], r["end_of_support"])
            for r in eol
            if r["version"]
        ],
        template="(%s, %s, %s, %s::date, %s::date)",
        fetch=True,
    )
    counters["version_produit"] += len(inserted)

    advisories: dict[str, dict[str, Any]] = {}
    for r in products:
        if r["record_type"] == "advisory" and r["reference"] not in advisories:
            advisories[r["reference"]] = r  # un avis qui vise plusieurs produits : une seule ligne
    inserted = execute_values(
        cursor,
        "INSERT INTO avis_securite (reference, titre, date_publication, url) VALUES %s "
        "ON CONFLICT (reference) DO NOTHING RETURNING 1",
        [(r["reference"], r["title"], r["date"], r["url"]) for r in advisories.values()],
        template="(%s, %s, %s::date, %s)",
        fetch=True,
    )
    counters["avis_securite"] += len(inserted)

    issues = [r for r in products if r["record_type"] == "known_issue"]
    inserted = execute_values(
        cursor,
        "INSERT INTO probleme_connu (id_probleme, titre, statut, date_publication, url) VALUES %s "
        "ON CONFLICT (id_probleme) DO NOTHING RETURNING 1",
        [(r["reference"], r["title"], r["status"], r["date"], r["url"]) for r in issues],
        template="(%s, %s, %s, %s::date, %s)",
        fetch=True,
    )
    counters["probleme_connu"] += len(inserted)

    cursor.execute("SELECT code_produit, version, id_version_produit FROM version_produit")
    version_ids = {(p, v): i for p, v, i in cursor.fetchall()}
    links = set()
    for r in issues:
        found = False
        for product, slug in windows_version_slugs(r["version"] or ""):
            # Une version peut avoir des éditions (« 11-24h2-e », « 11-24h2-w ») : toutes sont liées
            for (code, version), id_version in version_ids.items():
                if code == product and (version == slug or version.startswith(f"{slug}-")):
                    links.add((r["reference"], id_version))
                    found = True
        if not found:
            counters["probleme_version_non_relie"] += 1
    inserted = execute_values(
        cursor,
        "INSERT INTO probleme_version (id_probleme, id_version_produit) VALUES %s "
        "ON CONFLICT DO NOTHING RETURNING 1",
        sorted(links),
        fetch=True,
    )
    counters["probleme_version"] += len(inserted)


# ------------------------------------------------------------------------------ clients, demandeurs


def import_clients(cursor, profiles: list[ClientProfile], counters: Counter) -> None:
    """Clients fictifs ; un client déjà présent (même raison sociale) n'est pas recréé."""
    cursor.execute("SELECT raison_sociale FROM client")
    existing = {name for (name,) in cursor.fetchall()}
    new = [p for p in profiles if p.company.name not in existing]
    execute_values(
        cursor,
        "INSERT INTO client (raison_sociale, secteur, date_souscription, code_contrat) VALUES %s",
        [(p.company.name, p.sector, p.subscribed, p.contract) for p in new],
    )
    counters["client"] += len(new)


def import_requesters(
    cursor,
    profiles: list[ClientProfile],
    pseudonymizer: Pseudonymizer,
    cipher: Cipher,
    counters: Counter,
) -> None:
    """Demandeurs fictifs : pseudonyme HMAC en clair, identité chiffrée dans une autre table."""
    cursor.execute("SELECT raison_sociale, id_client FROM client")
    client_by_name = dict(cursor.fetchall())
    rows, people = [], {}
    for profile in profiles:
        id_client = client_by_name[profile.company.name]
        for person in profile.company.users:
            pseudonym = pseudonymizer.pseudonym(person.email)
            rows.append((pseudonym, id_client))
            people[pseudonym] = person
    created = execute_values(
        cursor,
        "INSERT INTO demandeur (pseudonyme, id_client) VALUES %s "
        "ON CONFLICT (pseudonyme) DO NOTHING RETURNING pseudonyme, id_demandeur",
        rows,
        fetch=True,
    )
    counters["demandeur"] += len(created)
    identities = []
    for pseudonym, id_requester in created:  # seulement les demandeurs créés maintenant
        person = people[pseudonym]
        # Le contexte (colonne + pseudonyme) lie chaque chiffré à son emplacement
        identities.append(
            (
                id_requester,
                Binary(cipher.encrypt(person.last_name, f"nom:{pseudonym}")),
                Binary(cipher.encrypt(person.first_name, f"prenom:{pseudonym}")),
                Binary(cipher.encrypt(person.email, f"courriel:{pseudonym}")),
                Binary(cipher.encrypt(person.phone, f"telephone:{pseudonym}")),
            )
        )
    execute_values(
        cursor,
        "INSERT INTO identite_demandeur (id_demandeur, nom, prenom, courriel, telephone) VALUES %s",
        identities,
    )
    counters["identite_chiffree"] += len(identities)


def read_lookups(cursor, profiles: list[ClientProfile]) -> Lookups:
    """Codes valides, clients, SLA et demandeurs, lus dans la base."""

    def codes(table: str) -> set[str]:
        cursor.execute(f"SELECT code FROM {table}")
        return {code for (code,) in cursor.fetchall()}

    lookups = Lookups(
        categories=codes("categorie"),
        types=codes("type_ticket"),
        priorities=codes("priorite"),
        teams=codes("equipe"),
    )
    cursor.execute("SELECT code_contrat, code_priorite, delai_resolution_h FROM sla")
    lookups.sla_hours = {(c, p): h for c, p, h in cursor.fetchall()}
    cid_by_name = {p.company.name: p.client_id for p in profiles}
    cursor.execute("SELECT id_client, raison_sociale, code_contrat FROM client")
    for id_client, name, contract in cursor.fetchall():
        lookups.client_contract[id_client] = contract
        lookups.client_ids[name] = id_client  # les entités GLPI portent la raison sociale
        if name in cid_by_name:
            lookups.client_ids[cid_by_name[name]] = id_client  # C001...
    cursor.execute("SELECT id_client, id_demandeur FROM demandeur ORDER BY pseudonyme")
    for id_client, id_requester in cursor.fetchall():
        lookups.requesters.setdefault(id_client, []).append(id_requester)
    return lookups


# ------------------------------------------------------------------------------ tickets


TICKET_COPY_COLUMNS = (
    "reference_origine",
    "nature",
    "canal",
    "objet",
    "statut",
    "date_ouverture",
    "date_resolution",
    "date_cloture",
    "echeance",
    "id_client",
    "id_demandeur",
    "code_categorie",
    "code_type",
    "code_priorite",
    "code_equipe",
)


def iter_ticket_rows(path: Path, limit: int | None) -> Iterator[dict[str, Any]]:
    """Lignes importables de ``tickets.parquet`` (sources du MSP), par lots de mémoire plate."""
    try:
        parquet = pq.ParquetFile(path)
    except OSError as error:
        raise ImportInputError(f"fichier introuvable ou illisible : {path}") from error
    missing = [c for c in TICKET_COLUMNS if c not in parquet.schema_arrow.names]
    if missing:
        raise ImportInputError(
            f"colonnes absentes de {path.name} : {', '.join(missing)}. "
            "Relancer l'agrégation (scripts/aggregate.py), voir IMPORT.md."
        )
    produced = 0
    for batch in parquet.iter_batches(batch_size=BATCH_SIZE, columns=list(TICKET_COLUMNS)):
        for row in batch.to_pylist():
            if row["source"] not in IMPORTED_SOURCES:
                continue
            if limit is not None and produced >= limit:
                return
            produced += 1
            yield row


def _insert_batch(cursor, batch: list[TicketRow], counters: Counter) -> None:
    """Un lot : tickets, puis premiers événements et produits cités (même transaction)."""
    copy_rows(
        cursor,
        "ticket",
        TICKET_COPY_COLUMNS,
        (
            (
                t.reference,
                t.nature,
                t.channel,
                t.subject,
                t.status,
                t.opened,
                t.resolved,
                t.closed,
                t.due,
                t.id_client,
                t.id_requester,
                t.category,
                t.type,
                t.priority,
                t.team,
            )
            for t in batch
        ),
    )
    # COPY ne renvoie pas les identifiants générés : on les relit par référence
    cursor.execute(
        "SELECT reference_origine, id_ticket FROM ticket WHERE reference_origine = ANY(%s)",
        ([t.reference for t in batch],),
    )
    ids = dict(cursor.fetchall())
    copy_rows(
        cursor,
        "evenement",
        ("nature", "date", "contenu", "id_ticket", "id_demandeur"),
        (
            (
                "alerte" if t.nature == "alerte" else "message_client",
                t.opened,
                t.body,
                ids[t.reference],
                t.id_requester,
            )
            for t in batch
        ),
    )
    counters["ticket"] += len(batch)
    counters["evenement"] += len(batch)
    counters["ticket_produit"] += copy_rows(
        cursor,
        "ticket_produit",
        ("id_ticket", "code_produit", "version_citee"),
        ((ids[t.reference], product, version) for t in batch for product, version in t.products),
    )


def import_tickets(
    conn,
    input_path: Path,
    lookups: Lookups,
    counters: Counter,
    *,
    limit: int | None = None,
    commit_each_batch: bool = True,
    on_batch: Callable[[], None] | None = None,
) -> None:
    """Importe les tickets par lots ; ignore les références déjà en base (rejouable)."""
    with conn.cursor() as cursor:
        cursor.execute("SELECT reference_origine FROM ticket WHERE reference_origine IS NOT NULL")
        known = {reference for (reference,) in cursor.fetchall()}
        cursor.execute("SELECT code FROM produit")
        product_codes = {code for (code,) in cursor.fetchall()}
        batch: list[TicketRow] = []

        def flush() -> None:
            if not batch:
                return
            _insert_batch(cursor, batch, counters)
            batch.clear()
            if commit_each_batch:
                conn.commit()
            if on_batch is not None:
                on_batch()

        for row in iter_ticket_rows(input_path, limit):
            counters["lus"] += 1
            if row["id"] in known:
                counters["deja_presents"] += 1
                continue
            ticket = map_ticket(row, lookups, counters)
            if ticket is None:
                continue
            ticket.products = [p for p in ticket.products if p[0] in product_codes]
            known.add(ticket.reference)
            batch.append(ticket)
            if len(batch) >= BATCH_SIZE:
                flush()
        flush()


# ------------------------------------------------------------------------------ orchestration


@dataclass
class ImportReport:
    """Compteurs d'un import (aucun texte, aucune identité)."""

    dry_run: bool = False
    limit: int | None = None
    counters: Counter = field(default_factory=Counter)
    duration_seconds: float = 0.0
    rss_peak_mb: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "limit": self.limit,
            "duration_seconds": round(self.duration_seconds, 1),
            "rss_peak_mb": self.rss_peak_mb,
            "counters": dict(sorted(self.counters.items())),
        }


def _rss_mb() -> float | None:
    try:
        import psutil
    except ImportError:
        return None
    return round(psutil.Process().memory_info().rss / 1024 / 1024, 1)


def run_import(
    conn,
    pseudonymizer: Pseudonymizer,
    cipher: Cipher,
    *,
    input_dir: Path = DEFAULT_INPUT_DIR,
    seed: int = 42,
    limit: int | None = None,
    dry_run: bool = False,
) -> ImportReport:
    """Importe tout, dans l'ordre. ``dry_run`` : tout est exécuté puis annulé (``ROLLBACK``).

    Un essai exécute les vraies requêtes (les compteurs sont exacts, y compris les doublons
    détectés) dans une seule transaction qu'il annule : la base ne change pas, seuls les
    compteurs des identifiants générés avancent.
    """
    report = ImportReport(dry_run=dry_run, limit=limit)
    began = time.perf_counter()
    products_path = input_dir / "products.parquet"
    try:
        products = pq.read_table(products_path).to_pylist()
    except OSError as error:
        raise ImportInputError(f"fichier introuvable ou illisible : {products_path}") from error
    profiles = client_profiles(seed)
    peaks: list[float] = []

    def sample_memory() -> None:
        if (rss := _rss_mb()) is not None:
            peaks.append(rss)

    with conn.cursor() as cursor:
        # Verrou de session (survit aux COMMIT des lots), libéré à la fermeture de la connexion
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
        if not cursor.fetchone()[0]:
            raise ImportBusyError("un autre import est en cours sur cette base")
    try:
        with conn.cursor() as cursor:
            import_references(cursor, products, report.counters)
            import_clients(cursor, profiles, report.counters)
            import_requesters(cursor, profiles, pseudonymizer, cipher, report.counters)
            lookups = read_lookups(cursor, profiles)
        if not dry_run:
            conn.commit()  # les référentiels sont validés avant les gros lots
        import_tickets(
            conn,
            input_dir / "tickets.parquet",
            lookups,
            report.counters,
            limit=limit,
            commit_each_batch=not dry_run,
            on_batch=sample_memory,
        )
    except Exception:
        conn.rollback()
        raise
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    sample_memory()
    report.duration_seconds = time.perf_counter() - began
    report.rss_peak_mb = max(peaks) if peaks else None
    return report


IDENTITY_COLUMNS = ("nom", "prenom", "courriel", "telephone")


def fetch_identity(cursor, cipher: Cipher, pseudonym: str) -> dict[str, str] | None:
    """Identité (fictive) d'un demandeur, déchiffrée par l'application. ``None`` si absente.

    Ce que fait l'API pour afficher un demandeur à un technicien : lire les octets en base, puis
    les déchiffrer avec la clé de l'environnement. ``triage_readonly`` n'a pas accès à la table.
    """
    cursor.execute(
        f"SELECT {', '.join(IDENTITY_COLUMNS)} FROM identite_demandeur i "
        "JOIN demandeur d USING (id_demandeur) WHERE d.pseudonyme = %s",
        (pseudonym,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        column: cipher.decrypt(blob, f"{column}:{pseudonym}")
        for column, blob in zip(IDENTITY_COLUMNS, row, strict=True)
    }
