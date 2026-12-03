"""Carga datos de ejemplo en una cms-core-api encendida.

Uso:  python scripts/seed.py              (usa http://localhost:8000)
      python scripts/seed.py http://otra-url:8000
"""
import sys
import uuid

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/") + "/api/v1"
client = httpx.Client(timeout=30)


def call(method, path, body=None, idempotent=False):
    headers = {"Idempotency-Key": str(uuid.uuid4())} if idempotent else {}
    r = client.request(method, BASE + path, json=body, headers=headers)
    if r.status_code >= 400:
        raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text}")
    return r.json() if r.content else None


def template(name, target, default, editable, contract, regions):
    return call("POST", "/templates", {
        "name": name, "target_type": target, "is_default": default, "allow_published_edit": editable,
        "metadata_contract": [{"field_key": k, "expected_type": t, "is_required": req} for k, t, req in contract],
        "layout_structure": {"regions": regions},
    }, idempotent=True)["template_id"]


def doc(title, slug, ctype, tid, meta, blocks):
    return call("POST", "/documents", {
        "title": title, "slug": slug, "content_type": ctype, "template_id": tid, "metadata_values": meta,
        "canvas_blocks": [{"block_type": t, "order_index": i + 1, "content_payload": {"text": x}}
                          for i, (t, x) in enumerate(blocks)],
    }, idempotent=True)["document_id"]


def main():
    if call("GET", "/templates")["items"]:
        raise SystemExit("La base ya tiene datos; bórrala (cms.db) si quieres volver a sembrar.")

    blog = template("Blog técnico", "DEV_BLOG", True, False,
                    [("reading_time", "INT", True), ("tags", "LIST", False), ("canonical_tag", "STRING", False)],
                    ["header", "main_canvas", "footer"])
    cv = template("Perfil profesional", "LANDING_CV", False, True,
                  [("headline", "STRING", True), ("location", "STRING", False), ("github_url", "URL", False)],
                  ["hero", "experience", "contact"])
    template("Landing de proyecto", "LANDING_PAGE", False, False,
             [("cta_url", "URL", True), ("project_name", "STRING", True)], ["hero", "features", "cta"])

    old = doc("Mi primera entrada en el blog", "mi-primera-entrada", "DEV_BLOG", blog, {"reading_time": 2},
              [("PARAGRAPH", "Este blog nace para documentar lo que aprendo en la carrera.")])
    call("POST", f"/documents/{old}/publish", {"override_review_warnings": False}, idempotent=True)
    call("POST", f"/documents/{old}/archive", idempotent=True)

    published = doc("Arquitectura en tres capas con FastAPI", "arquitectura-tres-capas-fastapi", "DEV_BLOG", blog,
                    {"reading_time": 7, "tags": ["fastapi", "arquitectura"]},
                    [("HEADING", "Por qué separar en capas"),
                     ("PARAGRAPH", "Cuando una API crece, mezclar rutas, reglas y consultas en el mismo archivo vuelve "
                                   "cada cambio un riesgo."),
                     ("PARAGRAPH", "La capa de negocio no conoce HTTP ni SQL: solo interfaces."),
                     ("CODE", "class DocumentService:\n    def publish(self, document_id: str): ...")])
    call("POST", f"/documents/{published}/publish", {"override_review_warnings": False}, idempotent=True)

    profile = doc("Francisco Corzo · Ingeniería en TI", "francisco-corzo", "LANDING_CV", cv,
                  {"headline": "Estudiante de Ingeniería en Tecnologías de la Información", "location": "Chiapas, México",
                   "github_url": "https://github.com/corzofran"},
                  [("HEADING", "Sobre mí"),
                   ("PARAGRAPH", "Desarrollo APIs con FastAPI y frontends con React y TypeScript."),
                   ("HEADING", "Proyectos"),
                   ("LIST", "cms-core-api: API de gestión de contenido\nPixelFlow: procesamiento concurrente en Go")])
    call("POST", f"/documents/{profile}/publish", {"override_review_warnings": False}, idempotent=True)

    review = doc("Idempotencia: por qué tu API debe aguantar reintentos", "idempotencia-reintentos", "DEV_BLOG", blog,
                 {"reading_time": 5},
                 [("HEADING", "El problema del doble clic"),
                  ("PARAGRAPH", "si el usuario presiona  dos veces el botón, la red puede enviar la misma misma petición."),
                  ("PARAGRAPH", "Una Idempotency-Key permite que el servidor reconozca el reintento y responda igual.")])
    call("POST", f"/documents/{review}/submit-review", idempotent=True)

    doc("Notas sobre WebSockets en producción", "notas-websockets-produccion", "DEV_BLOG", blog, None,
        [("HEADING", "Latidos y reconexión"),
         ("PARAGRAPH", "Los servidores gratuitos cierran conexiones inactivas; un latido cada 30 segundos lo evita.")])

    print("Datos de ejemplo cargados: 3 plantillas y 5 documentos.")


if __name__ == "__main__":
    main()
