import asyncio
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.observability.logging import get_logger

logger = get_logger(__name__)


class KnowledgeIntegrationError(AppError):
    """Base error for Nexus Knowledge integration."""


class KnowledgeAuthenticationError(KnowledgeIntegrationError):
    """Raised when Nexus Knowledge rejects API credentials (401)."""

    def __init__(self, message: str = "Nexus Knowledge authentication failed.") -> None:
        super().__init__(
            code="KNOWLEDGE_AUTH_FAILED",
            message=message,
            status_code=401,
        )


class KnowledgePermissionError(KnowledgeIntegrationError):
    """Raised when Nexus Knowledge denies access to requested documents (403)."""

    def __init__(self, message: str = "Access denied by Nexus Knowledge ACL policy.") -> None:
        super().__init__(
            code="KNOWLEDGE_PERMISSION_DENIED",
            message=message,
            status_code=403,
        )


class KnowledgeValidationError(KnowledgeIntegrationError):
    """Raised when Nexus Knowledge rejects the request payload (400/422)."""

    def __init__(self, message: str = "Invalid Nexus Knowledge query payload.") -> None:
        super().__init__(
            code="KNOWLEDGE_VALIDATION_ERROR",
            message=message,
            status_code=422,
        )


class KnowledgeServiceUnavailableError(KnowledgeIntegrationError):
    """Raised when Nexus Knowledge cannot be reached or returns server errors."""

    def __init__(self, message: str = "Nexus Knowledge service is unavailable.") -> None:
        super().__init__(
            code="KNOWLEDGE_SERVICE_UNAVAILABLE",
            message=message,
            status_code=503,
        )


class MetadataFilter(BaseModel):
    """Structured metadata filter matching Nexus Knowledge MetadataFilter schema."""

    doc_ids: list[str] | None = None
    filenames: list[str] | None = None
    file_types: list[str] | None = None
    section_titles: list[str] | None = None
    ocr_used: bool | None = None
    page_min: int | None = None
    page_max: int | None = None


class RetrievalQuery(BaseModel):
    """Request payload for POST /api/v1/retrieve."""

    query: str = Field(min_length=1)
    mode: Literal["semantic", "bm25", "hybrid"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=50)
    rerank: bool = True
    filters: MetadataFilter | None = None


class RetrievedChunk(BaseModel):
    """A retrieved document chunk with provenance and scoring breakdown."""

    chunk_id: str
    doc_id: str
    filename: str
    file_type: str = "unknown"
    text: str
    score: float
    semantic_score: float | None = None
    bm25_score: float | None = None
    rerank_score: float | None = None
    section_title: str = "Document"
    section_path: list[str] = Field(default_factory=list)
    page_start: int | None = None
    page_end: int | None = None
    ocr_used: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievalResponse(BaseModel):
    """Response payload from POST /api/v1/retrieve."""

    query: str
    rewritten_query: str | None = None
    expanded_queries: list[str] = Field(default_factory=list)
    mode: Literal["semantic", "bm25", "hybrid"] = "hybrid"
    reranked: bool = True
    adaptive_k_applied: bool = False
    total_results: int = 0
    results: list[RetrievedChunk] = Field(default_factory=list)
    insufficient_evidence: bool = False


class GenerationRequest(BaseModel):
    """Request payload for POST /api/v1/generate."""

    query: str = Field(min_length=1)
    mode: Literal["semantic", "bm25", "hybrid"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=20)
    rerank: bool = True
    filters: MetadataFilter | None = None


class KnowledgeCitation(BaseModel):
    """Source citation pointing to a specific retrieved chunk."""

    citation_id: int
    doc_id: str
    filename: str
    section_title: str = "Document"
    section_path: list[str] = Field(default_factory=list)
    page_start: int | None = None
    page_end: int | None = None
    excerpt: str


class SupportingDocument(BaseModel):
    """Aggregated reference to a supporting source document."""

    doc_id: str
    filename: str
    file_type: str
    sections: list[str] = Field(default_factory=list)
    pages: list[int] = Field(default_factory=list)


