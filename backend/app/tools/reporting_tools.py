import json
from typing import Any

from pydantic import BaseModel, Field

from app.integrations.llm_gateway import ChatMessage
from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition


class ReportSection(BaseModel):
    heading: str
    source_type: str = "combined"
    content: str


class GenerateStructuredReportInput(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    objective: str = Field(min_length=3, max_length=1000)
    database_facts: list[str] = Field(default_factory=list)
    document_evidence: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)


class GenerateStructuredReportOutput(BaseModel):
    title: str
    executive_summary: str
    sections: list[ReportSection]
    key_metrics: dict[str, Any]
    citations: list[dict[str, Any]]
    limitations: list[str]


async def _handle_generate_structured_report(
    args: GenerateStructuredReportInput, context: ToolContext
) -> GenerateStructuredReportOutput:
    if context.llm_gateway is not None:
        messages = [
            ChatMessage(
                role="system",
                content=(
                    "You are an enterprise analyst. Synthesize ONLY the provided database_facts, "
                    "document_evidence, metrics, citations, and evidence_gaps into a structured "
                    "report. Clearly distinguish verified database facts from document-derived "
                    "evidence. Do not invent data or citations."
                ),
            ),
            ChatMessage(
                role="user",
                content=json.dumps(args.model_dump(), default=str),
            ),
        ]
        return await context.llm_gateway.generate_structured(
            messages=messages,
            output_schema=GenerateStructuredReportOutput,
            tier="reasoning",
        )

    db_facts = args.database_facts or args.findings
    doc_evidence = args.document_evidence

    summary_parts = [f"Report for: {args.objective}."]
    if db_facts:
        summary_parts.append(f"Verified {len(db_facts)} database fact(s).")
    if doc_evidence:
        summary_parts.append(
            f"Incorporated {len(doc_evidence)} document-derived insight(s) with "
            f"{len(args.citations)} citation(s)."
        )
    if args.evidence_gaps:
        summary_parts.append(f"Identified {len(args.evidence_gaps)} evidence gap(s).")

    sections: list[ReportSection] = []
    if db_facts:
        sections.append(
            ReportSection(
                heading="Verified Database Facts (PostgreSQL)",
                source_type="database",
                content="\n".join(f"- {item}" for item in db_facts),
            )
        )
    if doc_evidence or args.citations:
        doc_lines = [f"- {item}" for item in doc_evidence]
        for cit in args.citations:
            doc_id = cit.get("doc_id", "unknown")
            filename = cit.get("filename", "unknown")
            section = cit.get("section_title", "Document")
            doc_lines.append(f"- Source [{doc_id}] ({filename} · {section})")
        sections.append(
            ReportSection(
                heading="Document-Derived Evidence (Nexus Knowledge)",
                source_type="knowledge",
                content="\n".join(doc_lines),
            )
        )
    if not sections:
        sections.append(
            ReportSection(
                heading="Summary",
                source_type="none",
                content="No upstream findings provided.",
            )
        )

    return GenerateStructuredReportOutput(
        title=args.title,
        executive_summary=" ".join(summary_parts),
        sections=sections,
        key_metrics=args.metrics,
        citations=args.citations,
        limitations=args.evidence_gaps,
    )


REPORTING_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        name="generate_structured_report",
        description=(
            "Produce a validated structured report distinguishing verified database facts "
            "from document-derived evidence, preserving citations and limitations."
        ),
        category="reporting",
        input_schema=GenerateStructuredReportInput,
        output_schema=GenerateStructuredReportOutput,
        required_permissions=(Permission.WORKFLOWS_RUN,),
        requires_approval=False,
        timeout_seconds=60.0,
        handler=_handle_generate_structured_report,
    ),
]
