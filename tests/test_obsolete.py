"""Obsolete-part flags (M8): never block, always flag."""

from app import db
from app.repo import parts as parts_repo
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


def _csv(headers, rows):
    out = [",".join(headers)]
    for row in rows:
        out.append(",".join(str(c) for c in row))
    return "\n".join(out).encode()


def _project(client, name="sk-sensor"):
    return client.post("/api/projects", json={"name": name}).json()


def _import(client, project_id, label, data):
    return client.post(
        f"/api/projects/{project_id}/boms",
        data={"label": label},
        files={"file": ("BOM.csv", data, "text/csv")},
    )


def _moves(conn, part_id):
    return conn.execute(
        "SELECT sm.* FROM stock_move sm "
        "JOIN stock_item si ON si.id = sm.stock_item_id "
        "WHERE si.part_id = ? ORDER BY sm.id",
        (part_id,),
    ).fetchall()


def _receive_move(client, ipn, location, quantity, note=None):
    body = {"location": location, "kind": "receive", "quantity": quantity}
    if note is not None:
        body["note"] = note
    return client.post(f"/api/parts/{ipn}/stock/moves", json=body)


def test_receiving_an_obsolete_part_succeeds_and_sets_the_flag(client):
    part = _part(client, "LM358N", "TI", design_status="obsolete")

    received = _receive_move(client, part["ipn"], "Bin A", 10)
    assert received.status_code == 201

    conn = db.connect()
    try:
        move = _moves(conn, int(part["id"]))[0]
        assert int(move["obsolete_part"]) == 1
        assert stock_repo.total_on_hand(conn, int(part["id"])) == 10
    finally:
        conn.close()


def test_receiving_a_do_not_use_part_sets_the_flag(client):
    part = _part(client, "NE555", "TI", design_status="do-not-use")

    received = _receive_move(client, part["ipn"], "Bin A", 10)
    assert received.status_code == 201

    conn = db.connect()
    try:
        assert int(_moves(conn, int(part["id"]))[0]["obsolete_part"]) == 1
    finally:
        conn.close()


def test_draining_succeeds_and_only_receipts_are_flagged(client):
    part = _part(client, "LM358N", "TI")
    _receive(part, "Bin A", 20)
    client.patch(f"/api/parts/{part['ipn']}", json={"design_status": "obsolete"})

    conn = db.connect()
    try:
        pid = int(part["id"])
        stock_repo.record_move(conn, pid, "Bin A", "consume", 5, None, "t")
        stock_repo.record_move(conn, pid, "Bin A", "scrap", 2, None, "t")
        stock_repo.move_between(conn, pid, "Bin A", "Bin B", 3, "t")
        stock_repo.record_move(conn, pid, "Bin B", "adjust", 4, None, "t")
        assert (
            conn.execute("SELECT count(*) AS n FROM stock_move WHERE obsolete_part = 1").fetchone()[
                "n"
            ]
            == 0
        )

        stock_repo.record_move(conn, pid, "Bin B", "receive", 2, None, "t")
        assert (
            conn.execute("SELECT count(*) AS n FROM stock_move WHERE obsolete_part = 1").fetchone()[
                "n"
            ]
            == 1
        )
    finally:
        conn.close()


def test_a_receipt_records_the_reason_or_a_placeholder(client):
    part = _part(client, "LM358N", "TI", design_status="obsolete")

    _receive_move(client, part["ipn"], "Bin A", 5)
    _receive_move(client, part["ipn"], "Bin B", 5, note="repair stock")

    conn = db.connect()
    try:
        moves = _moves(conn, int(part["id"]))
        assert {m["note"] for m in moves} == {"(no reason given)", "repair stock"}
    finally:
        conn.close()


