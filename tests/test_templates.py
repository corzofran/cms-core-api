"""Endpoints 1 a 4 e invariantes de Template."""
from tests.conftest import create_document, create_template, new_key, template_body


def test_first_template_becomes_default(client):
    r = client.post("/api/v1/templates", json=template_body(is_default=False), headers=new_key())
    assert r.status_code == 201
    assert r.json()["is_default"] is True          # Invariante 2


def test_create_requires_idempotency_key(client):
    r = client.post("/api/v1/templates", json=template_body())
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_idempotency_replays_original_response(client):
    headers = {"Idempotency-Key": "same-key"}
    first = client.post("/api/v1/templates", json=template_body(), headers=headers)
    second = client.post("/api/v1/templates", json=template_body(), headers=headers)
    assert second.status_code == 201
    assert second.headers["Idempotent-Replayed"] == "true"
    assert second.json() == first.json()


def test_idempotency_key_reused_with_other_body(client):
    headers = {"Idempotency-Key": "same-key"}
    client.post("/api/v1/templates", json=template_body(name="Uno"), headers=headers)
    r = client.post("/api/v1/templates", json=template_body(name="Otro"), headers=headers)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_duplicate_name_is_409(client):
    create_template(client, name="Repetida")
    r = client.post("/api/v1/templates", json=template_body(name="Repetida"), headers=new_key())
    assert r.status_code == 409


def test_empty_metadata_contract_is_422(client):
    body = template_body()
    body["metadata_contract"] = []
    r = client.post("/api/v1/templates", json=body, headers=new_key())
    assert r.status_code == 422


def test_new_default_replaces_previous(client):
    first = create_template(client, name="Primera")
    second = create_template(client, name="Segunda", is_default=True)
    items = {t["template_id"]: t for t in client.get("/api/v1/templates").json()["items"]}
    assert items[first]["is_default"] is False
    assert items[second]["is_default"] is True


def test_list_with_cursor_pagination_and_filter(client):
    for i in range(5):
        create_template(client, name=f"Plantilla {i}")
    create_template(client, name="Plantilla CV", target_type="LANDING_CV")

    page1 = client.get("/api/v1/templates", params={"limit": 2, "target_type": "DEV_BLOG"}).json()
    page2 = client.get("/api/v1/templates", params={"limit": 2, "target_type": "DEV_BLOG",
                                                    "cursor": page1["next_cursor"]}).json()
    assert len(page1["items"]) == 2 and len(page2["items"]) == 2
    assert {t["template_id"] for t in page1["items"]}.isdisjoint({t["template_id"] for t in page2["items"]})
    assert all(t["target_type"] == "DEV_BLOG" for t in page1["items"] + page2["items"])


def test_update_immutable_fields_is_409(client):
    tid = create_template(client)
    body = template_body(name="Nuevo nombre", is_default=True)
    body.pop("target_type")
    body["allow_published_edit"] = True
    r = client.put(f"/api/v1/templates/{tid}", json=body)
    assert r.status_code == 409
    assert r.json()["error"]["details"]["field"] == "allow_published_edit"


def test_cannot_unset_only_default(client):
    tid = create_template(client)
    body = template_body(is_default=False)
    for field in ("target_type", "allow_published_edit"):
        body.pop(field)
    r = client.put(f"/api/v1/templates/{tid}", json=body)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "DEFAULT_TEMPLATE_REQUIRED"


def test_update_template(client):
    tid = create_template(client)
    body = template_body(name="Renombrada", is_default=True)
    for field in ("target_type", "allow_published_edit"):
        body.pop(field)
    r = client.put(f"/api/v1/templates/{tid}", json=body)
    assert r.status_code == 200
    assert r.json()["name"] == "Renombrada"


def test_cannot_delete_last_template(client):
    tid = create_template(client)
    r = client.delete(f"/api/v1/templates/{tid}")
    assert r.status_code == 409                     # Invariante 1
    assert r.json()["error"]["code"] == "LAST_TEMPLATE"


def test_delete_with_unknown_fallback_is_422(client):
    tid = create_template(client, name="Plantilla A")
    create_template(client, name="Plantilla B")
    r = client.delete(f"/api/v1/templates/{tid}",
                      params={"fallback_template_id": "0192a3b4-0000-7000-8000-000000000001"})
    assert r.status_code == 422


def test_delete_default_reassigns_drafts_and_flag(client):
    default_id = create_template(client, name="Default")
    newest = create_template(client, name="Más reciente")
    create_document(client, default_id, slug="borrador-uno")
    create_document(client, default_id, slug="borrador-dos")

    r = client.delete(f"/api/v1/templates/{default_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["reassigned_drafts_count"] == 2
    assert body["active_fallback_template_id"] == newest
    items = client.get("/api/v1/templates").json()["items"]
    assert [t["is_default"] for t in items] == [True]   # sigue habiendo exactamente una


def test_delete_with_explicit_fallback(client):
    a = create_template(client, name="Plantilla A")
    b = create_template(client, name="Plantilla B")
    c = create_template(client, name="Plantilla C")
    doc = create_document(client, b, slug="doc-b")
    r = client.delete(f"/api/v1/templates/{b}", params={"fallback_template_id": a})
    assert r.json()["active_fallback_template_id"] == a
    assert client.get(f"/api/v1/documents/{doc}").json()["template_id"] == a
    assert c != a   # la más reciente (C) no se usó porque se envió fallback explícito
