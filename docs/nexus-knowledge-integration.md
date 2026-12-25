# Nexus Knowledge Integration Contract

**Nexus Agents** integrates with **Nexus Knowledge** (*Enterprise Document Intelligence & RAG Engine v0.1.0*) strictly over its REST API (`NEXUS_KNOWLEDGE_BASE_URL`). Document ingestion, OCR, chunking, embeddings, Qdrant vector retrieval, BM25 search, reranking, grounded generation, and document-level ACL enforcement remain inside Nexus Knowledge.

## 1. Authentication & Access Control

Nexus Knowledge enforces two security schemes:
- **`X-API-Key`** (`APIKeyHeader`): Service-to-service API key configured via `NEXUS_KNOWLEDGE_API_KEY`.
- **`Authorization: Bearer <token>`** (`HTTPBearer`): User-scoped bearer token (`ToolContext.knowledge_bearer_token`) when forwarding user identity for document-level ACL enforcement.

Nexus Agents also attaches `X-User-ID`, `X-User-Role`, and `X-Correlation-ID` headers on outbound requests.

## 2. Consumed Endpoints

### `POST /api/v1/retrieve`
Used by `search_company_documents` (`ResearchAgent` -> `NexusKnowledgeClient.retrieve`).
- **Request (`RetrievalQuery`)**:
  - `query` (`str`, min length 1)
  - `mode` (`"semantic" | "bm25" | "hybrid"`, default `"hybrid"`)
  - `top_k` (`int`, `1..50`, default `5`)
  - `rerank` (`bool`, default `true`)
  - `filters` (`MetadataFilter | null`: `doc_ids`, `filenames`, `file_types`, `section_titles`, `ocr_used`, `page_min`, `page_max`)
- **Response (`RetrievalResponse`)**:
  - `query`, `rewritten_query`, `expanded_queries`, `mode`, `reranked`, `adaptive_k_applied`, `total_results`
  - `results`: `list[RetrievedChunk]` (`chunk_id`, `doc_id`, `filename`, `file_type`, `text`, `score`, `semantic_score`, `bm25_score`, `rerank_score`, `section_title`, `section_path`, `page_start`, `page_end`, `ocr_used`, `metadata`)
- **Insufficient-Evidence Detection**: Flagged when `results` is empty or `max(score) < KNOWLEDGE_MIN_RELEVANCE_SCORE`.

### `POST /api/v1/generate`
Used by `get_company_policy` (`ResearchAgent` -> `NexusKnowledgeClient.generate`).
- **Request (`GenerationRequest`)**:
  - `query` (`str`), `mode` (`"hybrid"`), `top_k` (`1..20`, default `5`), `rerank` (`bool`), `filters` (`MetadataFilter | null`)
- **Response (`GeneratedAnswer`)**:
  - `query`, `sufficient_evidence` (`bool`), `direct_answer`, `step_by_step_instructions`
  - `citations`: `list[KnowledgeCitation]` (`citation_id`, `doc_id`, `filename`, `section_title`, `section_path`, `page_start`, `page_end`, `excerpt`)
  - `warnings`, `supporting_documents` (`doc_id`, `filename`, `file_type`, `sections`, `pages`), `retrieval_mode`, `retrieved_chunks_count`

## 3. Error Handling & Retries

| HTTP Status / Failure | Mapped Exception | Retried? |
| :--- | :--- | :--- |
| `401 Unauthorized` | `KnowledgeAuthenticationError` (`KNOWLEDGE_AUTH_FAILED`) | No |
| `403 Forbidden` | `KnowledgePermissionError` (`KNOWLEDGE_PERMISSION_DENIED`) | No |
| `400` / `422` | `KnowledgeValidationError` (`KNOWLEDGE_VALIDATION_ERROR`) | No |
| `502` / `503` / `504` / Timeout / Transport | `KnowledgeServiceUnavailableError` (`KNOWLEDGE_SERVICE_UNAVAILABLE`) | Yes (up to `max_retries=2`) |

## 4. Multi-Source Reporting

`ReportAgent` (`generate_structured_report`) separates:
1. **Verified Database Facts (PostgreSQL)** — customer records, overdue invoice counts, and `Decimal` balance calculations.
2. **Document-Derived Evidence (Nexus Knowledge)** — policy answers, retrieved excerpts, and preserved `doc_id` / `filename` / `section_title` / `page_start` citations.
3. **Limitations** — insufficient evidence flags, Nexus Knowledge ACL/warnings, or retrieval errors.
