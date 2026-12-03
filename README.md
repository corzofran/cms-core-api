# cms-core-api

API de Gestión de Contenido y Orquestación Editorial del CMS. Administra **plantillas** y **documentos**
(blog técnico, landing page y perfil profesional) usando un lienzo dinámico por bloques. Coordina la
previsualización en tiempo real, la auditoría con un agente externo, el disparo de la compilación
estática y la consulta de métricas analíticas.

**Límites (no hace):** no sirve contenido al público, no compila el sitio estático, no renderiza las
previsualizaciones y no guarda ni calcula métricas. Todo eso lo hacen los servicios vecinos.

## Tecnologías

- Python 3.11+ con **FastAPI** y Uvicorn
- **SQLAlchemy 2** sobre SQLite (se puede cambiar a PostgreSQL con `DATABASE_URL`)
- **Pydantic v2** para validar los contratos de entrada y salida
- **httpx** para llamar a los servicios vecinos
- **pytest** con 51 pruebas automáticas

## Arquitectura en 3 capas

```
app/
├── api/                  CAPA DE APLICACIÓN: HTTP, validación de contratos, idempotencia, errores
│   ├── schemas.py          Entra / Sale de cada endpoint (Pydantic)
│   ├── dependencies.py     Inyección de servicios, Idempotency-Key, X-API-Key
│   ├── errors.py           Traducción de errores a JSON {"error": {...}}
│   └── v1/                 templates.py · documents.py · live_preview.py (WebSocket)
├── domain/               CAPA DE NEGOCIO: reglas e invariantes, sin HTTP ni SQL
│   ├── entities.py         Template y Document
│   ├── enums.py            Estados y tipos del diccionario de datos
│   ├── rules.py            Validación de metadata_contract, orden de bloques, contenido textual
│   ├── template_service.py Casos de uso 1 a 4
│   ├── document_service.py Casos de uso 5 a 14
│   └── ports.py            Interfaces que el negocio exige a la infraestructura
├── infrastructure/       CAPA DE INFRAESTRUCTURA: base de datos y servicios externos
│   ├── database.py         Tablas SQLAlchemy
│   ├── repositories.py     Implementación de los repositorios
│   ├── idempotency_store.py
│   └── neighbors.py        Clientes HTTP de los 4 vecinos + simuladores (mock)
├── config.py             Variables de entorno
└── main.py               Arranque de la aplicación
```

La capa de Negocio solo depende de las interfaces de `ports.py`. Por eso se puede cambiar SQLite por
PostgreSQL, o un simulador por el servicio real, sin tocar ninguna regla.

## Cómo ejecutarla (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
copy .env.example .env
python -m uvicorn app.main:app --reload
```

En Linux o macOS: `source .venv/bin/activate` y `cp .env.example .env`.

- Documentación interactiva (Swagger): http://localhost:8000/docs
- Documentación alternativa (ReDoc): http://localhost:8000/redoc
- Salud del servicio: http://localhost:8000/health

### Pruebas

```powershell
python -m pytest -v
```

## Endpoints

| # | Método y ruta | Actor | Respuestas |
|---|---|---|---|
| 1 | `POST /api/v1/templates` | Consola | 201 · 409 name repetido · 422 contrato vacío |
| 2 | `GET /api/v1/templates?target_type&cursor&limit` | Consola, Previsualización | 200 |
| 3 | `PUT /api/v1/templates/{template_id}` | Consola | 200 · 409 campo inmutable · 422 única default |
| 4 | `DELETE /api/v1/templates/{template_id}?fallback_template_id` | Consola | 200 · 409 última plantilla · 422 fallback inválido |
| 5 | `POST /api/v1/documents` | Consola | 201 · 409 slug repetido · 422 plantilla inválida |
| 6 | `GET /api/v1/documents/{document_id}` | Consola, Pipeline, Previsualización | 200 · 404 |
| 7 | `PUT /api/v1/documents/{document_id}` | Consola | 200/202 · 409 archivado o no editable · 422 contrato |
| 8 | `WS /api/v1/documents/{document_id}/live-preview` | Consola ↔ Previsualización | 101 · cierre 4409 / 4404 |
| 9 | `POST /api/v1/documents/{document_id}/submit-review` | Consola | 200/202 · 409 no es BORRADOR · 422 sin texto |
| 10 | `POST /api/v1/documents/{document_id}/review-report` | Agente Experto | 200 · 409 no está EN_REVISION |
| 11 | `POST /api/v1/documents/{document_id}/publish` | Consola | 200/202 · 409 estado u observaciones · 422 obligatorios |
| 12 | `POST /api/v1/documents/{document_id}/archive` | Consola | 200 · 409 no está PUBLICADO |
| 13 | `DELETE /api/v1/documents/{document_id}` | Consola | 204 · 409 publicado o archivado |
| 14 | `GET /api/v1/documents/{document_id}/metrics?date_from&date_to` | Consola | 200 · 409 nunca publicado · 504 analítica lenta |
| 15 | `GET /api/v1/documents?status&content_type&cursor&limit` | Consola | 200 · extensión (ver abajo) |

### Ciclo de vida del documento

```
BORRADOR ──submit-review──▶ EN_REVISION ──publish──▶ PUBLICADO ──archive──▶ ARCHIVADO
    ▲                            │                        │
    └────────── PUT (editar) ────┘                        └─ PUT solo si allow_published_edit