def test_bom_revision_matching_obsolete_parts_is_created_and_bannered(user_client, client):
    _part(client, "LM358N", "TI", design_status="obsolete")
    _part(client, "NE555", "TI", design_status="do-not-use")
    project = _project(client)
    data = _csv(
        ["Reference", "MPN", "Manufacturer"],
        [["U1", "LM358N", "TI"], ["U2", "NE555", "TI"]],
    )

    imported = _import(client, project["id"], "rev A", data)
    assert imported.status_code == 201
    revision_id = imported.json()["revision_id"]

    page = user_client.get(f"/revisions/{revision_id}")
    assert page.status_code == 200
    assert "retired parts" in page.text
    assert "ELEC-PRT-000001" in page.text
    assert "ELEC-PRT-000002" in page.text


def test_a_clean_revision_page_shows_no_banner(user_client, client):
    _part(client, "LM358N", "TI")
    project = _project(client)
    data = _csv(["Reference", "MPN", "Manufacturer"], [["U1", "LM358N", "TI"]])

    imported = _import(client, project["id"], "rev A", data)
    assert imported.status_code == 201
    revision_id = imported.json()["revision_id"]

    page = user_client.get(f"/revisions/{revision_id}")
    assert page.status_code == 200
    assert "retired parts" not in page.text


def test_a_build_plan_over_obsolete_lines_warns_and_still_commits(user_client, client):
    part = _part(client, "LM358N", "TI", design_status="obsolete")
    _receive(part, "Bin A", 10)
    project = _project(client)
    imported = _import(
        client,
        project["id"],
        "rev A",
        _csv(["Reference", "MPN", "Manufacturer"], [["U1", "LM358N", "TI"]]),
    )
    revision_id = imported.json()["revision_id"]

    planned = client.post(
        f"/api/projects/{project['id']}/boms/{revision_id}/builds",
        json={"boards": 10},
    )
    assert planned.status_code == 201
    build_id = planned.json()["id"]

    page = user_client.get(f"/builds/{build_id}")
    assert page.status_code == 200
    assert "retired parts" in page.text

    committed = client.post(f"/api/builds/{build_id}/commit")
    assert committed.status_code == 200


def test_checkbox_sets_obsolete_and_clearing_sets_active(user_client):
    conn = db.connect()
    try:
        part = parts_repo.create_part(conn, mpn="LM358N", manufacturer="TI")
    finally:
        conn.close()

    r = user_client.post(
        f"/parts/{part['ipn']}",
        data={"mpn": "LM358N", "manufacturer": "TI", "design_status": "active", "obsolete": "on"},
        follow_redirects=True,
    )
    assert r.status_code == 200

    conn = db.connect()
    try:
        assert parts_repo.get_part(conn, part["ipn"])["design_status"] == "obsolete"
        user_client.post(
            f"/parts/{part['ipn']}",
            data={"mpn": "LM358N", "manufacturer": "TI", "design_status": "obsolete"},
            follow_redirects=True,
        )
        assert parts_repo.get_part(conn, part["ipn"])["design_status"] == "active"
    finally:
        conn.close()


def test_nrnd_survives_a_round_trip_through_the_form(user_client):
    conn = db.connect()
    try:
        part = parts_repo.create_part(conn, mpn="LM358N", manufacturer="TI", design_status="nrnd")
    finally:
        conn.close()

    r = user_client.post(
        f"/parts/{part['ipn']}",
        data={"mpn": "LM358N", "manufacturer": "TI", "design_status": "nrnd"},
        follow_redirects=True,
    )
    assert r.status_code == 200

    conn = db.connect()
    try:
        assert parts_repo.get_part(conn, part["ipn"])["design_status"] == "nrnd"
    finally:
        conn.close()


def test_parts_list_filters_to_obsolete_parts_only(client):
    _part(client, "LM358N", "TI")
    _part(client, "NE555", "TI", design_status="obsolete")
    _part(client, "LM358DR", "onsemi", design_status="do-not-use")

    conn = db.connect()
    try:
        items, total = parts_repo.list_parts(conn, q="", status="obsolete")
        assert total == 1
        assert [p["ipn"] for p in items] == ["ELEC-PRT-000002"]
        counts = {c["status"]: c["count"] for c in parts_repo.count_by_status(conn)}
        assert counts["obsolete"] == 1
        assert counts["do-not-use"] == 1
        assert counts["active"] == 1
    finally:
        conn.close()


