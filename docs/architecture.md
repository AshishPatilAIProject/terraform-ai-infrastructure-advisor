# Terraform AI Infrastructure Advisor: architecture

The interactive version of this document is [`ui/architecture.html`](../ui/architecture.html). It is served at `/ui/architecture.html` and embedded in the showcase UI under "How it works". This file covers the same content as text.

The diagram is grounded in the code at commit `8aacfee`. The showcase UI files (`api/ui.py`, `api/rate_limit.py`, `ui/*`) and the changes to `api/main.py` were not committed when the diagram was drawn. Their evidence links therefore resolve only after those files are committed and `SOURCE.commit` in `ui/architecture.html` is updated to that commit.

## Components

| Component | Role | What it does |
|---|---|---|
| Browser (`/ui`) | Client | The showcase page. Takes an uploaded `.tf` file or a bundled sample, shows workflow progress node by node, and shows the results and the report. |
| FastAPI | API | `api/main.py` holds the original REST endpoints (`/review`, `/review/file`, `/review/file/report`, `/report`). `api/ui.py` adds the job API the UI uses (`/api/meta`, `/api/jobs`, `/api/jobs/{id}`, `/api/reports/{id}`, `/api/reports/{id}/download`). Starting a review is rate limited (`api/rate_limit.py`). Swagger and ReDoc are off unless `ENABLE_API_DOCS=1`. |
| LangGraph workflow | Orchestrator | `StateGraph(AnalysisState)` with 13 nodes and 2 conditional routers. Every node reads and writes one shared `AnalysisState`. |
| Terraform parser | Rule-based | A regex extracts resource type/name pairs. No attributes are parsed. |
| Security rules | Rule-based | Two string checks: `0.0.0.0/0` in `cidr_blocks`, and an S3 bucket without server-side encryption. |
| Compliance mapper | Rule-based | Maps finding categories to CIS, SOC2 and PCI-DSS controls and adds one finding per framework. |
| Cost rules | Rule-based | Flags a missing S3 lifecycle policy, missing S3 Intelligent Tiering, and oversized EC2 instance types. |
| Dedup + score | Rule-based | Keeps the first finding per category and scores HIGH 10, MEDIUM 5, LOW 1. The total drives routing. |
| gpt-4.1-mini (OpenAI) | LLM | Six graph nodes call the Responses API: security agent, compliance advisor, cost advisor, executive summary, remediation plan, Terratest. |
| HTML report builder | Rule-based | `generate_html_report(state)` renders the whole state as one self-contained HTML dashboard. |
| Report file | Storage | `reports/report.html`, overwritten by every run. No per-run reports are kept. The UI holds only the latest run's report in memory. |

## Rate limits

Only starting a review is limited, because each review makes six OpenAI calls. The page, polling and reports are not limited.

| Limit | Default | Environment variable |
|---|---|---|
| Reviews one visitor may start in any 60 minutes | 3 | `REVIEWS_PER_IP_PER_HOUR` |
| Reviews all visitors together may start in any 24 hours | 20 | `REVIEWS_PER_DAY` |
| Reviews running at the same time | 1 | `MAX_CONCURRENT_REVIEWS` |

- Over a limit, the API answers `429` with a `Retry-After` header, and the page shows the message.
- Invalid uploads are rejected before the limiter runs, so they don't use up quota.
- The same limits cover the original `/review*` endpoints.
- Counts are kept in memory and reset when the server restarts.
- Behind the reverse proxy, uvicorn takes the client address from `X-Forwarded-For` (it trusts 127.0.0.1 by default).

## Flows

### 1. Run a review (`POST /api/jobs`)
1. The browser posts the uploaded file or a sample id. The API checks the `.tf` extension, the 256 KB limit and UTF-8, then asks the rate limiter for a slot.
2. The API hands the job to a single worker thread, which runs `graph.stream(state, stream_mode=["updates", "values"])`.
3. The API returns `202 {id, status: "queued"}` straight away.
4. After each node, the stream yields the node name and the full state. The worker records the node's duration and predicts the next node, mirroring the two routers.
5. The browser polls `GET /api/jobs/{id}` every second.
6. Each poll returns the finished nodes, the running node and live counters, so the page can mark tiles done, running, pending or skipped.
7. When the stream ends, the worker keeps `state.report_html` in memory as the latest report, dropping the previous one, and releases the rate-limit slot.
8. The final poll returns the result summary: score, risk level, route taken, and counts by severity and agent.

