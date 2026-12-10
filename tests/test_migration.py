import sqlite3
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "app" / "migrations"

_PRE_0005 = ("0001_init.sql", "0002_parts.sql", "0003_api_keys.sql", "0004_users.sql")


def _migrate_until(tmp_path, stop_name):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.execute("PRAGMA foreign_keys = ON")
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name == stop_name:
            break
        conn.executescript(path.read_text())
    conn.commit()
    return conn


def _fresh_db(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.execute("PRAGMA foreign_keys = ON")
    for name in _PRE_0005:
        conn.executescript((MIGRATIONS / name).read_text())
    return conn


def test_migration_backfills_manufacturers_and_keeps_every_ipn(tmp_path):
    conn = _fresh_db(tmp_path)
    conn.execute(
        "INSERT INTO part (ipn, mpn, mpn_norm, manufacturer, created_at, updated_at) "
        "VALUES ('SK-00001', 'LM358N', 'LM358N', 'TI', 'now', 'now')"
    )
    conn.execute(
        "INSERT INTO part (ipn, mpn, mpn_norm, manufacturer, created_at, updated_at) "
        "VALUES ('SK-00002', 'GRM155R71C104KA88D', 'GRM155R71C104KA88D', "
        "'Murata Electronics', 'now', 'now')"
    )
    conn.execute(
        "INSERT INTO part (ipn, mpn, mpn_norm, manufacturer, created_at, updated_at) "
        "VALUES ('SK-00003', 'NE555', 'NE555', 'TI', 'now', 'now')"
    )
    conn.commit()

    conn.executescript((MIGRATIONS / "0005_part_assets.sql").read_text())
    conn.commit()

    ipns = {row[0] for row in conn.execute("SELECT ipn FROM part")}
    assert ipns == {"SK-00001", "SK-00002", "SK-00003"}

    manufacturers = {row[0] for row in conn.execute("SELECT name FROM manufacturer")}
    assert manufacturers == {"TI", "Murata Electronics"}

    row = conn.execute(
        "SELECT m.name FROM part p JOIN manufacturer m ON m.id = p.manufacturer_id "
        "WHERE p.ipn = 'SK-00003'"
    ).fetchone()
    assert row[0] == "TI"

    distributors = {row[0] for row in conn.execute("SELECT name FROM distributor")}
    assert distributors == {"DigiKey", "Mouser", "LCSC", "TME", "Farnell", "Octopart"}
    conn.close()


def test_0012_applies_to_an_existing_database_and_leaves_rows_unchanged(tmp_path):
    conn = _migrate_until(tmp_path, "0012_assemblies.sql")

    conn.execute("INSERT INTO manufacturer (name, name_norm) VALUES ('TI', 'ti')")
    conn.execute(
        "INSERT INTO part (ipn, mpn, mpn_norm, manufacturer_id, design_status, "
        "created_at, updated_at) VALUES ('SK-00001', 'LM358N', 'LM358N', 1, "
        "'active', 'now', 'now')"
    )
    conn.execute(
        "INSERT INTO project (name, name_norm, created_at) VALUES ('sk-sensor', 'sk-sensor', 'now')"
    )
    conn.execute(
        "INSERT INTO bom_revision (project_id, label, source_filename, source_sha256, "
        "stored_path, line_count, imported_at, imported_by, note) "
        "VALUES (1, 'A', 'bom.csv', 'abc', NULL, 1, 'now', 't', 'hello')"
    )
    conn.execute(
        "INSERT INTO stock_item (part_id, location, location_norm, quantity, "
        "created_at, updated_at) VALUES (1, 'Bin A', 'bin a', 5, 'now', 'now')"
    )
    conn.execute(
        "INSERT INTO stock_move (stock_item_id, kind, delta, resulting_quantity, note, "
        "actor, created_at) VALUES (1, 'receive', 5, 5, 'seed', 't', 'now')"
    )
    conn.commit()

    conn.executescript((MIGRATIONS / "0012_assemblies.sql").read_text())
    conn.commit()

    part = conn.execute("SELECT ipn, mpn, design_status FROM part WHERE id = 1").fetchone()
    assert tuple(part) == ("SK-00001", "LM358N", "active")
    stock = conn.execute("SELECT location, quantity FROM stock_item WHERE part_id = 1").fetchone()
    assert tuple(stock) == ("Bin A", 5)
    move = conn.execute(
        "SELECT kind, delta, note, obsolete_part FROM stock_move WHERE id = 1"
    ).fetchone()
    assert tuple(move) == ("receive", 5, "seed", 0)
    revision = conn.execute("SELECT label, note FROM bom_revision WHERE id = 1").fetchone()
    assert tuple(revision) == ("A", "hello")
    conn.close()


def test_0013_migrates_sk_ipns_to_elec_prt_and_keeps_the_counter(tmp_path):
    conn = _migrate_until(tmp_path, "0013_ipn_codes.sql")
    conn.execute("INSERT INTO manufacturer (name, name_norm) VALUES ('TI', 'ti')")
    for n in (1, 2, 3):
        conn.execute(
            "INSERT INTO part (ipn, mpn, mpn_norm, manufacturer_id, design_status, "
            "created_at, updated_at) VALUES (?, ?, ?, 1, 'active', 'now', 'now')",
            (f"SK-0000{n}", f"MPN-{n}", f"MPN-{n}"),
        )
    conn.commit()

    conn.executescript((MIGRATIONS / "0013_ipn_codes.sql").read_text())
    conn.commit()

    rows = conn.execute("SELECT ipn, domain_code, type_code, seq FROM part ORDER BY seq").fetchall()
    assert [tuple(r) for r in rows] == [
        ("ELEC-PRT-000001", "ELEC", "PRT", 1),
        ("ELEC-PRT-000002", "ELEC", "PRT", 2),
        ("ELEC-PRT-000003", "ELEC", "PRT", 3),
    ]

    counter = conn.execute("SELECT domain_code, type_code, last_value FROM ipn_counter").fetchone()
    assert tuple(counter) == ("ELEC", "PRT", 3)

    from app.ipn import format_ipn

    assert format_ipn("ELEC", "PRT", 4) == "ELEC-PRT-000004"
    conn.close()
