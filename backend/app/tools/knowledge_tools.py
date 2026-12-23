from typing import Any

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.integrations.nexus_knowledge import KnowledgeChunk, NexusKnowledgeClient
from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition


class SearchCompanyDocumentsInput(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)
    filters: dict[str, Any] | None = None


class SearchCompanyDocumentsOutput(BaseModel):
    query: str
    answer: str | None = None
    chunks: list[KnowledgeChunk]
    total_matches: int
    insufficient_evidence: bool


async def _handle_search_company_documents(
    args: SearchCompanyDocumentsInput, context: ToolContext
) -> SearchCompanyDocumentsOutput:
    client = context.knowledge_client or NexusKnowledgeClient(get_settings())
    role_name = context.user.role.name if context.user.role else None
    result = await client.query(
        query=args.query,
        top_k=args.top_k,
        filters=args.filters,
        user_role=role_name,
        correlation_id=context.correlation_id,
    )
    return SearchCompanyDocumentsOutput(
        query=result.query,
        answer=result.answer,
        chunks=result.chunks,
        total_matches=result.total_matches,
        insufficient_evidence=result.insufficient_evidence,
    )


class GetCompanyPolicyInput(BaseModel):
    policy_topic: str = Field(min_length=2, max_length=200)
    department: str | None = Field(default=None, max_length=64)
    top_k: int = Field(default=5, ge=1, le=10)


class GetCompanyPolicyOutput(BaseModel):
    policy_topic: str
    summary: str | None = None
    citations: list[KnowledgeChunk]
    insufficient_evidence: bool


async def _handle_get_company_policy(
    args: GetCompanyPolicyInput, context: ToolContext
) -> GetCompanyPolicyOutput:
    client = context.knowledge_client or NexusKnowledgeClient(get_settings())
    role_name = context.user.role.name if context.user.role else None
    filters: dict[str, Any] = {"document_type": "policy"}
    if args.department:
        filters["department"] = args.department

    result = await client.query(
        query=f"Company policy: {args.policy_topic}",
        top_k=args.top_k,
        filters=filters,
        user_role=role_name,
        correlation_id=context.correlation_id,
    )
    return GetCompanyPolicyOutput(
        policy_topic=args.policy_topic,
        summary=result.answer,
        citations=result.chunks,
        insufficient_evidence=result.insufficient_evidence,
    )


KNOWLEDGE_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        name="search_company_documents",
        description=(
            "Search enterprise documents via Nexus Knowledge REST API, preserving citations."
        ),
        category="knowledge",
        input_schema=SearchCompanyDocumentsInput,
        output_schema=SearchCompanyDocumentsOutput,
        required_permissions=(Permission.RECORDS_READ,),
        requires_approval=False,
        timeout_seconds=20.0,
        handler=_handle_search_company_documents,
    ),
    ToolDefinition(
        name="get_company_policy",
        description="Retrieve official company policy guidance and citations from Nexus Knowledge.",
        category="knowledge",
        input_schema=GetCompanyPolicyInput,
        output_schema=GetCompanyPolicyOutput,
        required_permissions=(Permission.RECORDS_READ,),
        requires_approval=False,
        timeout_seconds=20.0,
        handler=_handle_get_company_policy,
    ),
]