class GeneratedAnswer(BaseModel):
    """Response payload from POST /api/v1/generate."""

    query: str
    sufficient_evidence: bool
    direct_answer: str
    step_by_step_instructions: list[str] = Field(default_factory=list)
    citations: list[KnowledgeCitation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    supporting_documents: list[SupportingDocument] = Field(default_factory=list)
    retrieval_mode: Literal["semantic", "bm25", "hybrid"] = "hybrid"
    retrieved_chunks_count: int = 0


class NexusKnowledgeClient:
    """Async REST client for Nexus Knowledge (/api/v1/retrieve and /api/v1/generate)."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
        max_retries: int = 2,
    ) -> None:
        self._settings = settings
        self._external_client = http_client
        self._max_retries = max_retries

    def _build_headers(
        self,
        bearer_token: str | None = None,
        user_id: str | None = None,
        user_role: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        if self._settings.nexus_knowledge_api_key:
            headers["X-API-Key"] = self._settings.nexus_knowledge_api_key
        if user_id:
            headers["X-User-ID"] = user_id
        if user_role:
            headers["X-User-Role"] = user_role
        if correlation_id:
            headers["X-Correlation-ID"] = correlation_id
        return headers

    async def retrieve(
        self,
        request: RetrievalQuery,
        bearer_token: str | None = None,
        user_id: str | None = None,
        user_role: str | None = None,
        correlation_id: str | None = None,
    ) -> RetrievalResponse:
        """Search ingested documents via POST /api/v1/retrieve."""
        base_url = self._settings.nexus_knowledge_base_url.rstrip("/")
        url = f"{base_url}/api/v1/retrieve"
        headers = self._build_headers(bearer_token, user_id, user_role, correlation_id)
        data = await self._post_with_retries(
            url=url,
            headers=headers,
            payload=request.model_dump(exclude_none=True),
        )
        try:
            parsed = RetrievalResponse.model_validate(data)
        except ValidationError as exc:
            raise KnowledgeServiceUnavailableError(
                f"Malformed retrieval response from Nexus Knowledge: {exc}"
            ) from exc

        max_score = max((c.score for c in parsed.results), default=0.0)
        parsed.insufficient_evidence = (
            len(parsed.results) == 0 or max_score < self._settings.knowledge_min_relevance_score
        )
        return parsed

    async def generate(
        self,
        request: GenerationRequest,
        bearer_token: str | None = None,
        user_id: str | None = None,
        user_role: str | None = None,
        correlation_id: str | None = None,
    ) -> GeneratedAnswer:
        """Generate a grounded answer with citations via POST /api/v1/generate."""
        base_url = self._settings.nexus_knowledge_base_url.rstrip("/")
        url = f"{base_url}/api/v1/generate"
        headers = self._build_headers(bearer_token, user_id, user_role, correlation_id)
        data = await self._post_with_retries(
            url=url,
            headers=headers,
            payload=request.model_dump(exclude_none=True),
        )
        try:
            parsed = GeneratedAnswer.model_validate(data)
        except ValidationError as exc:
            raise KnowledgeServiceUnavailableError(
                f"Malformed generation response from Nexus Knowledge: {exc}"
            ) from exc

        if parsed.retrieved_chunks_count == 0 and parsed.sufficient_evidence:
            parsed.sufficient_evidence = False
        return parsed

    async def _post_with_retries(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        timeout = httpx.Timeout(float(self._settings.nexus_knowledge_timeout_seconds))
        last_exc: Exception | None = None

        for attempt in range(1, self._max_retries + 2):
            try:
                if self._external_client is not None:
                    response = await self._external_client.post(
                        url, headers=headers, json=payload, timeout=timeout
                    )
                else:
                    async with httpx.AsyncClient(timeout=timeout) as client:
                        response = await client.post(url, headers=headers, json=payload)

                if response.status_code == 401:
                    raise KnowledgeAuthenticationError(
                        "Nexus Knowledge rejected API credentials (401 Unauthorized)."
                    )
                if response.status_code == 403:
                    raise KnowledgePermissionError(
                        "Nexus Knowledge denied access to the requested documents (403 Forbidden)."
                    )
                if response.status_code in {400, 422}:
                    raise KnowledgeValidationError(
                        f"Nexus Knowledge rejected request ({response.status_code}): "
                        f"{response.text[:200]}"
                    )
                if response.status_code in {502, 503, 504} or response.status_code >= 500:
                    raise KnowledgeServiceUnavailableError(
                        f"Nexus Knowledge returned HTTP {response.status_code}."
                    )
                if response.status_code >= 400:
                    raise KnowledgeServiceUnavailableError(
                        f"Nexus Knowledge error ({response.status_code}): {response.text[:200]}"
                    )
                return dict(response.json())
            except (
                KnowledgeAuthenticationError,
                KnowledgePermissionError,
                KnowledgeValidationError,
            ):
                raise
            except (
                httpx.TimeoutException,
                httpx.HTTPError,
                KnowledgeServiceUnavailableError,
            ) as exc:
                last_exc = exc
                logger.warning(
                    "nexus_knowledge_request_retry",
                    attempt=attempt,
                    url=url,
                    error=str(exc),
                )
                if attempt > self._max_retries:
                    break
                await asyncio.sleep(0.3 * attempt)

        raise KnowledgeServiceUnavailableError(f"Nexus Knowledge request failed: {last_exc}")
