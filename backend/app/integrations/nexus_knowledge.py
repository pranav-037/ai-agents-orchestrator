import asyncio
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.errors import AppError
from app.observability.logging import get_logger

logger = get_logger(__name__)


class KnowledgeServiceUnavailableError(AppError):
    """Raised when Nexus Knowledge cannot be reached or returns server errors."""

    def __init__(self, message: str = "Nexus Knowledge service is unavailable.") -> None:
        super().__init__(
            code="KNOWLEDGE_SERVICE_UNAVAILABLE",
            message=message,
            status_code=503,
        )


class KnowledgeChunk(BaseModel):
    """Retrieved document chunk with citation metadata."""

    chunk_id: str
    document_id: str
    document_title: str
    source_uri: str = ""
    content: str
    score: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeQueryResult(BaseModel):
    """Normalized Nexus Knowledge search response."""

    query: str
    answer: str | None = None
    chunks: list[KnowledgeChunk] = Field(default_factory=list)
    total_matches: int = 0
    insufficient_evidence: bool = False


class NexusKnowledgeClient:
    """Async REST client for the external Nexus Knowledge RAG service."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._external_client = http_client

    async def query(
        self,
        query: str,
        top_k: int = 5,
        filters: dict[str, Any] | None = None,
        user_role: str | None = None,
        correlation_id: str | None = None,
    ) -> KnowledgeQueryResult:
        """Query Nexus Knowledge and detect insufficient evidence."""
        base_url = self._settings.nexus_knowledge_base_url.rstrip("/")
        url = f"{base_url}/api/v1/query"
        payload: dict[str, Any] = {
            "query": query,
            "top_k": top_k,
            "include_metadata": True,
        }
        if filters:
            payload["filters"] = filters

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._settings.nexus_knowledge_api_key:
            headers["Authorization"] = f"Bearer {self._settings.nexus_knowledge_api_key}"
        if user_role:
            headers["X-User-Role"] = user_role
        if correlation_id:
            headers["X-Correlation-ID"] = correlation_id

        data = await self._post_with_retries(url=url, headers=headers, payload=payload)

        raw_chunks = data.get("chunks") or []
        chunks: list[KnowledgeChunk] = []
        for idx, item in enumerate(raw_chunks):
            chunks.append(
                KnowledgeChunk(
                    chunk_id=str(item.get("chunk_id") or f"chunk-{idx}"),
                    document_id=str(item.get("document_id") or "unknown"),
                    document_title=str(item.get("document_title") or "Untitled Document"),
                    source_uri=str(item.get("source_uri") or ""),
                    content=str(item.get("content") or ""),
                    score=float(item.get("score") or 0.0),
                    metadata=dict(item.get("metadata") or {}),
                )
            )

        max_score = max((c.score for c in chunks), default=0.0)
        insufficient = (
            len(chunks) == 0 or max_score < self._settings.knowledge_min_relevance_score
        )

        return KnowledgeQueryResult(
            query=query,
            answer=data.get("answer"),
            chunks=chunks,
            total_matches=int(data.get("total_matches") or len(chunks)),
            insufficient_evidence=insufficient,
        )

    async def _post_with_retries(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        max_retries: int = 2,
    ) -> dict[str, Any]:
        timeout = httpx.Timeout(float(self._settings.nexus_knowledge_timeout_seconds))
        last_exc: Exception | None = None

        for attempt in range(1, max_retries + 2):
            try:
                if self._external_client is not None:
                    response = await self._external_client.post(
                        url, headers=headers, json=payload, timeout=timeout
                    )
                else:
                    async with httpx.AsyncClient(timeout=timeout) as client:
                        response = await client.post(url, headers=headers, json=payload)

                if response.status_code in {502, 503, 504}:
                    raise KnowledgeServiceUnavailableError(
                        f"Nexus Knowledge returned HTTP {response.status_code}."
                    )
                if response.status_code >= 400:
                    raise KnowledgeServiceUnavailableError(
                        f"Nexus Knowledge error ({response.status_code}): {response.text[:200]}"
                    )
                return dict(response.json())
            except (
                httpx.TimeoutException,
                httpx.HTTPError,
                KnowledgeServiceUnavailableError,
            ) as exc:
                last_exc = exc
                logger.warning(
                    "nexus_knowledge_request_retry",
                    attempt=attempt,
                    error=str(exc),
                )
                if attempt > max_retries:
                    break
                await asyncio.sleep(0.3 * attempt)

        raise KnowledgeServiceUnavailableError(f"Nexus Knowledge request failed: {last_exc}")
