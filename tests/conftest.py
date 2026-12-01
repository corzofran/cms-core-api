import itertools

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

_keys = itertools.count()


def new_key() -> dict[str, str]:
    return {"Idempotency-Key": f"test-key-{next(_keys)}"}


def make_client(tmp_path, **overrides) -> TestClient:
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", **overrides)
    return TestClient(create_app(settings))


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def template_body(name="Plantilla Blog", target_type="DEV_BLOG", is_default=False,
                  allow_published_edit=False, required=True):
    return {
        "name": name,
        "target_type": target_type,
        "is_default": is_default,
        "allow_published_edit": allow_published_edit,
        "metadata_contract": [
            {"field_key": "reading_time", "expected_type": "INT", "is_required": required},
            {"field_key": "canonical_tag", "expected_type": "STRING", "is_required": False},
        ],
        "layout_structure": {"regions": ["header", "main_canvas", "footer"]},
    }


def document_body(template_id, slug="arquitectura-distribuida", content_type="DEV_BLOG",
                  text="Los sistemas distribuidos escalan horizontalmente.", metadata=None):
    return {
        "title": "Arquitectura de Sistemas Distribuidos",
        "slug": slug,
        "content_type": content_type,
        "template_id": template_id,
        "metadata_values": {"reading_time": 8} if metadata is None else metadata,
        "canvas_blocks": [
            {"block_type": "HEADING", "order_index": 1, "content_payload": {"text": "Introducción"}},
            {"block_type": "PARAGRAPH", "order_index": 2, "content_payload": {"text": text}},
        ],
    }


def create_template(client, **kwargs) -> str:
    r = client.post("/api/v1/templates", json=template_body(**kwargs), headers=new_key())
    assert r.status_code == 201, r.text
    return r.json()["template_id"]


def create_document(client, template_id, **kwargs) -> str:
    r = client.post("/api/v1/documents", json=document_body(template_id, **kwargs), headers=new_key())
    assert r.status_code == 201, r.text
    return r.json()["document_id"]


def publish(client, document_id, override=False):
    return client.post(f"/api/v1/documents/{document_id}/publish",
                       json={"override_review_warnings": override}, headers=new_key())