### 2. Analysis agents (inside the graph)
These nodes run in this order for every file: parse, security rules, AI security agent (JSON findings), compliance mapping, AI compliance advisor, cost rules, AI cost advisor, deduplicate and score.

### 3. High-risk path (score 20 or more)
`findings_router` sends the run to the executive summary. `risk_router` then picks `high_risk`. The remaining steps are: AI remediation plan, Terratest template, HTML report, `state.report_html`, and finally `reports/report.html` is overwritten.

### 4. Low-risk path (score below 20)
This path is the same as the high-risk one except that the remediation plan is skipped. The report shows a note saying it was skipped.

### 5. No findings
`findings_router` jumps straight from scoring to the report. The summary, remediation and Terratest nodes are skipped.

### 6. View and download (`GET /api/reports/{id}`)
- Only the latest review's report exists. An older job id gets `410 Gone`.
- The preview loads in an iframe with the `sandbox` attribute.
- The report contains unescaped LLM text. It is therefore served with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:`.
- `/download` returns the same report as an attachment named `terraform-advisor-report-<file>-<timestamp>.html`.

## Scenarios to try in the UI

| Sample | What to look for |
|---|---|
| Multi-agent demo | All three agents find something, the score is well above 20, and all 13 nodes run. |
| Bare S3 bucket | Security and cost findings without the open-SSH rule. |
| Open SSH security group | One HIGH rule finding plus whatever the LLM adds. Which route runs depends on the LLM's output. |
| Hardened S3 bucket | A low score. If the LLM reports nothing, this follows the no-findings route. |

The LLM's output varies between runs, so the same file can score differently and take a different route.

## Evidence (commit `8aacfee`, plus the uncommitted UI files)

| Component | Source |
|---|---|
| Browser | `ui/index.html:1-180`, `ui/app.js:1-376` |
| FastAPI | `api/main.py:28-64`, `api/ui.py:302-426`, `api/rate_limit.py:38-119` |
| LangGraph workflow | `graphs/review_graph.py:275-416`, `models/analysis_state.py:7-32` |
| Terraform parser | `services/terraform_parser.py:3-18` |
| Security rules | `services/security_checks.py:4-41` |
| Compliance mapper | `services/agents/compliance_agent.py:23-114`, `services/compliance_mapping.py:3-27` |
| Cost rules | `services/agents/cost_agent.py:17-145` |
| Dedup + score | `services/deduplication.py:5-17`, `services/risk_scoring.py:1-11`, `graphs/review_graph.py:154-194` |
| gpt-4.1-mini | `services/agents/security_agent.py:14-25`, `services/compliance_report_generator.py:9-52`, `services/cost_report_generator.py:9-49`, `services/executive_summary_generator.py:16-45`, `services/remediation_generator.py:10-33`, `services/test_generator.py:9-18` |
| HTML report builder | `services/report_generator.py:6-779` |
| Report file | `graphs/review_graph.py:244-256` |

## Assumptions and notes

- Nothing in the diagram is assumed: every component and step cites code.
- The Terratest step reflects a known bug. `prompts/generate_test_prompt.md` contains `<code>` where `{terraform_code}` should be, so the model never sees the Terraform file.
- `services/terraform_reviewer.py` duplicates the security agent and is not wired into the graph, so it is not drawn.
- The original REST endpoints (`POST /review`, `/review/file`, `/review/file/report`, `GET /report`) run the graph synchronously, within the same rate limits. They are not drawn as separate flows because their graph path is the same as flows 2 to 5.

## Flows (static)

Generated from `ui/architecture.html` with the architecture-diagram skill's `spec.js export --mermaid`.

### Run a review (POST /api/jobs)

What happens after you press Run with sample file or Analyze uploaded file.

```mermaid
sequenceDiagram
  participant n_user as Browser · /ui
  participant n_api as FastAPI
  participant n_graph as LangGraph
  autonumber 1
  n_user->>n_api: Submit Terraform — POST /api/jobs
  n_api->>n_graph: Start the workflow in a worker thread — graph.stream()
  n_api->>n_user: Return a job id — 202 Accepted
  n_graph->>n_api: Stream node updates — (node, state)
  n_user->>n_api: Poll for progress — GET /api/jobs/{id}
  n_api->>n_user: Progress snapshot — 200 OK
  n_api->>n_api: Keep only the latest report — in memory
  n_api->>n_user: Results — 200 OK · status done