BORRADOR ──publish──▶ PUBLICADO      BORRADOR / EN_REVISION ──DELETE──▶ (eliminado)
```

## Reglas transversales

- **Idempotency-Key:** obligatoria en los endpoints 1, 5, 9 (ventana de 1 h), 10, 11 y 12 (24 h). Si la
  misma clave llega con el mismo cuerpo, se devuelve la respuesta original con la cabecera
  `Idempotent-Replayed: true`. Si llega con otro cuerpo, la respuesta es 422 `IDEMPOTENCY_KEY_REUSED`.
- **Errores:** siempre con el formato `{"error": {"code", "message", "details"}}`.
- **Seguridad:** si `API_KEY` tiene valor, todas las rutas exigen `X-API-Key`. En el WebSocket la llave
  también puede ir como `?api_key=`.
- **Tiempos:** 10 s por petición. Cuando un vecino supera su umbral (8 s), la API responde **202** y el
  vecino termina en segundo plano. Las métricas tienen 15 s; si no hay respuesta, 504.

## WebSocket de vista dividida (endpoint 8)

| Dirección | Mensaje |
|---|---|
| Cliente → API | `{"type": "delta", "delta_canvas_blocks": [...], "delta_metadata_values": {...}}` |
| Cliente → API | `{"type": "ping"}` |
| API → Cliente | `{"type": "session_opened", "session_id", "document_id", "status"}` |
| API → Cliente | `{"type": "preview", "session_id", "rendered_preview_payload", "sync_timestamp"}` |
| API → Cliente | `{"type": "heartbeat", ...}` cada 30 s |

En un delta, un bloque con `block_id` existente reemplaza al anterior, uno sin `block_id` se agrega y uno
con `"deleted": true` se elimina. La previsualización trabaja sobre una copia en memoria: guardar los
cambios corresponde a `PUT /documents/{id}`.

## Servicios vecinos

| Vecino | Variable | Sin URL configurada |
|---|---|---|
| Agente Experto de Revisión | `REVIEW_AGENT_URL` | Revisor por reglas: espacios dobles, palabras repetidas, minúscula inicial |
| Pipeline de Compilación Estática | `STATIC_PIPELINE_URL` | Registra el evento de compilación |
| Servidor de Previsualización | `PREVIEW_SERVER_URL` | HTML mínimo del lienzo |
| Servicio de Consultas Analíticas | `ANALYTICS_URL` | Métricas deterministas por documento |

Para demostrar las respuestas 202 o 504 sin vecinos reales, usa `MOCK_*_DELAY` con un valor mayor al
umbral (por ejemplo `MOCK_REVIEW_AGENT_DELAY=12`).

## Decisiones de diseño

La especificación deja abiertos algunos casos; así se resolvieron:

1. **Primera plantilla:** se marca `is_default = true` aunque llegue en `false`, para cumplir la
   Invariante 2 desde el inicio.
2. **Quitar la bandera por defecto:** enviar `is_default = false` a la plantilla por defecto responde
   422. Para cambiarla, se marca otra plantilla con `is_default = true`.
3. **Reasignación al borrar una plantilla:** los borradores y documentos en revisión pasan al
   `fallback_template_id` si se envía, o a la plantilla más reciente del mismo `target_type`. Si la
   plantilla borrada era la default, la bandera pasa a esa plantilla de respaldo. El fallback debe
   tener el mismo `target_type`, para no romper la regla `content_type == target_type`.
4. **Publicar con observaciones:** si `latest_review.findings` no está vacío y no se envía
   `override_review_warnings = true`, la respuesta es 409 `REVIEW_WARNINGS_NOT_CONFIRMED`.
5. **`block_id`** lo genera el sistema. En `PUT` se envía solo para conservar bloques existentes.
6. **`frozen_template`** guarda también `source_template_id`, para rastrear de qué plantilla salió.
7. **Endpoint 15 (extensión):** la especificación no incluye un listado de documentos y la Consola lo
   necesita para mostrar las entradas. `GET /documents` devuelve resúmenes, del más reciente al más
   antiguo, con filtros por `status` y `content_type` y paginación por cursor.
