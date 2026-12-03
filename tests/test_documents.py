"""Endpoints 5 a 14 e invariantes de Document."""
from tests.conftest import (
    create_document,
    create_template,
    document_body,
    make_client,
    new_key,
    publish,
)

CLEAN_TEXT = "Los sistemas distribuidos escalan horizontalmente."
DIRTY_TEXT = "los sistemas  sistemas escalan."


def update_body(**kwargs):
    body = document_body("x", **kwargs)
    body.pop("content_type")
    body.pop("template_id")
    return body


# ---------------- 5. Creación ----------------
def test_create_document_starts_as_draft(client):
    tid = create_template(client)
    r = client.post("/api/v1/documents", json=document_body(tid), headers=new_key())
    assert r.status_code == 201
    assert r.json()["status"] == "BORRADOR"


def test_duplicate_slug_is_409(client):
    tid = create_template(client)
    create_document(client, tid)
    r = client.post("/api/v1/documents", json=document_body(tid), headers=new_key())
    assert r.status_code == 409


def test_template_type_mismatch_is_422(client):
    tid = create_template(client, target_type="LANDING_CV")
    r = client.post("/api/v1/documents", json=document_body(tid, content_type="DEV_BLOG"), headers=new_key())
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "TEMPLATE_TYPE_MISMATCH"


def test_unknown_template_is_422(client):
    create_template(client)
    r = client.post("/api/v1/documents",
                    json=document_body("0192a3b4-0000-7000-8000-000000000001"), headers=new_key())
    assert r.status_code == 422


def test_invalid_slug_is_422(client):
    tid = create_template(client)
    r = client.post("/api/v1/documents", json=document_body(tid, slug="Slug Con Espacios"), headers=new_key())
    assert r.status_code == 422


def test_metadata_type_is_validated(client):
    tid = create_template(client)
    r = client.post("/api/v1/documents", json=document_body(tid, metadata={"reading_time": "ocho"}),
                    headers=new_key())
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "METADATA_CONTRACT_VIOLATION"


def test_block_order_must_be_sequential(client):
    tid = create_template(client)
    body = document_body(tid)
    body["canvas_blocks"][1]["order_index"] = 5
    r = client.post("/api/v1/documents", json=body, headers=new_key())
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_BLOCK_ORDER"


# ---------------- 6. Obtención ----------------
def test_get_document_and_404(client):
    tid = create_template(client)
    did = create_document(client, tid)
    r = client.get(f"/api/v1/documents/{did}")
    assert r.status_code == 200
    assert len(r.json()["canvas_blocks"]) == 2
    assert all(b["block_id"] for b in r.json()["canvas_blocks"])
    assert client.get("/api/v1/documents/0192a3b4-0000-7000-8000-000000000001").status_code == 404


# ---------------- 7. Edición ----------------
def test_edit_draft_keeps_block_ids(client):
    tid = create_template(client)
    did = create_document(client, tid)
    blocks = client.get(f"/api/v1/documents/{did}").json()["canvas_blocks"]
    body = update_body()
    body["canvas_blocks"][0]["block_id"] = blocks[0]["block_id"]
    r = client.put(f"/api/v1/documents/{did}", json=body)
    assert r.status_code == 200
    assert r.json()["recompilation_triggered"] is False
    new_blocks = client.get(f"/api/v1/documents/{did}").json()["canvas_blocks"]
    assert new_blocks[0]["block_id"] == blocks[0]["block_id"]


def test_edit_in_review_returns_to_draft(client):
    tid = create_template(client)
    did = create_document(client, tid, text=DIRTY_TEXT)
    client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    r = client.put(f"/api/v1/documents/{did}", json=update_body(text=CLEAN_TEXT))
    assert r.json()["status"] == "BORRADOR"           # Invariante 6


def test_edit_published_not_allowed_is_409(client):
    tid = create_template(client, allow_published_edit=False)    # bitácora técnica
    did = create_document(client, tid)
    publish(client, did)
    r = client.put(f"/api/v1/documents/{did}", json=update_body())
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "PUBLISHED_EDIT_NOT_ALLOWED"


def test_edit_published_allowed_retriggers_pipeline(client):
    tid = create_template(client, target_type="LANDING_CV", allow_published_edit=True)   # currículum
    did = create_document(client, tid, content_type="LANDING_CV")
    publish(client, did)
    r = client.put(f"/api/v1/documents/{did}", json=update_body())
    assert r.status_code == 200
    assert r.json()["status"] == "PUBLICADO"
    assert r.json()["recompilation_triggered"] is True       # Invariante 5
    builds = client.app.state.neighbors.pipeline.builds
    assert [b["reason"] for b in builds] == ["PUBLISHED", "PUBLISHED_EDIT"]


