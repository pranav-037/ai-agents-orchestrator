import json
from typing import Any

from pydantic import BaseModel, Field

from app.integrations.llm_gateway import ChatMessage
from app.security.rbac import Permission
from app.tools.base import ToolContext, ToolDefinition


class ReportSection(BaseModel):
    heading: str
    content: str


class GenerateStructuredReportInput(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    objective: str = Field(min_length=3, max_length=1000)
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
                    "You are an enterprise analyst. Synthesize ONLY the provided findings, "
                    "metrics, citations, and evidence gaps into a structured report. "
                    "Do not invent data or citations."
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

    summary_parts = [f"Report for: {args.objective}."]
    if args.findings:
        summary_parts.append(f"Compiled {len(args.findings)} verified finding(s).")
    if args.evidence_gaps:
        summary_parts.append(f"Identified {len(args.evidence_gaps)} evidence gap(s).")

    sections = [
        ReportSection(
            heading="Verified Findings",
            content="\n".join(f"- {item}" for item in args.findings)
            if args.findings
            else "No findings provided.",
        )
    ]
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
            "Produce a validated structured report preserving metrics, citations, and limitations."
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
