# Nexus Agents — Workflow & Sequence Diagrams

## 1. LangGraph Orchestration Graph

The LangGraph state machine supports dynamic task decomposition, conditional routing, parallel execution of independent read-only branches (`research` and `database`), sequential synthesis (`report`), and human-in-the-loop interruption (`action` + `human_approval`).

```mermaid
flowchart TD
    START(["START"]) --> Supervisor["Supervisor Agent (Plan & Route)"]

    Supervisor -->|"needs_research only"| Research["Research Agent"]
    Supervisor -->|"needs_database only"| Database["Database Agent"]
    Supervisor -->|"needs both (parallel fan-out)"| ParallelSplit{{"Parallel Fan-Out"}}
    Supervisor -->|"direct answer / clarification"| Finalize["Supervisor Final Response"]

    ParallelSplit --> Research
    ParallelSplit --> Database

    Research --> JoinNode["Join & Evidence Check"]
    Database --> JoinNode

    JoinNode -->|"needs_report = true"| Report["Report Agent"]
    JoinNode -->|"needs_report = false & needs_action = true"| ActionPrep["Action Agent (Prepare Proposal)"]
    JoinNode -->|"needs_report = false & needs_action = false"| Finalize

    Report -->|"needs_action = true"| ActionPrep
    Report -->|"needs_action = false"| Finalize

    ActionPrep -->|"approval_required = true"| HITL["LangGraph Interrupt (Human Approval Gate)"]
    ActionPrep -->|"no action proposed / error"| Finalize

    HITL -->|"Approved"| ActionExec["Action Agent (Execute Approved Op)"]
    HITL -->|"Rejected / Expired"| Finalize

    ActionExec --> Finalize
    Finalize --> END(["END"])
```

### Key Graph Properties
1. **Conditional Routing**: The Supervisor inspects the request and user role to set `plan.steps` (`needs_research`, `needs_database`, `needs_report`, `needs_action`). It skips unneeded agents.
2. **Parallel Fan-Out**: When both `research` and `database` are required and independent, LangGraph executes both branches concurrently and merges their outputs into `AgentState` before `JoinNode`.
3. **Checkpoint Persistence**: Every node transition is checkpointed to PostgreSQL (`PostgresSaver`) keyed by `thread_id` (= `workflow_runs.id`).
4. **Human-in-the-Loop Interruption**: `ActionPrep` creates a persisted `ApprovalRequest` and calls `interrupt(...)`. Execution halts cleanly without holding worker threads. When an authorized reviewer submits an approval/rejection via API, the orchestrator resumes the graph from the exact checkpoint.

---

## 2. End-to-End Execution Sequence (With HITL Approval)

```mermaid
sequenceDiagram
    autonumber
    actor User as Enterprise User
    actor Reviewer as Approver (Manager/Admin)
    participant FE as Next.js Frontend
    participant API as FastAPI Backend
    participant LG as LangGraph + PostgresSaver
    participant NK as Nexus Knowledge API
    participant DB as PostgreSQL (Business + Audit)

    User->>FE: Submit request ("Check Acme Corp overdue invoices, policy, and send reminder")
    FE->>API: POST /api/v1/workflows/runs
    API->>DB: Insert workflow_run (status=running) + audit_log
    API->>LG: Start graph (thread_id = run_id)

    LG->>LG: Supervisor decomposes task -> [research, database, report, action]

    par Parallel Execution
        LG->>NK: Research Agent queries refund/collection policy
        NK-->>LG: Return policy chunks + citations
    and
        LG->>DB: Database Agent calls get_customer_invoices(overdue=true)
        DB-->>LG: Return Acme Corp overdue invoices
    end

    LG->>LG: Report Agent synthesizes structured summary with citations
    LG->>DB: Action Agent prepares proposed action (send_reminder_email) + idempotency_key
    LG->>DB: Persist ApprovalRequest (status=pending) + checkpoint state
    LG-->>API: Graph interrupted (status=awaiting_approval)
    API-->>FE: Return run status + report + pending approval

    Reviewer->>FE: Review proposed action & evidence
    Reviewer->>FE: Click "Approve"
    FE->>API: POST /api/v1/approvals/{approval_id}/decision (decision=approved)
    API->>API: Verify RBAC (can_approve_actions)
    API->>DB: Update ApprovalRequest (approved) + audit_log
    API->>LG: Resume graph with Command(resume={decision: approved})

    LG->>DB: Action Agent checks idempotency_key & executes operation
    LG->>DB: Write audit_log (action_executed)
    LG->>LG: Supervisor generates final response
    LG-->>API: Graph completed (status=completed)
    API-->>FE: Updated run result & audit trail
```

---

## 3. Error & Insufficient Evidence Handling Flow

```mermaid
sequenceDiagram
    participant Sup as Supervisor Agent
    participant Res as Research Agent
    participant NK as Nexus Knowledge
    participant Rep as Report Agent

    Sup->>Res: Execute research subtask
    Res->>NK: POST /api/v1/query
    alt Nexus Knowledge returns low-score or 0 chunks
        NK-->>Res: chunks=[]
        Res-->>Sup: research_result(insufficient_evidence=true, citations=[])
        Sup->>Rep: Synthesize with explicit evidence gap flag
        Rep-->>Sup: Report states "Insufficient enterprise policy evidence found"
    else Nexus Knowledge times out after bounded retries
        NK--xRes: Timeout / 503
        Res-->>Sup: error(code="KNOWLEDGE_UNAVAILABLE", recoverable=true)
        Sup-->>Sup: Surface partial results + clear warning (no fabricated answer)
    end
```
