"""Assembly revisions, explosions and builds (M8)."""

from app import db
from app.repo import stock as stock_repo


def _part(client, mpn, manufacturer, design_status="active"):
    return client.post(
        "/api/parts",
        json={"mpn": mpn, "manufacturer": manufacturer, "design_status": design_status},
    ).json()


def _receive(part, location, quantity):
    conn = db.connect()
    try:
        stock_repo.record_move(conn, int(part["id"]), location, "receive", quantity, None, "t")
    finally:
        conn.close()


def _assembly(client, ipn, label, lines, note=None):
    body = {"label": label, "lines": lines}
    if note is not None:
        body["note"] = note
    return client.post(f"/api/parts/{ipn}/assembly", json=body)


def _build(client, ipn, quantity, location, note=None):
    body = {"quantity": quantity, "location": location}
    if note is not None:
        body["note"] = note
    return client.post(f"/api/parts/{ipn}/assembly/build", json=body)


def _moves(conn, part_id):
    return conn.execute(
        "SELECT sm.* FROM stock_move sm "
        "JOIN stock_item si ON si.id = sm.stock_item_id "
        "WHERE si.part_id = ? ORDER BY sm.id",
        (part_id,),
    ).fetchall()


def test_creating_a_revision_stores_and_returns_its_lines(client):
    assembly = _part(client, "ASSY-1", "Acme")
    r1 = _part(client, "RES-1", "Yageo")
    r2 = _part(client, "CAP-1", "Murata")

    created = _assembly(
        client,
        assembly["ipn"],
        "A",
        [
            {"component_ipn": r1["ipn"], "quantity": 2, "refdes": "R1,R2"},
            {"component_ipn": r2["ipn"], "quantity": 1},
        ],
    )
    assert created.status_code == 201
    body = created.json()
    assert body["label"] == "A"
    by_ipn = {line["component_ipn"]: line for line in body["lines"]}
    assert set(by_ipn) == {r1["ipn"], r2["ipn"]}
    assert by_ipn[r1["ipn"]]["quantity"] == 2
    assert by_ipn[r1["ipn"]]["refdes"] == "R1,R2"


def test_second_revision_is_current_and_first_stays_readable(client):
    assembly = _part(client, "ASSY-2", "Acme")
    c1 = _part(client, "RES-2", "Yageo")

    first = _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 1}])
    assert first.status_code == 201
    second = _assembly(client, assembly["ipn"], "B", [{"component_ipn": c1["ipn"], "quantity": 3}])
    assert second.status_code == 201

    got = client.get(f"/api/parts/{assembly['ipn']}/assembly").json()
    assert got["current_revision"]["label"] == "B"
    assert len(got["revisions"]) == 2
    labels = [r["label"] for r in got["revisions"]]
    assert labels == ["B", "A"]
    for revision in got["revisions"]:
        assert revision["lines"], revision["label"]


def test_quantity_zero_and_negative_are_422(client):
    assembly = _part(client, "ASSY-3", "Acme")
    c1 = _part(client, "RES-3", "Yageo")

    zero = _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 0}])
    assert zero.status_code == 422
    negative = _assembly(
        client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": -1}]
    )
    assert negative.status_code == 422


