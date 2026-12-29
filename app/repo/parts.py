"""Plain repository functions over a sqlite3 connection.

No ORM: every function takes a connection, and the ones that write own their
transaction. The IPN allocation is a single transaction — read the counter,
increment it, insert the part, commit — so two concurrent creates cannot get
the same IPN.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from pydantic import AnyHttpUrl, ValidationError

from ..config import settings
from ..ipn import MAX_SEQ, SUGGESTED_DOMAINS, SUGGESTED_TYPES, format_ipn, validate_code
from ..mpn import normalise_mpn, normalise_value
from .catalog import _ensure_manufacturer

DESIGN_STATUSES = ("active", "nrnd", "obsolete", "do-not-use")

_ALLOWED_UPDATE_FIELDS = {
    "mpn",
    "manufacturer",
    "description",
    "category",
    "notes",
    "design_status",
    "package",
    "value",
}

_PART_COLUMNS = (
    "SELECT p.*, m.name AS manufacturer, m.website AS manufacturer_website, "
    "(SELECT json_group_array(url) FROM (SELECT url FROM part_link "
    "WHERE part_id = p.id AND kind = 'distributor' AND source = 'merchant' ORDER BY id)) "
    "AS merchant_urls"
)
_PART_SELECT = f"{_PART_COLUMNS} FROM part p JOIN manufacturer m ON m.id = p.manufacturer_id"


def _row_to_part(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "ipn": row["ipn"],
        "domain_code": row["domain_code"],
        "type_code": row["type_code"],
        "seq": row["seq"],
        "mpn": row["mpn"],
        "mpn_norm": row["mpn_norm"],
        "manufacturer_id": row["manufacturer_id"],
        "manufacturer": row["manufacturer"],
        "manufacturer_website": row["manufacturer_website"],
        "package": row["package"],
        "description": row["description"],
        "category": row["category"],
        "parameters_json": row["parameters_json"],
        "commodity_class_id": row["commodity_class_id"],
        "design_status": row["design_status"],
        "notes": row["notes"],
        "merchant_urls": json.loads(row["merchant_urls"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class DuplicatePartError(Exception):
    """A part with the same normalised MPN and manufacturer already exists."""

    def __init__(self, ipn: str) -> None:
        self.ipn = ipn
        super().__init__(f"duplicate part: {ipn}")


class IPNExhausted(Exception):
    """A (domain, type) pair has used its whole 000001-999999 sequence."""

    def __init__(self, domain: str, type_code: str) -> None:
        self.domain = domain
        self.type_code = type_code
        super().__init__(f"IPN sequence exhausted for {domain}-{type_code}")


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _merchant_links(urls: object) -> dict[str, str]:
    """Validate before writing and keep the first occurrence of each URL."""
    if not isinstance(urls, list):
        raise ValueError("Merchant URLs must be a list.")
    links = {}
    for index, raw in enumerate(urls, 1):
        url = raw.strip() if isinstance(raw, str) else ""
        if not url and isinstance(raw, str):
            continue
        error = f"Merchant URL {index} must be a valid http:// or https:// address."
        if not url.lower().startswith(("http://", "https://")) or any(
            ch.isspace() or ch == "\\" or ord(ch) < 32 for ch in url
        ):
            raise ValueError(error)
        try:
            parsed = AnyHttpUrl(url)
        except ValidationError as exc:
            raise ValueError(error) from exc
        if not parsed.host or parsed.username or parsed.password:
            raise ValueError(error)
        links[url] = parsed.host
    return links


def _replace_merchant_links(conn: sqlite3.Connection, part_id: int, links: dict[str, str]) -> None:
    """Run inside the part write transaction, leaving supplier links intact."""
    conn.execute(
        "DELETE FROM part_link WHERE part_id = ? AND kind = 'distributor' AND source = 'merchant'",
        (part_id,),
    )
    conn.executemany(
        "INSERT INTO part_link (part_id, kind, label, url, source) "
        "VALUES (?, 'distributor', ?, ?, 'merchant') "
        "ON CONFLICT (part_id, kind, url) DO NOTHING",
        [(part_id, host, url) for url, host in links.items()],
    )


def create_part(
    conn: sqlite3.Connection,
    *,
    mpn: str,
    manufacturer: str,
    description: str | None = None,
    category: str | None = None,
    notes: str | None = None,
    design_status: str = "active",
    domain_code: str | None = None,
    type_code: str | None = None,
    merchant_urls: list[str] | None = None,
) -> dict:
    links = _merchant_links(merchant_urls or [])
    mpn_norm = normalise_mpn(mpn)
    if design_status not in DESIGN_STATUSES:
        raise ValueError(f"invalid design_status: {design_status}")

    # Paths that do not ask (BOM import, label scan, seed) take the configured
    # pair; the codes are normalised and validated before anything is written,
    # so a bad code creates nothing.
    if domain_code is None:
        domain_code = settings.default_domain_code
    if type_code is None:
        type_code = settings.default_type_code
    domain = validate_code(domain_code, field="domain_code")
    type_c = validate_code(type_code, field="type_code")

    # BEGIN IMMEDIATE takes the write lock up front so the duplicate check and
    # the counter increment are atomic with the insert. Two concurrent creates
    # cannot receive the same number.
    conn.execute("BEGIN IMMEDIATE")
    try:
        manufacturer_id = _ensure_manufacturer(conn, manufacturer)
        existing = conn.execute(
            "SELECT ipn FROM part WHERE mpn_norm = ? AND manufacturer_id = ?",
            (mpn_norm, manufacturer_id),
        ).fetchone()
        if existing is not None:
            raise DuplicatePartError(existing["ipn"])

        # Insert the pair's counter row on first use, then read, increment and
        # write it in the same transaction.
        conn.execute(
            "INSERT INTO ipn_counter (domain_code, type_code, last_value) VALUES (?, ?, 0) "
            "ON CONFLICT (domain_code, type_code) DO NOTHING",
            (domain, type_c),
        )
        row = conn.execute(
            "SELECT last_value FROM ipn_counter WHERE domain_code = ? AND type_code = ?",
            (domain, type_c),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"ipn_counter is missing its {domain}-{type_c} row")
        next_value = int(row["last_value"]) + 1
        if next_value > MAX_SEQ:
            raise IPNExhausted(domain, type_c)
        ipn = format_ipn(domain, type_c, next_value)
        now = _utc_now()
        conn.execute(
            "UPDATE ipn_counter SET last_value = ? WHERE domain_code = ? AND type_code = ?",
            (next_value, domain, type_c),
        )
        insert = conn.execute(
            """
            INSERT INTO part (
                ipn, mpn, mpn_norm, manufacturer_id, description, category,
                design_status, notes, domain_code, type_code, seq, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ipn,
                mpn,
                mpn_norm,
                manufacturer_id,
                description,
                category,
                design_status,
                notes,
                domain,
                type_c,
                next_value,
                now,
                now,
            ),
        )
        if links:
            assert insert.lastrowid is not None
            _replace_merchant_links(conn, insert.lastrowid, links)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    part = get_part(conn, ipn)
    assert part is not None
    return part


