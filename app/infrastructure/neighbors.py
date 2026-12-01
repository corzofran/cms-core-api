"""Clientes de los servicios vecinos (Paso 6: Tabla de Relevo).

Para cada vecino hay dos implementaciones del mismo puerto:
- Http*: llama al servicio real con httpx y respeta el umbral de tiempo.
- Mock*: simulador local para desarrollar y probar sin que el vecino exista todavía.
"""
import asyncio
import hashlib
import html
import re
from dataclasses import asdict
from typing import Any

import httpx

from app.config import Settings
from app.domain.entities import Document
from app.domain.enums import LifecycleStage
from app.domain.ids import utc_now_iso, uuid7
from app.domain.ports import NeighborTimeout


def _snapshot(document: Document) -> dict[str, Any]:
    data = asdict(document)
    data["content_type"] = document.content_type.value
    data["status"] = document.status.value
    return data


async def _with_timeout(coro, seconds: float):
    try:
        return await asyncio.wait_for(coro, timeout=seconds)
    except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
        raise NeighborTimeout(str(exc)) from exc


# ---------------- Agente Experto de Revisión ----------------
class HttpReviewAgent:
    def __init__(self, base_url: str, timeout: float):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    async def request_review(self, document: Document, callback_url: str) -> dict[str, Any] | None:
        async def call():
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/api/v1/review-jobs",
                    json={
                        "document_id": document.document_id,
                        "content_type": document.content_type.value,
                        "document_snapshot": {
                            "title": document.title,
                            "metadata_values": document.metadata_values,
                            "canvas_blocks": document.canvas_blocks,
                        },
                        "callback_url": callback_url,
                    },
                    headers={"Idempotency-Key": f"review-{document.document_id}-{document.updated_at}"},
                )
                response.raise_for_status()
                if response.status_code == 202:
                    return None
                return response.json().get("report")

        return await _with_timeout(call(), self.timeout)


class MockReviewAgent:
    """Revisor simple basado en reglas: espacios dobles, palabras repetidas, mayúscula inicial."""

    _REPEATED = re.compile(r"\b(\w+)\s+\1\b", re.IGNORECASE)

    def __init__(self, timeout: float, delay: float = 0.0):
        self.timeout, self.delay = timeout, delay

    async def request_review(self, document: Document, callback_url: str) -> dict[str, Any] | None:
        async def analyze():
            if self.delay:
                await asyncio.sleep(self.delay)
            findings = []
            for block in document.canvas_blocks:
                if block["block_type"] in ("CODE", "IMAGE", "SECTION"):
                    continue
                text = str((block.get("content_payload") or {}).get("text", ""))
                for number, line in enumerate(text.splitlines() or [text], start=1):
                    if "  " in line:
                        findings.append({"block_id": block["block_id"], "line": number,
                                         "category": "TIPOGRAFIA", "issue": "Espacios dobles"})
                    match = self._REPEATED.search(line)
                    if match:
                        findings.append({"block_id": block["block_id"], "line": number,
                                         "category": "ORTOGRAFIA",
                                         "issue": f"Palabra repetida: '{match.group(1)}'"})
                stripped = text.strip()
                if block["block_type"] == "PARAGRAPH" and stripped and stripped[0].islower():
                    findings.append({"block_id": block["block_id"], "line": 1,
                                     "category": "ESTILO", "issue": "El párrafo inicia en minúscula"})
            return {"report_id": uuid7(), "findings": findings, "audited_at": utc_now_iso()}

        return await _with_timeout(analyze(), self.timeout)


# ---------------- Pipeline de Compilación Estática ----------------
class HttpStaticPipeline:
    def __init__(self, base_url: str, timeout: float):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    async def trigger_build(self, document: Document, reason: str) -> None:
        async def call():
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/builds",
                    json={"reason": reason, "document": _snapshot(document)},
                    headers={"Idempotency-Key": f"build-{document.document_id}-{document.updated_at}"},
                )
                response.raise_for_status()

        await _with_timeout(call(), self.timeout)


