from typing import Any

from app.agents.runtime import AgentRuntime
from app.core.errors import AppError
from app.graph.state import AgentError, AgentState, ResearchResult
from app.tools.base import ToolError


class ResearchAgent:
    """Retrieves enterprise policy and document evidence via Nexus Knowledge tools."""

    name = "research_agent"

    async def run(self, state: AgentState, runtime: AgentRuntime) -> dict[str, Any]:
        plan = state.get("task_plan")
        queries = (plan.research_queries if plan else []) or [state["user_request"][:200]]

        tool_calls_used = 0
        current_total_calls = state.get("tool_call_count", 0)
        max_calls = state.get("max_tool_calls", 15)

        all_citations: list[dict[str, Any]] = []
        evidence_gaps: list[str] = []
        summaries: list[str] = []
        insufficient_any = False

        for query in queries[:3]:
            try:
                if "policy" in query.lower():
                    topic = query.lower().replace("company policy", "").strip() or "payment policy"
                    result = await runtime.call_tool(
                        "get_company_policy",
                        {"policy_topic": topic, "top_k": 5},
                        current_total_calls + tool_calls_used,
                        max_calls,
                    )
                    tool_calls_used += 1
                    data = result.model_dump()
                    citations = data.get("citations") or []
                    all_citations.extend(citations)
                    if data.get("direct_answer"):
                        summaries.append(str(data["direct_answer"]))
                    for warning in data.get("warnings") or []:
                        evidence_gaps.append(str(warning))
                    if not data.get("sufficient_evidence", False):
                        insufficient_any = True
                        evidence_gaps.append(f"Insufficient policy evidence for '{query}'.")
                else:
                    result = await runtime.call_tool(
                        "search_company_documents",
                        {"query": query, "top_k": 5},
                        current_total_calls + tool_calls_used,
                        max_calls,
                    )
                    tool_calls_used += 1
                    data = result.model_dump()
                    chunks = data.get("results") or []
                    for idx, chunk in enumerate(chunks, start=1):
                        all_citations.append(
                            {
                                "citation_id": idx,
                                "doc_id": chunk.get("doc_id"),
                                "filename": chunk.get("filename"),
                                "section_title": chunk.get("section_title", "Document"),
                                "section_path": chunk.get("section_path", []),
                                "page_start": chunk.get("page_start"),
                                "page_end": chunk.get("page_end"),
                                "excerpt": chunk.get("text", ""),
                                "score": chunk.get("score"),
                            }
                        )
                    if chunks:
                        top_excerpt = str(chunks[0].get("text") or "").strip()
                        summaries.append(
                            f"Retrieved {len(chunks)} relevant document section(s) for '{query}': "
                            f"{top_excerpt}"
                        )
                    if data.get("insufficient_evidence"):
                        insufficient_any = True
                        evidence_gaps.append(f"Insufficient document evidence for '{query}'.")
            except (ToolError, AppError) as exc:
                return {
                    "selected_agent": self.name,
                    "tool_call_count": tool_calls_used,
                    "research_results": ResearchResult(
                        summary=f"Research unavailable: {exc.message}",
                        queries_executed=queries,
                        citations=all_citations,
                        insufficient_evidence=True,
                        evidence_gaps=[exc.message],
                    ),
                    "errors": [
                        AgentError(
                            agent=self.name,
                            code=exc.code,
                            message=exc.message,
                            recoverable=True,
                        )
                    ],
                    "execution_trace": [f"research_agent:error:{exc.code}"],
                }
            except Exception as exc:
                return {
                    "selected_agent": self.name,
                    "tool_call_count": tool_calls_used,
                    "research_results": ResearchResult(
                        summary=f"Research failed: {exc}",
                        queries_executed=queries,
                        citations=all_citations,
                        insufficient_evidence=True,
                        evidence_gaps=[str(exc)],
                    ),
                    "errors": [
                        AgentError(
                            agent=self.name,
                            code="RESEARCH_UNAVAILABLE",
                            message=str(exc),
                            recoverable=True,
                        )
                    ],
                    "execution_trace": ["research_agent:error:RESEARCH_UNAVAILABLE"],
                }

        summary_text = (
            " ".join(summaries)
            if summaries
            else f"Retrieved {len(all_citations)} citation(s) across {len(queries)} query/queries."
        )
        return {
            "selected_agent": self.name,
            "tool_call_count": tool_calls_used,
            "research_results": ResearchResult(
                summary=summary_text,
                queries_executed=queries,
                citations=all_citations,
                insufficient_evidence=insufficient_any or len(all_citations) == 0,
                evidence_gaps=evidence_gaps,
            ),
            "execution_trace": [f"research_agent:citations={len(all_citations)}"],
        }