def get_part(conn: sqlite3.Connection, ipn: str) -> dict | None:
    row = conn.execute(f"{_PART_SELECT} WHERE p.ipn = ?", (ipn,)).fetchone()
    return None if row is None else _row_to_part(row)


def get_part_by_id(conn: sqlite3.Connection, part_id: int) -> dict | None:
    row = conn.execute(f"{_PART_SELECT} WHERE p.id = ?", (part_id,)).fetchone()
    return None if row is None else _row_to_part(row)


def list_parts(
    conn: sqlite3.Connection,
    *,
    q: str,
    category: str | None = None,
    package: str | None = None,
    status: str | None = None,
    domain: str | None = None,
    type_code: str | None = None,
    limit: int = 50,
    offset: int = 0,
    sort: str | None = None,
) -> tuple[list[dict], int]:
    clauses: list[str] = []
    params: list[object] = []
    if q:
        like = f"%{q}%"
        clauses.append(
            "(p.ipn LIKE ? OR p.mpn LIKE ? OR p.mpn_norm LIKE ?"
            " OR m.name LIKE ? OR p.description LIKE ? OR p.package LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])
    if category is not None:
        clauses.append("p.category = ?")
        params.append(category)
    if package is not None:
        clauses.append("p.package = ?")
        params.append(package)
    if status is not None:
        clauses.append("p.design_status = ?")
        params.append(status)
    if domain is not None:
        clauses.append("p.domain_code = ?")
        params.append(domain)
    if type_code is not None:
        clauses.append("p.type_code = ?")
        params.append(type_code)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""

    total = conn.execute(
        f"SELECT count(*) AS n FROM part p JOIN manufacturer m ON m.id = p.manufacturer_id{where}",
        params,
    ).fetchone()
    order = "COALESCE(s.on_hand, 0) ASC, p.ipn ASC" if sort == "onhand" else "p.ipn ASC"
    rows = conn.execute(
        f"{_PART_COLUMNS}, "
        f"COALESCE(s.on_hand, 0) AS on_hand "
        f"FROM part p JOIN manufacturer m ON m.id = p.manufacturer_id "
        f"LEFT JOIN (SELECT part_id, SUM(quantity) AS on_hand FROM stock_item "
        f"GROUP BY part_id) s ON s.part_id = p.id"
        f"{where} ORDER BY {order} LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    parts = []
    for row in rows:
        part = _row_to_part(row)
        part["on_hand"] = int(row["on_hand"])
        parts.append(part)
    return parts, int(total["n"])


def update_part(conn: sqlite3.Connection, ipn: str, **fields: object) -> dict | None:
    current = get_part(conn, ipn)
    if current is None:
        return None

    links = _merchant_links(fields.pop("merchant_urls")) if "merchant_urls" in fields else None
    unknown = set(fields) - _ALLOWED_UPDATE_FIELDS
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")

    mpn = fields.get("mpn", current["mpn"])
    if "mpn" in fields:
        if not isinstance(mpn, str):
            raise ValueError("mpn must be a string")
        mpn_norm = normalise_mpn(mpn)
    else:
        mpn_norm = current["mpn_norm"]
    if "manufacturer" in fields:
        manufacturer = fields["manufacturer"]
        if not isinstance(manufacturer, str):
            raise ValueError("manufacturer must be a string")
        manufacturer_id = _ensure_manufacturer(conn, manufacturer)
    else:
        manufacturer_id = current["manufacturer_id"]
    if "design_status" in fields and fields["design_status"] not in DESIGN_STATUSES:
        raise ValueError(f"invalid design_status: {fields['design_status']}")

    existing = conn.execute(
        "SELECT ipn FROM part WHERE mpn_norm = ? AND manufacturer_id = ? AND ipn != ?",
        (mpn_norm, manufacturer_id, ipn),
    ).fetchone()
    if existing is not None:
        raise DuplicatePartError(existing["ipn"])

    setters: list[str] = []
    values: list[object] = []
    if "mpn" in fields:
        setters.append("mpn = ?")
        values.append(mpn)
        setters.append("mpn_norm = ?")
        values.append(mpn_norm)
    if "manufacturer" in fields:
        setters.append("manufacturer_id = ?")
        values.append(manufacturer_id)
    if "value" in fields:
        raw_value = fields["value"]
        if raw_value is not None and not isinstance(raw_value, str):
            raise ValueError("value must be a string")
        setters.append("value = ?")
        values.append(raw_value)
        setters.append("value_norm = ?")
        values.append(normalise_value(raw_value) if raw_value else None)
    for name in ("package", "description", "category", "notes", "design_status"):
        if name in fields:
            setters.append(f"{name} = ?")
            values.append(fields[name])
    if not setters and links is None:
        return current

    setters.append("updated_at = ?")
    values.append(_utc_now())
    values.append(ipn)
    with conn:
        conn.execute(f"UPDATE part SET {', '.join(setters)} WHERE ipn = ?", values)
        if links is not None and list(links) != current["merchant_urls"]:
            _replace_merchant_links(conn, current["id"], links)
    return get_part(conn, ipn)


def count_parts(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT count(*) AS n FROM part").fetchone()
    return int(row["n"])


def count_by_status(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT design_status, count(*) AS n FROM part GROUP BY design_status "
        "ORDER BY design_status"
    ).fetchall()
    return [{"status": row["design_status"], "count": int(row["n"])} for row in rows]


def ipn_codes(conn: sqlite3.Connection) -> dict:
    """The suggested vocabulary and every (domain, type) pair in use.

    ``in_use`` pairs are those carried by at least one part, joined to their
    counter row for the last allocated number. The suggested lists are the
    seeded starting vocabulary, not a closed enum.
    """
    rows = conn.execute(
        "SELECT p.domain_code, p.type_code, count(*) AS parts, "
        "COALESCE(c.last_value, 0) AS last_value "
        "FROM part p "
        "LEFT JOIN ipn_counter c ON c.domain_code = p.domain_code AND c.type_code = p.type_code "
        "GROUP BY p.domain_code, p.type_code "
        "ORDER BY p.domain_code, p.type_code"
    ).fetchall()
    in_use = [
        {
            "domain_code": row["domain_code"],
            "type_code": row["type_code"],
            "parts": int(row["parts"]),
            "last_value": int(row["last_value"]),
        }
        for row in rows
    ]
    return {
        "suggested": {"domains": list(SUGGESTED_DOMAINS), "types": list(SUGGESTED_TYPES)},
        "in_use": in_use,
    }
