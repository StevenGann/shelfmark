import pytest

from app import db
from app.ipn import format_ipn, parse_ipn, validate_code
from app.repo import parts as repo
from app.repo.parts import DuplicatePartError, IPNExhausted


def test_format_ipn_pads_to_six_digits():
    assert format_ipn("ELEC", "PRT", 1) == "ELEC-PRT-000001"
    assert format_ipn("ELEC", "PRT", 999999) == "ELEC-PRT-999999"
    assert format_ipn("MECH", "ASM", 42) == "MECH-ASM-000042"


def test_format_ipn_refuses_out_of_range_sequences():
    for bad in (0, -1, 1000000):
        with pytest.raises(ValueError):
            format_ipn("ELEC", "PRT", bad)


def test_parse_ipn_round_trips():
    assert parse_ipn("ELEC-PRT-000001") == ("ELEC", "PRT", 1)
    assert parse_ipn("MECH-ASM-000042") == ("MECH", "ASM", 42)


def test_parse_ipn_rejects_malformed_shapes():
    for bad in (
        "elec-prt-000001",  # lowercase
        "E-PRT-000001",  # one-character code
        "ELECC-PRT-000001",  # five-character code
        "1ELC-PRT-000001",  # code starting with a digit
        "ELEC-PRT-0001",  # four-digit sequence
        "ELECPRT000001",  # missing dash
        "ELEC-PRT-000001 ",  # trailing whitespace
    ):
        with pytest.raises(ValueError):
            parse_ipn(bad)


def test_validate_code_trims_and_upper_cases():
    assert validate_code(" elec ") == "ELEC"
    assert validate_code("prt") == "PRT"


def test_validate_code_rejects_bad_codes():
    for bad in ("", "A", "ABCDE", "1ABC", "EL-C"):
        with pytest.raises(ValueError):
            validate_code(bad)


def test_two_pairs_get_sequence_one_each():
    conn = db.connect()
    try:
        elec = repo.create_part(conn, mpn="R-1", manufacturer="Acme")
        mech = repo.create_part(conn, mpn="R-2", manufacturer="Acme", domain_code="MECH")
        assert elec["ipn"] == "ELEC-PRT-000001"
        assert mech["ipn"] == "MECH-PRT-000001"
        assert elec["seq"] == 1
        assert mech["seq"] == 1
    finally:
        conn.close()


def test_same_pair_increments():
    conn = db.connect()
    try:
        ipns = [
            repo.create_part(conn, mpn=f"MPN-{i:03d}", manufacturer="Acme")["ipn"] for i in range(3)
        ]
        assert ipns == ["ELEC-PRT-000001", "ELEC-PRT-000002", "ELEC-PRT-000003"]
    finally:
        conn.close()


def test_deleting_the_highest_part_does_not_free_its_number():
    conn = db.connect()
    try:
        for i in range(3):
            repo.create_part(conn, mpn=f"MPN-{i:03d}", manufacturer="Acme")
        conn.execute("DELETE FROM part WHERE ipn = 'ELEC-PRT-000003'")
        conn.commit()
        part = repo.create_part(conn, mpn="MPN-100", manufacturer="Acme")
        assert part["ipn"] == "ELEC-PRT-000004"
    finally:
        conn.close()


def test_exhausted_pair_raises_and_writes_nothing():
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO ipn_counter (domain_code, type_code, last_value) "
            "VALUES ('ELEC', 'PRT', 999999)"
        )
        conn.commit()
        with pytest.raises(IPNExhausted):
            repo.create_part(conn, mpn="MPN-1", manufacturer="Acme")
        assert conn.execute("SELECT count(*) AS n FROM part").fetchone()["n"] == 0
    finally:
        conn.close()


def test_ipn_codes_are_immutable_under_update():
    conn = db.connect()
    try:
        part = repo.create_part(conn, mpn="LM358N", manufacturer="TI")
        updated = repo.update_part(conn, part["ipn"], mpn="LM358P", notes="revised")
        assert updated is not None
        assert updated["ipn"] == part["ipn"]
        assert updated["domain_code"] == part["domain_code"]
        assert updated["type_code"] == part["type_code"]
        assert updated["seq"] == part["seq"]
        assert updated["mpn"] == "LM358P"
    finally:
        conn.close()


def test_no_setter_can_change_the_codes():
    conn = db.connect()
    try:
        created = repo.create_part(conn, mpn="LM358N", manufacturer="TI")
        updated = repo.update_part(
            conn,
            created["ipn"],
            mpn="LM358P",
            manufacturer="TI",
            description="changed",
            category="changed",
            notes="changed",
            design_status="nrnd",
        )
        assert updated is not None
        for key in ("ipn", "domain_code", "type_code", "seq"):
            assert updated[key] == created[key]
    finally:
        conn.close()


def test_duplicate_create_does_not_consume_a_number():
    conn = db.connect()
    try:
        first = repo.create_part(conn, mpn="LM358N", manufacturer="TI")
        assert first["ipn"] == "ELEC-PRT-000001"
        with pytest.raises(DuplicatePartError) as exc:
            repo.create_part(conn, mpn="lm358n", manufacturer="TI")
        assert exc.value.ipn == "ELEC-PRT-000001"
        second = repo.create_part(conn, mpn="NE555", manufacturer="TI")
        assert second["ipn"] == "ELEC-PRT-000002"
    finally:
        conn.close()