def test_a_part_cannot_contain_itself(client):
    assembly = _part(client, "ASSY-4", "Acme")

    refused = _assembly(
        client, assembly["ipn"], "A", [{"component_ipn": assembly["ipn"], "quantity": 1}]
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "assembly_cycle"


def test_a_b_a_is_refused_with_assembly_cycle(client):
    a = _part(client, "ASSY-5A", "Acme")
    b = _part(client, "ASSY-5B", "Acme")

    created = _assembly(client, a["ipn"], "A", [{"component_ipn": b["ipn"], "quantity": 1}])
    assert created.status_code == 201
    refused = _assembly(client, b["ipn"], "A", [{"component_ipn": a["ipn"], "quantity": 1}])
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "assembly_cycle"


def test_a_chain_longer_than_sixteen_is_refused(client):
    parts = [_part(client, f"CHAIN-{i}", "Acme") for i in range(18)]
    for i in range(17):
        r = _assembly(
            client, parts[i]["ipn"], "A", [{"component_ipn": parts[i + 1]["ipn"], "quantity": 1}]
        )
        assert r.status_code == 201, i

    refused = _assembly(
        client, parts[17]["ipn"], "A", [{"component_ipn": parts[0]["ipn"], "quantity": 1}]
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "assembly_cycle"


def test_same_component_twice_with_different_refdes_is_allowed_same_refdes_409(client):
    assembly = _part(client, "ASSY-6", "Acme")
    c1 = _part(client, "RES-6", "Yageo")

    ok = _assembly(
        client,
        assembly["ipn"],
        "A",
        [
            {"component_ipn": c1["ipn"], "quantity": 1, "refdes": "R1"},
            {"component_ipn": c1["ipn"], "quantity": 1, "refdes": "R2"},
        ],
    )
    assert ok.status_code == 201

    dup = _assembly(
        client,
        assembly["ipn"],
        "B",
        [
            {"component_ipn": c1["ipn"], "quantity": 1, "refdes": "R1"},
            {"component_ipn": c1["ipn"], "quantity": 1, "refdes": "R1"},
        ],
    )
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "duplicate_line"


def test_an_obsolete_component_is_accepted_and_flagged(client):
    assembly = _part(client, "ASSY-7", "Acme")
    obsolete = _part(client, "OLD-7", "Yageo", design_status="obsolete")

    created = _assembly(
        client, assembly["ipn"], "A", [{"component_ipn": obsolete["ipn"], "quantity": 1}]
    )
    assert created.status_code == 201
    assert created.json()["lines"][0]["component_design_status"] == "obsolete"

    got = client.get(f"/api/parts/{assembly['ipn']}/assembly").json()
    assert got["current_revision"]["lines"][0]["component_design_status"] == "obsolete"


def test_build_consumes_and_produces(client):
    assembly = _part(client, "ASSY-8", "Acme")
    c1 = _part(client, "RES-8", "Yageo")
    c2 = _part(client, "CAP-8", "Murata")
    _receive(c1, "Bin A", 30)
    _receive(c2, "Bin B", 40)

    _assembly(
        client,
        assembly["ipn"],
        "A",
        [
            {"component_ipn": c1["ipn"], "quantity": 2},
            {"component_ipn": c2["ipn"], "quantity": 3},
        ],
    )

    built = _build(client, assembly["ipn"], 10, "Finished Bin")
    assert built.status_code == 200
    assert built.json()["produced"]["quantity"] == 10

    conn = db.connect()
    try:
        assert stock_repo.total_on_hand(conn, int(c1["id"])) == 10
        assert stock_repo.total_on_hand(conn, int(c2["id"])) == 10
        assert stock_repo.total_on_hand(conn, int(assembly["id"])) == 10
    finally:
        conn.close()


def test_every_affected_stock_item_satisfies_ledger_invariant(client):
    assembly = _part(client, "ASSY-9", "Acme")
    c1 = _part(client, "RES-9", "Yageo")
    _receive(c1, "Bin A", 20)

    _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 2}])
    assert _build(client, assembly["ipn"], 5, "Finished Bin").status_code == 200

    conn = db.connect()
    try:
        for part in (c1, assembly):
            for item in stock_repo.get_stock(conn, int(part["id"])):
                ledger = sum(
                    m["delta"]
                    for m in _moves(conn, int(part["id"]))
                    if m["stock_item_id"] == item["id"]
                )
                assert item["quantity"] == ledger
    finally:
        conn.close()


def test_shortage_names_component_required_and_on_hand_and_writes_nothing(client):
    assembly = _part(client, "ASSY-10", "Acme")
    c1 = _part(client, "RES-10", "Yageo")
    _receive(c1, "Bin A", 1)

    _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 2}])
    refused = _build(client, assembly["ipn"], 1, "Finished Bin")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "shortage"
    message = refused.json()["detail"]["message"]
    assert c1["ipn"] in message
    assert "need 2, have 1" in message

    conn = db.connect()
    try:
        assert stock_repo.total_on_hand(conn, int(c1["id"])) == 1
        assert stock_repo.total_on_hand(conn, int(assembly["id"])) == 0
    finally:
        conn.close()


def test_two_lines_naming_one_component_are_preflighted_cumulatively(client):
    assembly = _part(client, "ASSY-11", "Acme")
    c1 = _part(client, "RES-11", "Yageo")
    _receive(c1, "Bin A", 11)

    _assembly(
        client,
        assembly["ipn"],
        "A",
        [
            {"component_ipn": c1["ipn"], "quantity": 5, "refdes": "R1"},
            {"component_ipn": c1["ipn"], "quantity": 7, "refdes": "R2"},
        ],
    )

    refused = _build(client, assembly["ipn"], 1, "Finished Bin")
    assert refused.status_code == 409
    assert "need 12, have 11" in refused.json()["detail"]["message"]


def test_building_an_obsolete_assembly_succeeds_and_flags_production(client):
    assembly = _part(client, "ASSY-12", "Acme")
    c1 = _part(client, "RES-12", "Yageo")
    _receive(c1, "Bin A", 5)

    _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 1}])
    client.patch(f"/api/parts/{assembly['ipn']}", json={"design_status": "obsolete"})

    built = _build(client, assembly["ipn"], 1, "Finished Bin")
    assert built.status_code == 200

    conn = db.connect()
    try:
        receive = [m for m in _moves(conn, int(assembly["id"])) if m["kind"] == "receive"]
        assert len(receive) == 1
        assert int(receive[0]["obsolete_part"]) == 1
    finally:
        conn.close()


