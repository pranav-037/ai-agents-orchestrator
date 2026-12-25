from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.integrations.nexus_knowledge import (
    GenerationRequest,
    KnowledgeCitation,
    MetadataFilter,
    NexusKnowledgeClient,
    RetrievalQuery,
    RetrievedChunk,
    SupportingDocument,
)
from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition


class SearchCompanyDocumentsInput(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    mode: Literal["semantic", "bm25", "hybrid"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=50)
    rerank: bool = True
    filters: MetadataFilter | None = None


class SearchCompanyDocumentsOutput(BaseModel):
    query: str
    mode: Literal["semantic", "bm25", "hybrid"]
    reranked: bool
    total_results: int
    results: list[RetrievedChunk]
    insufficient_evidence: bool


async def _handle_search_company_documents(
    args: SearchCompanyDocumentsInput, context: ToolContext
) -> SearchCompanyDocumentsOutput:
    client = context.knowledge_client or NexusKnowledgeClient(get_settings())
    role_name = context.user.role.name if context.user.role else None
    req = RetrievalQuery(
        query=args.query,
        mode=args.mode,
        top_k=args.top_k,
        rerank=args.rerank,
        filters=args.filters,
    )
    res = await client.retrieve(
        request=req,
        bearer_token=context.knowledge_bearer_token,
        user_id=str(context.user.id),
        user_role=role_name,
        correlation_id=context.correlation_id,
    )
    return SearchCompanyDocumentsOutput(
        query=res.query,
        mode=res.mode,
        reranked=res.reranked,
        total_results=res.total_results,
        results=res.results,
        insufficient_evidence=res.insufficient_evidence,
    )


class GetCompanyPolicyInput(BaseModel):
    policy_topic: str = Field(min_length=2, max_length=200)
    mode: Literal["semantic", "bm25", "hybrid"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=20)
    rerank: bool = True
    filters: MetadataFilter | None = None


class GetCompanyPolicyOutput(BaseModel):
    policy_topic: str
    direct_answer: str
    sufficient_evidence: bool
    citations: list[KnowledgeCitation]
    supporting_documents: list[SupportingDocument]
    warnings: list[str]
    retrieved_chunks_count: int


async def _handle_get_company_policy(
    args: GetCompanyPolicyInput, context: ToolContext
) -> GetCompanyPolicyOutput:
    client = context.knowledge_client or NexusKnowledgeClient(get_settings())
    role_name = context.user.role.name if context.user.role else None
    req = GenerationRequest(
        query=f"Company policy regarding: {args.policy_topic}",
        mode=args.mode,
        top_k=args.top_k,
        rerank=args.rerank,
        filters=args.filters,
    )
    res = await client.generate(
        request=req,
        bearer_token=context.knowledge_bearer_token,
        user_id=str(context.user.id),
        user_role=role_name,
        correlation_id=context.correlation_id,
    )
    return GetCompanyPolicyOutput(
        policy_topic=args.policy_topic,
        direct_answer=res.direct_answer,
        sufficient_evidence=res.sufficient_evidence,
        citations=res.citations,
        supporting_documents=res.supporting_documents,
        warnings=res.warnings,
        retrieved_chunks_count=res.retrieved_chunks_count,
    )


KNOWLEDGE_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        name="search_company_documents",
        description=(
            "Search enterprise documents via Nexus Knowledge POST /api/v1/retrieve, "
            "preserving chunk scores and source metadata."
        ),
        category="knowledge",
        input_schema=SearchCompanyDocumentsInput,
        output_schema=SearchCompanyDocumentsOutput,
        required_permissions=(Permission.RECORDS_READ,),
        requires_approval=False,
        timeout_seconds=30.0,
        handler=_handle_search_company_documents,
    ),
    ToolDefinition(
        name="get_company_policy",
        description=(
            "Retrieve grounded company policy guidance and citations via Nexus Knowledge "
            "POST /api/v1/generate."
        ),
        category="knowledge",
        input_schema=GetCompanyPolicyInput,
        output_schema=GetCompanyPolicyOutput,
        required_permissions=(Permission.RECORDS_READ,),
        requires_approval=False,
        timeout_seconds=30.0,
        handler=_handle_get_company_policy,
    ),
]
