"""Repository functions for assembly revisions, explosions and builds (M8).

An assembly is a part that has ``assembly_revision`` rows. Each revision is an
append-only list of ``(component, quantity, refdes)`` lines; the current
revision is the highest ``id`` for the part. Building consumes the direct
components and produces the assembly as a ``receive`` move, in one
``BEGIN IMMEDIATE`` transaction so a shortfall writes nothing — the same
discipline as ``builds.py``.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from . import parts as parts_repo
from . import stock as stock_repo

MAX_DEPTH = 16


class AssemblyError(Exception):
    """An assembly operation cannot proceed."""


class AssemblyCycle(AssemblyError):
    """A part would contain itself, or nesting exceeds the walk limit."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class AssemblyShortage(AssemblyError):
    """A build cannot be covered; carries the operator-facing message."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class DuplicateLine(AssemblyError):
    """The same component appears twice with the same designator."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_revision(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "part_id": int(row["part_id"]),
        "label": row["label"],
        "note": row["note"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def _row_to_line(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "revision_id": int(row["revision_id"]),
        "component_id": int(row["component_id"]),
        "component_ipn": row["component_ipn"],
        "component_mpn": row["component_mpn"],
        "component_design_status": row["component_design_status"],
        "quantity": int(row["quantity"]),
        "refdes": row["refdes"],
        "note": row["note"],
        "created_at": row["created_at"],
    }


_LINE_SELECT = (
    "SELECT al.*, p.ipn AS component_ipn, p.mpn AS component_mpn, "
    "p.design_status AS component_design_status "
    "FROM assembly_line al "
    "JOIN part p ON p.id = al.component_id "
)


def _lines(conn: sqlite3.Connection, revision_id: int) -> list[dict]:
    rows = conn.execute(
        f"{_LINE_SELECT} WHERE al.revision_id = ? ORDER BY al.id", (revision_id,)
    ).fetchall()
    return [_row_to_line(r) for r in rows]


def get_revision(conn: sqlite3.Connection, revision_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM assembly_revision WHERE id = ?", (revision_id,)).fetchone()
    if row is None:
        return None
    revision = _row_to_revision(row)
    revision["lines"] = _lines(conn, revision_id)
    return revision


def list_revisions(conn: sqlite3.Connection, part_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM assembly_revision WHERE part_id = ? ORDER BY id DESC", (part_id,)
    ).fetchall()
    revisions = []
    for row in rows:
        revision = _row_to_revision(row)
        revision["lines"] = _lines(conn, int(row["id"]))
        revisions.append(revision)
    return revisions


def current_revision(conn: sqlite3.Connection, part_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM assembly_revision WHERE part_id = ? ORDER BY id DESC LIMIT 1", (part_id,)
    ).fetchone()
    if row is None:
        return None
    revision = _row_to_revision(row)
    revision["lines"] = _lines(conn, int(row["id"]))
    return revision


def _component_desc(conn: sqlite3.Connection, part_id: int) -> str:
    part = parts_repo.get_part_by_id(conn, part_id)
    return part["ipn"] if part is not None else f"part {part_id}"


def _contains(
    conn: sqlite3.Connection, start_part_id: int, target_part_id: int, depth: int
) -> bool:
    """Whether ``target_part_id`` sits anywhere under ``start_part_id``.

    Walks the current revision of each component depth-first. The depth budget
    is shared with :func:`explode`; exceeding it is an error, not a truncated
    answer.
    """
    if depth > MAX_DEPTH:
        raise AssemblyCycle(f"assembly nesting exceeds {MAX_DEPTH} levels")
    revision = current_revision(conn, start_part_id)
    if revision is None:
        return False
    for line in revision["lines"]:
        component_id = int(line["component_id"])
        if component_id == target_part_id:
            return True
        if _contains(conn, component_id, target_part_id, depth + 1):
            return True
    return False


def create_revision(
    conn: sqlite3.Connection,
    *,
    part_id: int,
    label: str,
    note: str | None,
    created_by: str,
    lines: list[dict],
) -> dict:
    """Create one assembly revision and its lines in a single transaction.

    ``lines`` are dicts of ``{"component_id": int, "quantity": int, "refdes":
    str | None}``. Cycles are refused here, on write, so the rule holds for the
    UI, the API and the CLI without three copies of it. Retired components are
    accepted and flagged on the line; nothing is blocked for obsolescence.
    """
    label = label.strip()
    if not label:
        raise ValueError("label is required")
    if not lines:
        raise ValueError("at least one line is required")
    part = parts_repo.get_part_by_id(conn, part_id)
    if part is None:
        raise ValueError(f"part not found: {part_id}")

    normalized: list[dict] = []
    seen: set[tuple[int, str]] = set()
    for line in lines:
        component_id = int(line["component_id"])
        quantity = int(line["quantity"])
        if quantity < 1:
            raise ValueError("quantity must be positive")
        refdes = line.get("refdes")
        if refdes is not None and not str(refdes).strip():
            refdes = None
        key = (component_id, refdes or "")
        if key in seen:
            raise DuplicateLine(
                f"{_component_desc(conn, component_id)} is listed more than once "
                f"with the same designator"
            )
        seen.add(key)

        component = parts_repo.get_part_by_id(conn, component_id)
        if component is None:
            raise ValueError(f"component not found: {component_id}")
        if component_id == part_id or _contains(conn, component_id, part_id, 0):
            raise AssemblyCycle(f"{part['ipn']} contains itself through {component['ipn']}")
        normalized.append({"component_id": component_id, "quantity": quantity, "refdes": refdes})

    now = _utc_now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-run the cycle check under the write lock. The pre-flight above reads
        # outside any transaction, so two writers adding A→B and B→A at the same
        # moment would each pass it and together close a loop that every later
        # explosion would recurse into.
        for line in normalized:
            if _contains(conn, int(line["component_id"]), part_id, 0):
                component = parts_repo.get_part_by_id(conn, int(line["component_id"]))
                name = component["ipn"] if component is not None else str(line["component_id"])
                raise AssemblyCycle(f"{part['ipn']} contains itself through {name}")

        cur = conn.execute(
            "INSERT INTO assembly_revision (part_id, label, note, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (part_id, label, note, created_by, now),
        )
        assert cur.lastrowid is not None
        revision_id = int(cur.lastrowid)
        for line in normalized:
            conn.execute(
                "INSERT INTO assembly_line "
                "(revision_id, component_id, quantity, refdes, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    revision_id,
                    line["component_id"],
                    line["quantity"],
                    line["refdes"],
                    line.get("note"),
                    now,
                ),
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    revision = get_revision(conn, revision_id)
    assert revision is not None
    return revision


def explode(conn: sqlite3.Connection, part_id: int, quantity: int) -> dict:
    """Return the leaf parts one unit needs, recursing through nested assemblies.

    A part with no assembly revision is itself a leaf. Writes nothing.
    """
    quantity = int(quantity)
    if quantity < 1:
        raise ValueError("quantity must be positive")

    totals: dict[int, int] = {}

    def walk(current_id: int, multiplier: int, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise AssemblyCycle(f"assembly nesting exceeds {MAX_DEPTH} levels")
        revision = current_revision(conn, current_id)
        if revision is None:
            totals[current_id] = totals.get(current_id, 0) + multiplier
            return
        for line in revision["lines"]:
            walk(int(line["component_id"]), multiplier * int(line["quantity"]), depth + 1)

    walk(part_id, quantity, 0)
    leaves = []
    for leaf_id in sorted(totals):
        part = parts_repo.get_part_by_id(conn, leaf_id)
        assert part is not None
        leaves.append({"ipn": part["ipn"], "mpn": part["mpn"], "quantity": totals[leaf_id]})
    return {"leaves": leaves}


def _draw(conn: sqlite3.Connection, part_id: int, required: int) -> list[tuple[str, int]]:
    """Largest stock first, like the build commit's fallback."""
    items = stock_repo.get_stock(conn, part_id)
    plan: list[tuple[str, int]] = []
    remaining = required
    for item in sorted(items, key=lambda i: -int(i["quantity"])):
        if remaining <= 0:
            break
        if int(item["quantity"]) <= 0:
            continue
        take = min(int(item["quantity"]), remaining)
        plan.append((item["location"], take))
        remaining -= take
    return plan


def _build_note(part: dict, revision: dict, quantity: int, note: str | None) -> str:
    text = f"built: assembly {part['ipn']} rev {revision['label']}, {quantity} units"
    if note and note.strip():
        text = f"{text} — {note.strip()}"
    return text


def build_assembly(
    conn: sqlite3.Connection,
    part_id: int,
    quantity: int,
    location: str,
    note: str | None,
    actor: str,
) -> dict:
    """Build ``quantity`` assemblies: consume direct components, produce the part.

    Pre-flights the cumulative demand (two lines may name one component) before
    writing anything, so a shortage rolls the whole build back and names the
    component. Production is a ``receive`` move whose note says so.
    """
    quantity = int(quantity)
    if quantity < 1:
        raise ValueError("quantity must be positive")
    location = stock_repo.collapse_location(location)
    if not location:
        raise ValueError("location is required")
    part = parts_repo.get_part_by_id(conn, part_id)
    if part is None:
        raise ValueError(f"part not found: {part_id}")
    obsolete_assembly = part["design_status"] in ("obsolete", "do-not-use")
    revision = current_revision(conn, part_id)
    if revision is None:
        raise AssemblyError(f"{part['ipn']} has no assembly revision")

    move_note = _build_note(part, revision, quantity, note)

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Cumulative demand across lines naming the same component.
        needed: dict[int, int] = {}
        for line in revision["lines"]:
            component_id = int(line["component_id"])
            needed[component_id] = needed.get(component_id, 0) + int(line["quantity"]) * quantity

        for component_id, required in needed.items():
            on_hand = stock_repo.total_on_hand(conn, component_id)
            if on_hand < required:
                component = parts_repo.get_part_by_id(conn, component_id)
                name = component["ipn"] if component is not None else str(component_id)
                raise AssemblyShortage(
                    f"{name}: need {required}, have {on_hand} — {required - on_hand} short"
                )

        moves: list[dict] = []
        for component_id, required in needed.items():
            for loc, take in _draw(conn, component_id, required):
                stock_repo.apply_move(conn, component_id, loc, "consume", take, move_note, actor)
                moves.append(
                    {"kind": "consume", "part_id": component_id, "location": loc, "quantity": take}
                )

        stock_repo.apply_move(conn, part_id, location, "receive", quantity, move_note, actor)
        moves.append(
            {"kind": "receive", "part_id": part_id, "location": location, "quantity": quantity}
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise

    return {
        "moves": moves,
        "produced": {"ipn": part["ipn"], "quantity": quantity, "location": location},
        "obsolete_assembly": obsolete_assembly,
    }