def test_a_nested_assembly_consumes_the_subassembly_as_opaque_stock(client):
    sub = _part(client, "SUB-13", "Acme")
    leaf = _part(client, "LEAF-13", "Yageo")
    top = _part(client, "TOP-13", "Acme")

    _assembly(client, sub["ipn"], "A", [{"component_ipn": leaf["ipn"], "quantity": 2}])
    _assembly(client, top["ipn"], "A", [{"component_ipn": sub["ipn"], "quantity": 1}])

    _receive(sub, "Sub Bin", 5)
    built = _build(client, top["ipn"], 1, "Finished Bin")
    assert built.status_code == 200

    conn = db.connect()
    try:
        assert stock_repo.total_on_hand(conn, int(sub["id"])) == 4
        assert stock_repo.total_on_hand(conn, int(top["id"])) == 1
        assert stock_repo.total_on_hand(conn, int(leaf["id"])) == 0
    finally:
        conn.close()


def test_exploding_a_nested_assembly_returns_leaf_totals(client):
    c1 = _part(client, "RES-14", "Yageo")
    c2 = _part(client, "CAP-14", "Murata")
    sub = _part(client, "SUB-14", "Acme")
    top = _part(client, "TOP-14", "Acme")

    _assembly(
        client,
        sub["ipn"],
        "A",
        [{"component_ipn": c1["ipn"], "quantity": 2}, {"component_ipn": c2["ipn"], "quantity": 1}],
    )
    _assembly(
        client,
        top["ipn"],
        "A",
        [{"component_ipn": sub["ipn"], "quantity": 3}, {"component_ipn": c1["ipn"], "quantity": 1}],
    )

    exploded = client.get(f"/api/parts/{top['ipn']}/assembly/explode", params={"quantity": 1})
    assert exploded.status_code == 200
    leaves = {leaf["ipn"]: leaf["quantity"] for leaf in exploded.json()["leaves"]}
    assert leaves == {c1["ipn"]: 7, c2["ipn"]: 3}


def test_exploding_writes_nothing(client):
    c1 = _part(client, "RES-15", "Yageo")
    top = _part(client, "TOP-15", "Acme")
    _assembly(client, top["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 2}])

    conn = db.connect()
    try:
        before = conn.execute("SELECT count(*) AS n FROM stock_move").fetchone()["n"]
    finally:
        conn.close()

    client.get(f"/api/parts/{top['ipn']}/assembly/explode")

    conn = db.connect()
    try:
        after = conn.execute("SELECT count(*) AS n FROM stock_move").fetchone()["n"]
        assert after == before
    finally:
        conn.close()


def test_a_build_with_a_note_records_it_on_every_move(client):
    assembly = _part(client, "ASSY-16", "Acme")
    c1 = _part(client, "RES-16", "Yageo")
    _receive(c1, "Bin A", 5)

    _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 1}])
    built = _build(client, assembly["ipn"], 1, "Finished Bin", note="rma rebuild")
    assert built.status_code == 200

    conn = db.connect()
    try:
        consume_moves = [m for m in _moves(conn, int(c1["id"])) if m["kind"] == "consume"]
        assert consume_moves
        for move in consume_moves:
            assert "rma rebuild" in (move["note"] or "")
        for move in _moves(conn, int(assembly["id"])):
            assert "rma rebuild" in (move["note"] or "")
    finally:
        conn.close()


def test_api_assembly_create_build_and_explode_round_trip_and_404(client):
    assert client.get("/api/parts/SK-99999/assembly").status_code == 404
    assert (
        client.post("/api/parts/SK-99999/assembly", json={"label": "A", "lines": []}).status_code
        == 404
    )
    assert client.get("/api/parts/SK-99999/assembly/explode").status_code == 404
    assert (
        client.post(
            "/api/parts/SK-99999/assembly/build",
            json={"quantity": 1, "location": "Bin"},
        ).status_code
        == 404
    )

    assembly = _part(client, "ASSY-17", "Acme")
    c1 = _part(client, "RES-17", "Yageo")
    _receive(c1, "Bin A", 10)

    created = _assembly(client, assembly["ipn"], "A", [{"component_ipn": c1["ipn"], "quantity": 2}])
    assert created.status_code == 201

    built = _build(client, assembly["ipn"], 3, "Finished Bin")
    assert built.status_code == 200
    assert built.json()["produced"] == {
        "ipn": assembly["ipn"],
        "quantity": 3,
        "location": "Finished Bin",
    }

    exploded = client.get(f"/api/parts/{assembly['ipn']}/assembly/explode", params={"quantity": 3})
    assert exploded.status_code == 200
    assert exploded.json()["leaves"] == [{"ipn": c1["ipn"], "mpn": c1["mpn"], "quantity": 6}]
