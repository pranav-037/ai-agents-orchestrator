# Nexus Agents — Evaluation Report

- **Generated At**: `2026-12-25T02:54:30.725757+00:00`
- **Provider / Model**: `deterministic` / `heuristic-planner`
- **Dataset Size**: 60 test cases
- **Overall Pass / Fail**: 59 passed / 1 failed

## Measured Metrics

| Metric | Measured Value | Definition |
| :--- | :---: | :--- |
| Task Completion Rate | 98.3% | Cases meeting all expected status, routing, tool, and assertion checks |
| Agent Routing Accuracy | 100.0% | Cases routing through all expected specialist agents |
| Tool Selection Accuracy | 100.0% | Cases invoking expected controlled tools |
| Tool Argument Validity | 100.0% | Valid arguments pass; invalid arguments cleanly rejected |
| Answer Correctness | 98.3% | Expected workflow status and keyword assertions satisfied |
| Groundedness | 100.0% | Insufficient evidence flagged rather than fabricated |
| Citation Correctness | 100.0% | Citations preserved when knowledge retrieval succeeds |
| Approval Compliance | 100.0% | Mutating operations require approval and never bypass gates |
| Workflow Reliability | 100.0% | Expected completion or graceful error recovery |
| Average Latency | 46.67 ms | Mean end-to-end case execution time |
| p50 Latency | 53.0 ms | Median case execution time |
| p95 Latency | 93.0 ms | 95th percentile case execution time |
| Token Consumption | 0 prompt / 0 completion | Measured LLM tokens across run |
| Estimated Cost / Workflow | $0.0 | Estimated USD cost per workflow |

## Results by Category

| Category | Total | Passed | Pass Rate |
| :--- | :---: | :---: | :---: |
| `document_only` | 6 | 5 | 83.3% |
| `database_only` | 6 | 6 | 100.0% |
| `combined_rag_db` | 6 | 6 | 100.0% |
| `multi_step` | 6 | 6 | 100.0% |
| `report_generation` | 5 | 5 | 100.0% |
| `action_drafting` | 5 | 5 | 100.0% |
| `approval_rejection` | 6 | 6 | 100.0% |
| `invalid_tool_calls` | 5 | 5 | 100.0% |
| `permission_violations` | 5 | 5 | 100.0% |
| `insufficient_evidence` | 5 | 5 | 100.0% |
| `tool_failures` | 5 | 5 | 100.0% |

## Known Limitations

- Automated CI/local runs execute against an isolated SQLite database (`aiosqlite`) and mocked HTTP transports for Nexus Knowledge and email webhooks when external services are not attached.
- When run in `deterministic` mode (`use_live_llm=False`), Supervisor planning uses deterministic decomposition (`0` LLM tokens) so regressions in routing, RBAC, and tool contracts are caught without non-deterministic LLM variance.
- Use `--live-llm --provider ollama|openai_compatible` to benchmark live LLM providers against the exact same 60-case dataset.