class MockStaticPipeline:
    def __init__(self, timeout: float, delay: float = 0.0):
        self.timeout, self.delay = timeout, delay
        self.builds: list[dict[str, Any]] = []

    async def trigger_build(self, document: Document, reason: str) -> None:
        # Se registra el evento aunque el vecino tarde: el pipeline lo procesa en segundo plano.
        self.builds.append({"document_id": document.document_id, "reason": reason})
        if self.delay:
            await _with_timeout(asyncio.sleep(self.delay), self.timeout)


# ---------------- Servidor de Previsualización ----------------
class HttpPreviewServer:
    def __init__(self, base_url: str, timeout: float):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    async def render(self, session_id: str, document: Document) -> dict[str, Any]:
        async def call():
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(f"{self.base_url}/render",
                                             json={"session_id": session_id, "document": _snapshot(document)})
                response.raise_for_status()
                return response.json()

        return await _with_timeout(call(), self.timeout)


class MockPreviewServer:
    """Simula el render: produce un HTML mínimo (el render real lo hace el vecino, no esta API)."""

    async def render(self, session_id: str, document: Document) -> dict[str, Any]:
        tags = {"HEADING": "h2", "PARAGRAPH": "p", "CODE": "pre", "QUOTE": "blockquote", "LIST": "ul"}
        parts = [f"<h1>{html.escape(document.title)}</h1>"]
        for block in document.canvas_blocks:
            tag = tags.get(block.get("block_type"), "div")
            text = html.escape(str((block.get("content_payload") or {}).get("text", "")))
            parts.append(f"<{tag}>{text}</{tag}>")
        return {"format": "text/html", "html": "".join(parts), "renderer": "mock"}


# ---------------- Servicio de Consultas Analíticas ----------------
class HttpAnalytics:
    def __init__(self, base_url: str, timeout: float):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    async def get_metrics(self, document_id: str, date_from: str | None, date_to: str | None) -> dict[str, Any]:
        async def call():
            params = {k: v for k, v in {"date_from": date_from, "date_to": date_to}.items() if v}
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(f"{self.base_url}/metrics/{document_id}", params=params)
                response.raise_for_status()
                return response.json()

        try:
            return await _with_timeout(call(), self.timeout)
        except httpx.HTTPError as exc:   # vecino caído => mismo trato que no responder (504)
            raise NeighborTimeout(str(exc)) from exc


class MockAnalytics:
    """Datos deterministas derivados del document_id (siempre los mismos para el mismo documento)."""

    def __init__(self, timeout: float, delay: float = 0.0):
        self.timeout, self.delay = timeout, delay

    async def get_metrics(self, document_id: str, date_from: str | None, date_to: str | None) -> dict[str, Any]:
        async def compute():
            if self.delay:
                await asyncio.sleep(self.delay)
            seed = int(hashlib.sha256(document_id.encode()).hexdigest(), 16)
            views = 1000 + seed % 20000
            stages = list(LifecycleStage)
            return {
                "metric_reference_id": uuid7(),
                "views_total": views,
                "unique_visitors": int(views * 0.68),
                "avg_dwell_time_sec": 60 + seed % 300,
                "bounce_rate_bp": 2000 + seed % 5000,
                "conversion_rate_bp": 100 + seed % 900,
                "ad_impressions": views * 2,
                "post_lifecycle_stage": stages[seed % len(stages)].value,
            }

        return await _with_timeout(compute(), self.timeout)


class Neighbors:
    """Contenedor con los cuatro vecinos ya configurados."""

    def __init__(self, settings: Settings):
        s = settings
        self.review_agent = (HttpReviewAgent(s.review_agent_url, s.review_agent_timeout) if s.review_agent_url
                             else MockReviewAgent(s.review_agent_timeout, s.mock_review_agent_delay))
        self.pipeline = (HttpStaticPipeline(s.static_pipeline_url, s.static_pipeline_timeout)
                         if s.static_pipeline_url
                         else MockStaticPipeline(s.static_pipeline_timeout, s.mock_pipeline_delay))
        self.preview = (HttpPreviewServer(s.preview_server_url, s.preview_timeout) if s.preview_server_url
                        else MockPreviewServer())
        self.analytics = (HttpAnalytics(s.analytics_url, s.analytics_timeout) if s.analytics_url
                          else MockAnalytics(s.analytics_timeout, s.mock_analytics_delay))
