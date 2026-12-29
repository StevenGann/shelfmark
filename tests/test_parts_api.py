def _create(client, mpn="LM358N", manufacturer="TI", **extra):
    payload = {"mpn": mpn, "manufacturer": manufacturer, **extra}
    r = client.post("/api/parts", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_read_list_patch(client):
    part = _create(client)
    assert part["ipn"] == "ELEC-PRT-000001"
    assert part["domain_code"] == "ELEC"
    assert part["type_code"] == "PRT"
    assert part["seq"] == 1
    assert part["mpn"] == "LM358N"
    assert part["mpn_norm"] == "LM358N"
    assert part["design_status"] == "active"

    got = client.get(f"/api/parts/{part['ipn']}")
    assert got.status_code == 200
    assert got.json()["ipn"] == "ELEC-PRT-000001"

    listed = client.get("/api/parts").json()
    assert listed["total"] == 1
    assert listed["items"][0]["ipn"] == "ELEC-PRT-000001"

    patched = client.patch(f"/api/parts/{part['ipn']}", json={"description": "dual op-amp"})
    assert patched.status_code == 200
    assert patched.json()["description"] == "dual op-amp"
    assert patched.json()["ipn"] == "ELEC-PRT-000001"


def test_create_with_chosen_codes(client):
    part = _create(client, mpn="LM358N", manufacturer="TI", domain_code="MECH", type_code="ASM")
    assert part["ipn"] == "MECH-ASM-000001"
    assert part["domain_code"] == "MECH"
    assert part["type_code"] == "ASM"


def test_create_normalises_lowercase_codes(client):
    part = _create(client, mpn="LM358N", manufacturer="TI", domain_code="elec")
    assert part["domain_code"] == "ELEC"
    assert part["ipn"] == "ELEC-PRT-000001"


def test_create_with_bad_code_returns_422_and_writes_nothing(client):
    r = client.post(
        "/api/parts", json={"mpn": "LM358N", "manufacturer": "TI", "domain_code": "1LEC"}
    )
    assert r.status_code == 422
    assert client.get("/api/parts").json()["total"] == 0


def test_patch_cannot_change_ipn(client):
    part = _create(client)
    patched = client.patch(
        f"/api/parts/{part['ipn']}", json={"ipn": "ELEC-PRT-999999", "notes": "nope"}
    )
    assert patched.status_code == 200
    assert patched.json()["ipn"] == "ELEC-PRT-000001"


def test_duplicate_returns_409_with_existing_ipn(client):
    _create(client)
    r = client.post("/api/parts", json={"mpn": "lm358n", "manufacturer": "TI"})
    assert r.status_code == 409
    assert r.json()["detail"]["ipn"] == "ELEC-PRT-000001"


def test_missing_returns_404(client):
    r = client.get("/api/parts/ELEC-PRT-999999")
    assert r.status_code == 404
    r = client.patch("/api/parts/ELEC-PRT-999999", json={"description": "x"})
    assert r.status_code == 404


def test_invalid_create_returns_422(client):
    r = client.post("/api/parts", json={"mpn": "LM358N"})
    assert r.status_code == 422


def test_exhausted_pair_returns_409(client):
    from app import db

    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO ipn_counter (domain_code, type_code, last_value) "
            "VALUES ('ELEC', 'PRT', 999999)"
        )
        conn.commit()
    finally:
        conn.close()
    r = client.post("/api/parts", json={"mpn": "LM358N", "manufacturer": "TI"})
    assert r.status_code == 409
    assert client.get("/api/parts").json()["total"] == 0


def test_domain_and_type_filters(client):
    _create(client, mpn="R-1", manufacturer="Acme")
    _create(client, mpn="R-2", manufacturer="Acme", domain_code="MECH")
    _create(client, mpn="R-3", manufacturer="Acme", type_code="ASM")

    elec = client.get("/api/parts", params={"domain": "ELEC"}).json()
    assert elec["total"] == 2

    mech = client.get("/api/parts", params={"domain": "MECH"}).json()
    assert mech["total"] == 1
    assert mech["items"][0]["ipn"] == "MECH-PRT-000001"

    asm = client.get("/api/parts", params={"type": "ASM"}).json()
    assert asm["total"] == 1
    assert asm["items"][0]["ipn"] == "ELEC-ASM-000001"


def test_ipn_codes_endpoint_lists_pair_and_suggestions(client):
    _create(client, mpn="LM358N", manufacturer="TI")
    got = client.get("/api/ipn/codes")
    assert got.status_code == 200
    body = got.json()
    assert "ELEC" in body["suggested"]["domains"]
    assert "PRT" in body["suggested"]["types"]
    assert body["in_use"] == [
        {"domain_code": "ELEC", "type_code": "PRT", "parts": 1, "last_value": 1}
    ]


def test_pagination_totals(client):
    for i in range(5):
        _create(client, mpn=f"MPN-{i}", manufacturer="Acme")
    page = client.get("/api/parts", params={"limit": 2, "offset": 0}).json()
    assert page["total"] == 5
    assert page["limit"] == 2
    assert page["offset"] == 0
    assert len(page["items"]) == 2

    last = client.get("/api/parts", params={"limit": 2, "offset": 4}).json()
    assert len(last["items"]) == 1


def test_search_and_category_filter(client):
    _create(client, mpn="NE555", manufacturer="TI", description="timer", category="IC")
    _create(client, mpn="LM358N", manufacturer="TI", description="op-amp", category="IC")
    _create(client, mpn="RES-10K", manufacturer="Yageo", description="resistor", category="R")

    found = client.get("/api/parts", params={"q": "timer"}).json()
    assert found["total"] == 1
    assert found["items"][0]["mpn"] == "NE555"

    ics = client.get("/api/parts", params={"category": "IC"}).json()
    assert ics["total"] == 2


def test_merchant_urls_are_validated_and_updated_atomically(client):
    urls = ["https://store.example/2", "http://shop.example/1"]
    part = _create(client, merchant_urls=urls)
    assert part["merchant_urls"] == urls
    path = f"/api/parts/{part['ipn']}"
    assert client.patch(path, json={"notes": "keep"}).json()["merchant_urls"] == urls
    for bad in ("javascript:alert(1)", "/relative", "https://", "https://bad host"):
        response = client.patch(path, json={"merchant_urls": [urls[0], bad], "notes": "discard"})
        assert response.status_code == 422
    saved = client.get(path).json()
    assert saved["notes"] == "keep"
    assert saved["merchant_urls"] == urls
    assert client.patch(path, json={"merchant_urls": []}).json()["merchant_urls"] == []
