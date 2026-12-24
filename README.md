# Terraform AI Infrastructure Advisor

Terraform AI Infrastructure Advisor is an AI-powered Infrastructure-as-Code (IaC) security and governance platform built using Python, OpenAI, LangGraph, FastAPI, and Terraform.

The platform combines deterministic rule-based analysis with LLM-powered advisory agents to identify security risks, assess compliance, discover cost optimization opportunities, calculate infrastructure risk scores, generate executive summaries, produce remediation plans, create Terratest templates, and generate interactive HTML dashboard reports.

The analysis workflow is orchestrated using LangGraph with conditional routing, enabling a multi-agent architecture that dynamically adapts its execution based on the infrastructure's risk profile.

The platform is accessible through:

* Command Line Interface (CLI)
* FastAPI REST API
* File Upload API
* Interactive HTML Dashboard Reports


---

## Dashboard Overview
![Dashboard](screenshots/dashboard-overview.png)

### Executive Summary and Infra Inventory
![Dashboard](screenshots/executive-summary-infra-inventory.png)

### Security Findings (Deterministic rule based + LLM)
![Findings](screenshots/security-findings.png)

### Compliance Findings (Deterministic rule based + LLM)
![Findings](screenshots/compliance-deterministic-and-llm.png)

### Cost Optimizations (Deterministic rule based + LLM)
![Findings](screenshots/cost-deterministic-plus-llm.png)

### Remediation Plan (LLM based)
![Findings](screenshots/remedeation-plan-llm.png)

### Terratests (LLM based)
![Findings](screenshots/terratest-llm.png)

## Key Capabilities

### Infrastructure Analysis

* Terraform resource parsing
* Resource inventory generation
* Infrastructure metadata extraction

### Security Analysis

* Rule-based security checks
* AI-powered infrastructure review
* Finding categorization
* Severity normalization
* Security finding deduplication

### Multi-Agent Architecture

* Security Agent
* Compliance Agent
* Cost Optimization Agent
* AI Compliance Advisor
* AI Cost Advisor

### Compliance & Governance

* CIS AWS Foundations mapping
* SOC2 control mapping
* PCI-DSS control mapping
* AI-generated compliance assessment

### Cost Optimization

* Infrastructure cost analysis
* Storage optimization recommendations
* EC2 rightsizing recommendations
* AI-generated cost optimization report

### Risk Assessment

* Infrastructure risk scoring
* Overall security posture evaluation
* Risk-aware execution paths
* Conditional workflow routing

### AI Infrastructure Advisor

* Executive summary generation
* AI remediation planning
* Terraform fix recommendations
* Executive compliance assessment
* Executive cost optimization assessment

### Infrastructure Testing

* AI-generated Terratest templates
* Infrastructure validation templates

### Reporting

* Interactive HTML dashboard
* Executive dashboard
* Infrastructure inventory
* Security findings
* Compliance impact report
* Cost optimization report
* Workflow execution visualization
* Multi-Agent architecture diagram
* Generated Terratest scripts

### API & Automation

* Command Line Interface (CLI)
* FastAPI REST API
* Terraform file upload API
* HTML report generation

### Workflow Orchestration

* LangGraph workflow engine
* Multi-Agent orchestration
* Conditional routing
* Dynamic execution based on infrastructure risk

## Showcase UI

A simple web page for trying the platform end to end. Start the API server:

```bash
uvicorn api.main:app --reload
```

Then open `http://127.0.0.1:8000/ui/` and either:

* upload a Terraform (`.tf`) file and press **Analyze uploaded file**, or
* pick a bundled sample and press **Run with sample file**.

The page shows each LangGraph node as it runs, including which nodes the risk router skipped. It then shows the risk score, the findings and a preview of the HTML report, with buttons to open or download the report.

Reports are not stored. Every run overwrites `reports/report.html`, and the page can open or download only the latest run's report.

Every review makes live OpenAI calls, so starting one is rate limited:

| Limit | Default | Environment variable |
| --- | --- | --- |
| Reviews per visitor per hour | 3 | `REVIEWS_PER_IP_PER_HOUR` |
| Reviews per day, all visitors together | 20 | `REVIEWS_PER_DAY` |
| Reviews running at the same time | 1 | `MAX_CONCURRENT_REVIEWS` |

When a limit is reached, the API returns `429` with a `Retry-After` header.