def test_edit_published_must_fulfil_frozen_contract(client):
    tid = create_template(client, target_type="LANDING_CV", allow_published_edit=True)
    did = create_document(client, tid, content_type="LANDING_CV")
    publish(client, did)
    r = client.put(f"/api/v1/documents/{did}", json=update_body(metadata={}))
    assert r.status_code == 422


def test_edit_published_slow_pipeline_returns_202(tmp_path):
    with make_client(tmp_path, mock_pipeline_delay=0.3, static_pipeline_timeout=0.1) as client:
        tid = create_template(client, target_type="LANDING_CV", allow_published_edit=True)
        did = create_document(client, tid, content_type="LANDING_CV")
        assert publish(client, did).status_code == 202
        assert client.put(f"/api/v1/documents/{did}", json=update_body()).status_code == 202


def test_edit_archived_is_409(client):
    tid = create_template(client, target_type="LANDING_CV", allow_published_edit=True)
    did = create_document(client, tid, content_type="LANDING_CV")
    publish(client, did)
    client.post(f"/api/v1/documents/{did}/archive", headers=new_key())
    r = client.put(f"/api/v1/documents/{did}", json=update_body())
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DOCUMENT_ARCHIVED"     # Invariante 2


# ---------------- 9 y 10. Revisión ----------------
def test_submit_review_gets_report_synchronously(client):
    tid = create_template(client)
    did = create_document(client, tid, text=DIRTY_TEXT)
    r = client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    assert r.status_code == 200
    assert r.json()["status"] == "EN_REVISION"
    assert len(r.json()["latest_review"]["findings"]) >= 2


def test_submit_review_only_from_draft(client):
    tid = create_template(client)
    did = create_document(client, tid)
    client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    r = client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    assert r.status_code == 409


def test_submit_review_without_text_is_422(client):
    tid = create_template(client)
    body = document_body(tid)
    body["canvas_blocks"] = [{"block_type": "IMAGE", "order_index": 1, "content_payload": {"src": "a.png"}}]
    did = client.post("/api/v1/documents", json=body, headers=new_key()).json()["document_id"]
    r = client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    assert r.status_code == 422


def test_cold_agent_returns_202_and_callback_completes(tmp_path):
    with make_client(tmp_path, mock_review_agent_delay=0.3, review_agent_timeout=0.1) as client:
        tid = create_template(client)
        did = create_document(client, tid)
        r = client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
        assert r.status_code == 202
        assert r.json()["latest_review"] is None

        report = {"report_id": "0193b1a2-9f8e-7d6c-8b5a-493827161504",
                  "findings": [{"line": 4, "issue": "Errata"}], "audited_at": "2026-12-01T16:00:07Z"}
        cb = client.post(f"/api/v1/documents/{did}/review-report", json=report, headers=new_key())
        assert cb.status_code == 200
        assert cb.json()["report_id"] == report["report_id"]
        doc = client.get(f"/api/v1/documents/{did}").json()
        assert doc["latest_review"]["findings"][0]["issue"] == "Errata"


def test_callback_when_not_in_review_is_409(client):
    tid = create_template(client)
    did = create_document(client, tid)
    report = {"report_id": "0193b1a2-9f8e-7d6c-8b5a-493827161504", "findings": [],
              "audited_at": "2026-12-01T16:00:07Z"}
    r = client.post(f"/api/v1/documents/{did}/review-report", json=report, headers=new_key())
    assert r.status_code == 409


# ---------------- 11. Publicación ----------------
def test_publish_freezes_template(client):
    tid = create_template(client)
    did = create_document(client, tid)
    r = publish(client, did)
    assert r.status_code == 200
    frozen = r.json()["frozen_template"]
    assert frozen["allow_published_edit"] is False
    assert frozen["metadata_contract"][0]["field_key"] == "reading_time"     # Invariante 4


def test_publish_requires_required_metadata(client):
    tid = create_template(client)
    did = create_document(client, tid, metadata={})
    r = publish(client, did)
    assert r.status_code == 422


def test_publish_with_findings_needs_override(client):
    tid = create_template(client)
    did = create_document(client, tid, text=DIRTY_TEXT)
    client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    assert publish(client, did).status_code == 409
    r = publish(client, did, override=True)                     # Invariante 6
    assert r.status_code == 200
    assert r.json()["status"] == "PUBLICADO"