def test_api_receive_on_obsolete_returns_the_flag(client):
    part = _part(client, "LM358N", "TI", design_status="obsolete")

    received = _receive_move(client, part["ipn"], "Bin A", 10)
    assert received.status_code == 201
    assert received.json()["obsolete"] is True

    conn = db.connect()
    try:
        assert int(_moves(conn, int(part["id"]))[0]["obsolete_part"]) == 1
    finally:
        conn.close()


def test_ui_and_api_paths_write_the_same_row(user_client, client):
    part = _part(client, "LM358N", "TI", design_status="obsolete")

    api = _receive_move(client, part["ipn"], "Bin A", 2)
    assert api.status_code == 201

    ui = user_client.post(
        f"/parts/{part['ipn']}/stock",
        data={"location": "Bin B", "quantity": "3", "kind": "receive", "note": ""},
        follow_redirects=True,
    )
    assert ui.status_code == 200

    conn = db.connect()
    try:
        moves = _moves(conn, int(part["id"]))
        assert len(moves) == 2
        for move in moves:
            assert int(move["obsolete_part"]) == 1
            assert move["note"] == "(no reason given)"
    finally:
        conn.close()


def test_a_receipt_for_an_active_part_writes_zero(client):
    part = _part(client, "LM358N", "TI")

    received = _receive_move(client, part["ipn"], "Bin A", 5)
    assert received.status_code == 201
    assert received.json()["obsolete"] is False

    conn = db.connect()
    try:
        assert int(_moves(conn, int(part["id"]))[0]["obsolete_part"]) == 0
    finally:
        conn.close()


def test_api_build_of_obsolete_assembly_returns_flag_and_succeeds(client):
    assembly = _part(client, "ASSY-X", "Acme")
    component = _part(client, "RES-X", "Yageo")
    _receive(component, "Bin A", 10)
    client.post(
        f"/api/parts/{assembly['ipn']}/assembly",
        json={
            "label": "A",
            "lines": [{"component_ipn": component["ipn"], "quantity": 2}],
        },
    )
    client.patch(f"/api/parts/{assembly['ipn']}", json={"design_status": "obsolete"})

    built = client.post(
        f"/api/parts/{assembly['ipn']}/assembly/build",
        json={"quantity": 1, "location": "Finished Bin"},
    )
    assert built.status_code == 200
    assert built.json()["obsolete_assembly"] is True

    conn = db.connect()
    try:
        receive = [m for m in _moves(conn, int(assembly["id"])) if m["kind"] == "receive"]
        assert len(receive) == 1
        assert int(receive[0]["obsolete_part"]) == 1
    finally:
        conn.close()


def test_no_endpoint_returns_409_for_an_obsolete_part(client):
    obsolete = _part(client, "LM358N", "TI", design_status="obsolete")
    assert _receive_move(client, obsolete["ipn"], "Bin A", 5).status_code == 201

    project = _project(client)
    imported = _import(
        client,
        project["id"],
        "rev A",
        _csv(["Reference", "MPN", "Manufacturer"], [["U1", "LM358N", "TI"]]),
    )
    assert imported.status_code == 201

    assembly = _part(client, "ASSY-Y", "Acme")
    created = client.post(
        f"/api/parts/{assembly['ipn']}/assembly",
        json={
            "label": "A",
            "lines": [{"component_ipn": obsolete["ipn"], "quantity": 1}],
        },
    )
    assert created.status_code == 201

    built = client.post(
        f"/api/parts/{assembly['ipn']}/assembly/build",
        json={"quantity": 1, "location": "Finished Bin"},
    )
    assert built.status_code == 200