**How it works** at the bottom of the page embeds an interactive architecture diagram ([`ui/architecture.html`](ui/architecture.html), text version in [`docs/architecture.md`](docs/architecture.md)). It was built with the [architecture-diagram skill](https://github.com/konraddzbik/architecture-diagram-skill) and lets you step through each flow.

| Method | Endpoint                         | Description                                   |
| ------ | -------------------------------- | --------------------------------------------- |
| GET    | /ui/                             | Showcase page                                 |
| GET    | /api/meta                        | Samples, pipeline nodes, risk threshold       |
| POST   | /api/jobs                        | Start a review (`terraform_file` or `sample`) |
| GET    | /api/jobs/{id}                   | Job progress and results                      |
| GET    | /api/reports/{id}                | View the latest run's report                  |
| GET    | /api/reports/{id}/download       | Download the latest run's report              |

## Deploy to AWS (Lightsail)

The showcase runs on a single small AWS Lightsail instance (`infra/`). On it, Caddy serves HTTPS with a Let's Encrypt certificate and forwards to one uvicorn worker. A static IP and a Route 53 record in an existing zone give it the address `https://<subdomain>.<zone>/ui/`. The cost is about US$7 a month plus OpenAI usage, which the rate limits keep small.

Real values (account ID, domain, your IP, state bucket name) live only in git-ignored files. Each one has a committed `*.example` template.

**1. State bucket (once).** `infra/state-bucket/` creates a private S3 bucket for this project's Terraform state. The bucket blocks all public access, keeps every state version (versioning on) and requires HTTPS. It is a separate stack because a stack cannot safely own the bucket that holds its own state.

```bash
cd infra/state-bucket
cp terraform.tfvars.example terraform.tfvars   # account id + bucket name
terraform init
terraform apply
```

**2. Infrastructure.**

```bash
cd infra
cp backend.hcl.example backend.hcl             # bucket from step 1
cp terraform.tfvars.example terraform.tfvars   # account, zone, subdomain, your IP for SSH
terraform init -backend-config=backend.hcl
terraform plan -out=tfadvisor.tfplan
terraform apply tfadvisor.tfplan
cd ..
infra/deploy.sh                               # code + OpenAI key over SSH; rerun after code changes
```

`deploy.sh` reads `OPENAI_API_KEY` from your local `.env` and writes it to a root-only file on the server. The key never goes into Terraform state or instance user data.

The state of `infra/` is stored only in this project's bucket and is not shared with any other stack. It tracks every resource this project creates:

* the Lightsail instance, key pair, static IP and its attachment
* the firewall rules
* the A record (the Route 53 zone itself is only read)

**Tear down.** Run `terraform destroy` in `infra/` first; it removes everything the project created and nothing else. Then run `terraform destroy` in `infra/state-bucket/` to delete the bucket and its stored state versions.

## REST API

The platform exposes its LangGraph workflow through FastAPI.

### Available Endpoints

| Method | Endpoint            | Description                                    |
| ------ | ------------------- | ---------------------------------------------- |
| GET    | /                   | Health Check                                   |
| POST   | /review             | Analyze Terraform code from JSON payload       |
| POST   | /review/file        | Upload Terraform file for analysis             |
| POST   | /review/file/report | Upload Terraform file and generate HTML report |
| GET    | /report             | View latest generated HTML dashboard           |

### Swagger Documentation

The interactive API docs (`/docs`, `/redoc`, `/openapi.json`) are off by default. To turn them on locally, add this line to `.env` and restart the server:

```env
ENABLE_API_DOCS=1
```

Then open `http://127.0.0.1:8000/docs` to explore and test all API endpoints. The page header also shows an **API docs** link.

## LangGraph Workflow Orchestration

The platform is orchestrated using **LangGraph**, where each stage operates on a shared `AnalysisState`. The workflow combines deterministic analysis, AI-powered advisory agents, and conditional routing to dynamically adapt execution based on the infrastructure's risk profile.


## Platform Architecture

```text
                        Terraform Code
                               │
                               ▼
                        FastAPI / CLI
                               │
                               ▼
                    LangGraph Workflow Engine
                               │
                               ▼
                      Parse Terraform Resources
                               │
                               ▼
                     Rule-Based Security Checks
                               │
                               ▼
                     AI Security Review Agent
                               │
                               ▼
                Compliance Mapping Agent
                               │
                               ▼
                  AI Compliance Advisor
                               │
                               ▼
                  Cost Optimization Agent
                               │
                               ▼
                    AI Cost Advisor
                               │
                               ▼
                 Deduplication & Risk Scoring
                               │
                               ▼
                    Conditional Routing
                     (Risk-Aware Execution)
                               │
                ┌──────────────┴──────────────┐
                │                             │
                ▼                             ▼
          Low Risk Path                 High Risk Path
                │                             │
                ▼                             ▼
     Executive Summary            Executive Summary
                │                             │
                ├──────────────┐              │
                ▼              ▼              ▼
      HTML Report       Terratest      AI Remediation Plan
          Generation     Generation            │
                │              │               ▼
                └──────────────┴──────► HTML Report
                                       Generation

```

## Multi-Agent Workflow
![Dashboard](screenshots/Multi-Agent-Arch-Dia.png)

### HTML Infrastructure Advisor Report

The platform generates an interactive HTML dashboard that consolidates deterministic analysis and AI-powered insights into a single executive report.

The dashboard includes:

* Infrastructure Risk Score
* Infrastructure Inventory
* Agent Breakdown
* Workflow Execution Status
* Executive Summary
* Security Findings
* Compliance Impact
* AI Compliance Advisor
* Cost Optimization Opportunities
* AI Cost Advisor
* AI Remediation Plan
* Generated Terratest Template

**Generated Report**
- reports/report.html

## Project Structure

```text
terraform-ai-reviewer/
├── .env
├── .gitignore
├── README.md
├── reviewer.py                         # CLI entry point
│
├── api/
│   ├── main.py                         # FastAPI app
│   └── schemas.py                      # Request/response models
│
├── graphs/
│   └── review_graph.py                 # LangGraph workflow
│
├── models/
│   ├── __init__.py
│   ├── finding.py                      # Finding dataclass
│   └── analysis_state.py               # Shared workflow state
│
├── prompts/
│   ├── security_check_ai_prompt.md
│   ├── generate_summary_prompt.md
│   ├── generate_remediation_prompt.md
│   ├── generate_test_prompt.md
│   ├── generate_compliance_report_prompt.md
│   └── generate_cost_report_prompt.md
│
├── reports/
│   └── report.html                     # Generated HTML report
│
├── services/
│   ├── terraform_parser.py
│   ├── security_checks.py
│   ├── terraform_reviewer.py
│   ├── deduplication.py
│   ├── risk_scoring.py
│   ├── normalization.py
│   ├── executive_summary_generator.py
│   ├── remediation_generator.py
│   ├── test_generator.py
│   ├── compliance_mapping.py
│   ├── compliance_report_generator.py
│   ├── cost_report_generator.py
│   ├── report_generator.py
│   ├── report_storage.py
│   └── agents/
│       ├── security_agent.py
│       ├── compliance_agent.py
│       └── cost_agent.py
│
└── tests/
    ├── sample1LowRiskScore.tf
    ├── sample2HighRiskScore.tf
    ├── sample3WithNoRiskScore.tf
    └── multi_agent_sample.tf
```

---

## Installation

### Clone Repository

```bash
git clone https://github.com/AshishPatilAIProject/terraform-ai-infrastructure-advisor.git

cd terraform-ai-infrastructure-advisor
```

### Create Virtual Environment

```bash
python -m venv venv
```

Activate:

Windows:

```bash
venv\Scripts\activate
```

Linux / Mac:

```bash
source venv/bin/activate
```

### Install Dependencies

```bash
pip install openai python-dotenv
```

Install FastAPI and Uvicorn (for the API server):

```bash
pip install fastapi uvicorn
```

### Configure Environment

Create:

```text
.env
```

```env
OPENAI_API_KEY=your_api_key_here
```

---

## Usage

Review Terraform:

```bash
python reviewer.py tests\sample1.tf
```

Console output:

```text
Parsed: {'resources': [{'type': 'aws_s3_bucket', 'name': 'data'}, {'type': 'aws_security_group', 'name': 'web'}, {'type': 'aws_instance', 'name': 'app'}]}
Security Findings: 1
Security Agent Findings: 4
Compliance Agent Findings: 3
Generated Compliance Report
Cost Agent Findings: 3
Generated Cost Report
Deduplicated: 11 -> 10
Risk Score: 52
.
.
.
```   
## Release History

### v0.1.0 (Completed)

* Terraform Security Review
* Rule-Based Security Engine
* OpenAI Infrastructure Analysis
* Risk Scoring Engine
* Terratest Generation

### v0.2.0 (Completed)

* LangGraph Workflow Engine
* AnalysisState Pipeline
* Deduplication Engine
* Executive Summary Generator
* AI Remediation Generator
* Interactive HTML Dashboard

### v0.3.0 (Completed)

* FastAPI REST API
* Swagger Documentation
* File Upload API
* HTML Report Endpoint
* LangGraph Workflow Engine
* Conditional Routing
* Interactive HTML Dashboard

### v0.4.0 (Completed)

* Multi-Agent Architecture
* Security Agent
* Compliance Agent
* Cost Optimization Agent
* Compliance Mapping (CIS AWS Foundations, SOC2, PCI-DSS)
* Infrastructure Inventory
* Agent Breakdown Dashboard
* Multi-Agent Workflow Visualization
* AI Compliance Advisor
* AI Cost Advisor
* Enhanced HTML Dashboard
* AI-Powered Compliance Assessment
* AI-Powered Cost Optimization Report
* Multi-Agent Architecture Diagram

### v0.5.0 (Planned)

* Drift Detection Agent
* Terraform Plan Analysis
* GitHub Pull Request Review Bot
* PDF Report Export
* CloudFormation Support
* Kubernetes Manifest Support
* Parallel Agent Execution
* Agent Memory & Context Sharing

## Learning Objectives

This project was built to explore modern AI engineering patterns for Infrastructure-as-Code (IaC) analysis, including:

* Python application development
* Terraform Infrastructure-as-Code analysis
* OpenAI API integration
* Prompt engineering and AI system design
* LangGraph workflow orchestration
* Multi-Agent AI architecture
* Shared state management with AnalysisState
* Deterministic rule engines
* AI-powered infrastructure advisory
* Infrastructure security analysis
* Compliance mapping (CIS, SOC2, PCI-DSS)
* Cost optimization analysis
* Conditional workflow routing
* FastAPI REST API development
* Interactive HTML dashboard generation
* AI-assisted developer productivity tools

---