def test_published_survives_template_deletion(client):
    keep = create_template(client, name="Otra")
    tid = create_template(client, name="Original")
    did = create_document(client, tid)
    publish(client, did)
    client.delete(f"/api/v1/templates/{tid}")
    doc = client.get(f"/api/v1/documents/{did}").json()
    assert doc["status"] == "PUBLICADO"
    assert doc["frozen_template"]["source_template_id"] == tid
    assert keep


def test_published_cannot_go_back(client):
    tid = create_template(client)
    did = create_document(client, tid)
    publish(client, did)
    assert publish(client, did).status_code == 409
    assert client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key()).status_code == 409  # Inv. 1


# ---------------- 12 y 13. Archivado y borrado ----------------
def test_archive_only_published(client):
    tid = create_template(client)
    did = create_document(client, tid)
    assert client.post(f"/api/v1/documents/{did}/archive", headers=new_key()).status_code == 409
    publish(client, did)
    r = client.post(f"/api/v1/documents/{did}/archive", headers=new_key())
    assert r.status_code == 200 and r.json()["status"] == "ARCHIVADO"
    assert client.post(f"/api/v1/documents/{did}/archive", headers=new_key()).status_code == 409


def test_delete_draft_204_and_published_409(client):
    tid = create_template(client)
    draft = create_document(client, tid, slug="borrador")
    published = create_document(client, tid, slug="publicado")
    publish(client, published)
    assert client.delete(f"/api/v1/documents/{draft}").status_code == 204
    assert client.get(f"/api/v1/documents/{draft}").status_code == 404
    assert client.delete(f"/api/v1/documents/{published}").status_code == 409     # Invariante 3


# ---------------- 14. Métricas ----------------
def test_metrics_only_for_published(client):
    tid = create_template(client)
    did = create_document(client, tid)
    assert client.get(f"/api/v1/documents/{did}/metrics").status_code == 409
    publish(client, did)
    r = client.get(f"/api/v1/documents/{did}/metrics", params={"date_from": "2026-11-01",
                                                                 "date_to": "2026-11-30"})
    assert r.status_code == 200
    data = r.json()
    assert data["views_total"] >= data["unique_visitors"] >= 0
    assert 0 <= data["bounce_rate_bp"] <= 10000


def test_metrics_timeout_is_504(tmp_path):
    with make_client(tmp_path, mock_analytics_delay=0.3, analytics_timeout=0.1) as client:
        tid = create_template(client)
        did = create_document(client, tid)
        publish(client, did)
        r = client.get(f"/api/v1/documents/{did}/metrics")
        assert r.status_code == 504
        assert r.json()["error"]["code"] == "ANALYTICS_TIMEOUT"


# ---------------- Seguridad ----------------
def test_api_key_is_enforced_when_configured(tmp_path):
    with make_client(tmp_path, api_key="secreto") as client:
        assert client.get("/api/v1/templates").status_code == 401
        assert client.get("/api/v1/templates", headers={"X-API-Key": "secreto"}).status_code == 200


# ---------------- 15. Listado (extensión para la consola) ----------------
def test_list_documents_newest_first_with_filters_and_cursor(client):
    blog = create_template(client)
    cv = create_template(client, name="Plantilla CV", target_type="LANDING_CV")
    ids = [create_document(client, blog, slug=f"entrada-{i}") for i in range(3)]
    cv_doc = create_document(client, cv, slug="mi-cv", content_type="LANDING_CV")
    publish(client, ids[0])

    page = client.get("/api/v1/documents", params={"limit": 2}).json()
    assert [d["document_id"] for d in page["items"]] == [cv_doc, ids[2]]
    rest = client.get("/api/v1/documents", params={"limit": 2, "cursor": page["next_cursor"]}).json()
    assert [d["document_id"] for d in rest["items"]] == [ids[1], ids[0]]
    assert rest["next_cursor"] is None

    published = client.get("/api/v1/documents", params={"status": "PUBLICADO"}).json()["items"]
    assert [d["document_id"] for d in published] == [ids[0]]
    cvs = client.get("/api/v1/documents", params={"content_type": "LANDING_CV"}).json()["items"]
    assert [d["slug"] for d in cvs] == ["mi-cv"]


def test_list_flags_documents_with_findings(client):
    tid = create_template(client)
    did = create_document(client, tid, text=DIRTY_TEXT)
    client.post(f"/api/v1/documents/{did}/submit-review", headers=new_key())
    item = client.get("/api/v1/documents").json()["items"][0]
    assert item["status"] == "EN_REVISION"
    assert item["has_review_findings"] is True