```

### Analysis agents (inside the graph)

These nodes run for every file. Rule-based checks and LLM calls alternate, and all of them add findings to one shared AnalysisState.

```mermaid
sequenceDiagram
  participant n_graph as LangGraph
  participant n_parser as Terraform parser
  participant n_sec as Security rules
  participant n_llm as gpt-4.1-mini
  participant n_comp as Compliance
  participant n_cost as Cost rules
  participant n_scoring as Dedup + score
  autonumber 1
  n_graph->>n_parser: Parse resources — parse_terraform()
  n_graph->>n_sec: Security rules — run_security_checks()
  n_graph->>n_llm: AI security agent — responses.create
  n_graph->>n_comp: Compliance mapping — run_compliance_agent()
  n_graph->>n_llm: AI compliance advisor — responses.create
  n_graph->>n_cost: Cost rules — run_cost_agent()
  n_graph->>n_llm: AI cost advisor — responses.create
  n_graph->>n_scoring: Deduplicate and score — dedup -#62; score
```

### High-risk path (score 20 or more)

risk_router sends a score of 20 or more through the AI remediation plan before the Terratest.

```mermaid
sequenceDiagram
  participant n_scoring as Dedup + score
  participant n_graph as LangGraph
  participant n_llm as gpt-4.1-mini
  participant n_report as HTML report
  participant n_store as Report file
  autonumber 1
  n_scoring->>n_graph: Route on findings and score — findings_router · risk_router
  n_graph->>n_llm: Executive summary — responses.create
  n_graph->>n_llm: AI remediation plan — responses.create
  n_graph->>n_llm: Terratest template — responses.create
  n_graph->>n_report: Build the HTML report — generate_html_report(state)
  n_report->>n_graph: Report back in state — state.report_html
  n_graph->>n_store: Replace the report file — write reports/report.html
```

### Low-risk path (score below 20)

Below the threshold the remediation plan is skipped. The summary and the Terratest still run.

```mermaid
sequenceDiagram
  participant n_scoring as Dedup + score
  participant n_graph as LangGraph
  participant n_llm as gpt-4.1-mini
  participant n_report as HTML report
  participant n_store as Report file
  autonumber 1
  n_scoring->>n_graph: Route on findings and score — findings_router · risk_router
  n_graph->>n_llm: Executive summary — responses.create
  n_graph->>n_llm: Terratest template — responses.create
  n_graph->>n_report: Build the HTML report — generate_html_report(state)
  n_report->>n_graph: Report back in state — state.report_html
  n_graph->>n_store: Replace the report file — write reports/report.html
```

### No findings

A file that passes every check skips the summary, remediation and Terratest steps.

```mermaid
sequenceDiagram
  participant n_scoring as Dedup + score
  participant n_graph as LangGraph
  participant n_report as HTML report
  participant n_store as Report file
  autonumber 1
  n_scoring->>n_graph: Route on findings — findings_router
  n_graph->>n_report: Build the HTML report — generate_html_report(state)
  n_report->>n_graph: Report back in state — state.report_html
  n_graph->>n_store: Replace the report file — write reports/report.html
```

### View and download (GET /api/reports/{id})

The report preview, the Open report button and the Download report button. Only the latest review's report exists.

```mermaid
sequenceDiagram
  participant n_user as Browser · /ui
  participant n_api as FastAPI
  autonumber 1
  n_user->>n_api: Request the report — GET /api/reports/{id}
  n_api->>n_user: Serve with a strict CSP — 200 OK
  n_user->>n_api: Download — GET /api/reports/{id}/download
  n_api->>n_user: Report file — 200 OK · attachment
```
