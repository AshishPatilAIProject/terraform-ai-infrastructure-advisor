"""Backend for the showcase UI served at /ui.

A review takes a minute or so (several OpenAI calls), so the UI does not wait
on one request: POST /api/jobs starts the LangGraph workflow in a worker
thread and returns a job id, and the page polls GET /api/jobs/{id} to show
each node as it finishes.

Reports are not kept: every run replaces reports/report.html (written by the
graph's report node), and only the latest run's report is held in memory for
viewing and download. Starting a review is rate limited (api/rate_limit.py).
"""

import logging
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from api.rate_limit import client_ip, limiter
from graphs.review_graph import graph
from models.analysis_state import AnalysisState

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["showcase-ui"])

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "tests"

# Swagger UI / ReDoc / OpenAPI schema are hidden unless this is set.
API_DOCS_ENABLED = os.getenv("ENABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes")

MAX_UPLOAD_BYTES = 256 * 1024
MAX_JOBS_KEPT = 50

# Mirrors risk_router in graphs/review_graph.py; used only to predict which
# node runs next so the UI can show it as in progress.
RISK_THRESHOLD = 20

SAMPLES: Dict[str, Dict[str, str]] = {
    "multi_agent": {
        "file": "multi_agent_sample.tf",
        "label": "Multi-agent demo",
        "description": (
            "S3 bucket, SSH open to the internet and an m5.4xlarge EC2 "
            "instance. Exercises the security, compliance and cost agents."
        ),
    },
    "bare_s3": {
        "file": "sample2HighRiskScore.tf",
        "label": "Bare S3 bucket",
        "description": (
            "One S3 bucket with no encryption, versioning or public "
            "access block."
        ),
    },
    "open_ssh": {
        "file": "sample1LowRiskScore.tf",
        "label": "Open SSH security group",
        "description": "A security group that allows SSH from 0.0.0.0/0.",
    },
    "hardened_s3": {
        "file": "sample3WithNoRiskScore.tf",
        "label": "Hardened S3 bucket",
        "description": (
            "An S3 bucket with versioning, encryption and a public access "
            "block configured."
        ),
    },
}

# Graph nodes in execution order, as the UI lists them.
PIPELINE = [
    {"id": "parse", "label": "Parse Terraform", "kind": "rules"},
    {"id": "security", "label": "Security rules", "kind": "rules"},
    {"id": "security_agent", "label": "AI security agent", "kind": "llm"},
    {"id": "compliance_agent", "label": "Compliance mapping", "kind": "rules"},
    {"id": "compliance_report", "label": "AI compliance advisor", "kind": "llm"},
    {"id": "cost_agent", "label": "Cost rules", "kind": "rules"},
    {"id": "cost_report", "label": "AI cost advisor", "kind": "llm"},
    {"id": "dedup", "label": "Deduplicate findings", "kind": "rules"},
    {"id": "score", "label": "Risk scoring", "kind": "rules"},
    {"id": "executive_summary", "label": "AI executive summary", "kind": "llm"},
    {"id": "remediation", "label": "AI remediation plan", "kind": "llm"},
    {"id": "generate_tests", "label": "AI Terratest", "kind": "llm"},
    {"id": "report", "label": "HTML report", "kind": "rules"},
]

_LINEAR_NEXT = {
    "parse": "security",
    "security": "security_agent",
    "security_agent": "compliance_agent",
    "compliance_agent": "compliance_report",
    "compliance_report": "cost_agent",
    "cost_agent": "cost_report",
    "cost_report": "dedup",
    "dedup": "score",
    "remediation": "generate_tests",
    "generate_tests": "report",
}

_SECRET = re.compile(r"sk-[A-Za-z0-9_\-*]{6,}")

_executor = ThreadPoolExecutor(
    max_workers=limiter.max_concurrent, thread_name_prefix="review"
)
_lock = threading.Lock()
_jobs: Dict[str, Dict[str, Any]] = {}

# Only the most recent run's report is kept.
_latest_report: Dict[str, Optional[str]] = {"job_id": None, "html": None}


def _predict_next(node: str, values: Dict[str, Any]) -> Optional[str]:
    if node == "score":
        return "executive_summary" if values.get("findings") else "report"
    if node == "executive_summary":
        high = values.get("total_score", 0) >= RISK_THRESHOLD
        return "remediation" if high else "generate_tests"
    return _LINEAR_NEXT.get(node)


def _risk_level(score: int) -> str:
    # Same bands as services/report_generator.py
    if score >= 20:
        return "HIGH"
    if score >= 10:
        return "MEDIUM"
    return "LOW"


def _summarize(values: Dict[str, Any], nodes_run: list) -> Dict[str, Any]:
    findings = values.get("findings", [])
    score = values.get("total_score", 0)

    if "remediation" in nodes_run:
        route = "high_risk"
    elif "executive_summary" in nodes_run:
        route = "low_risk"
    else:
        route = "no_findings"

    severity = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    agents = {"security": 0, "compliance": 0, "cost": 0}
    rows = []

    for finding in findings:
        if finding.severity in severity:
            severity[finding.severity] += 1

        if finding.source in ("rule-engine", "llm"):
            agents["security"] += 1
        elif finding.source == "compliance-agent":
            agents["compliance"] += 1
        elif finding.source == "cost-agent":
            agents["cost"] += 1

        rows.append(
            {
                "title": finding.title,
                "category": finding.category,
                "severity": finding.severity,
                "source": finding.source,
                "score": finding.score,
            }
        )

    return {
        "total_score": score,
        "risk_level": _risk_level(score),
        "risk_threshold": RISK_THRESHOLD,
        "route": route,
        "resources": values.get("parsed_terraform", {}).get("resources", []),
        "severity": severity,
        "agents": agents,
        "findings": rows,
    }


def _update(job_id: str, **fields: Any) -> None:
    with _lock:
        _jobs[job_id].update(fields)


def _run_job(job_id: str, terraform_code: str) -> None:
    started = time.monotonic()
    last = started
    last_node = None
    nodes_run: list = []
    final: Dict[str, Any] = {}

    _update(job_id, status="running", current="parse")

    try:
        for mode, chunk in graph.stream(
            AnalysisState(terraform_code=terraform_code),
            stream_mode=["updates", "values"],
        ):
            if mode == "updates":
                now = time.monotonic()
                for node in chunk:
                    nodes_run.append(node)
                    last_node = node
                    with _lock:
                        _jobs[job_id]["steps"].append(
                            {"node": node, "seconds": round(now - last, 1)}
                        )
                last = now
            else:
                final = chunk
                if last_node:
                    _update(
                        job_id,
                        current=_predict_next(last_node, chunk),
                        live={
                            "findings": len(chunk.get("findings", [])),
                            "total_score": chunk.get("total_score", 0),
                        },
                    )

        with _lock:
            _latest_report["job_id"] = job_id
            _latest_report["html"] = final.get("report_html", "")

        _update(
            job_id,
            status="done",
            current=None,
            seconds=round(time.monotonic() - started, 1),
            result=_summarize(final, nodes_run),
        )

    except Exception as exc:  # surfaced to the page instead of failing silently
        logger.exception("Review job %s failed", job_id)
        message = _SECRET.sub("sk-***", str(exc))[:400]
        _update(
            job_id,
            status="error",
            current=None,
            seconds=round(time.monotonic() - started, 1),
            error=f"{type(exc).__name__}: {message}",
        )

    finally:
        limiter.release()


def _start_job(
    request: Request, terraform_code: str, source: Dict[str, str]
) -> Dict[str, Any]:
    # Raises 429 when a limit is reached; the worker releases the slot.
    limiter.acquire(client_ip(request))

    job_id = uuid.uuid4().hex
    job = {
        "id": job_id,
        "status": "queued",
        "source": source,
        "created": datetime.now().isoformat(timespec="seconds"),
        "steps": [],
        "current": None,
        "live": {"findings": 0, "total_score": 0},
        "seconds": None,
        "result": None,
        "error": None,
    }

    with _lock:
        _jobs[job_id] = job
        # Keep memory bounded; reports stay on disk.
        for old_id in list(_jobs)[:-MAX_JOBS_KEPT]:
            del _jobs[old_id]

    try:
        _executor.submit(_run_job, job_id, terraform_code)
    except Exception:
        limiter.release()
        raise
    return {"id": job_id, "status": "queued"}


def _read_sample(sample_id: str) -> str:
    sample = SAMPLES.get(sample_id)
    if not sample:
        raise HTTPException(status_code=404, detail="Unknown sample")
    return (SAMPLES_DIR / sample["file"]).read_text(encoding="utf-8")


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return slug[:40] or "terraform"


@router.get("/meta")
def meta():
    return {
        "pipeline": PIPELINE,
        "risk_threshold": RISK_THRESHOLD,
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "limits": limiter.describe(),
        "api_docs": API_DOCS_ENABLED,
        "samples": [
            {
                "id": sample_id,
                "label": sample["label"],
                "description": sample["description"],
                "file": sample["file"],
                "content": _read_sample(sample_id),
            }
            for sample_id, sample in SAMPLES.items()
        ],
    }


@router.post("/jobs", status_code=202)
async def create_job(
    request: Request,
    terraform_file: Optional[UploadFile] = File(None),
    sample: Optional[str] = Form(None),
):
    if terraform_file is not None and terraform_file.filename:
        name = Path(terraform_file.filename).name
        if not name.lower().endswith(".tf"):
            raise HTTPException(
                status_code=400, detail="Please upload a Terraform (.tf) file."
            )

        raw = await terraform_file.read(MAX_UPLOAD_BYTES + 1)
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File is larger than {MAX_UPLOAD_BYTES // 1024} KB.",
            )

        try:
            code = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400, detail="The file is not UTF-8 text."
            )

        if not code.strip():
            raise HTTPException(status_code=400, detail="The file is empty.")

        return _start_job(request, code, {"type": "upload", "name": name})

    if sample:
        code = _read_sample(sample)
        return _start_job(
            request,
            code,
            {
                "type": "sample",
                "name": SAMPLES[sample]["file"],
                "label": SAMPLES[sample]["label"],
            },
        )

    raise HTTPException(
        status_code=400, detail="Upload a .tf file or choose a sample."
    )


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return {**job, "steps": list(job["steps"])}


def _report_html(job_id: str) -> str:
    with _lock:
        latest_id, html = _latest_report["job_id"], _latest_report["html"]

    if job_id == latest_id and html is not None:
        return html

    with _lock:
        known = job_id in _jobs
    if known:
        raise HTTPException(
            status_code=410,
            detail="This report was replaced by a newer review. Run the review again to see it.",
        )
    raise HTTPException(status_code=404, detail="Report not found")


# The report embeds LLM output without escaping, so it is served with a
# policy that allows its inline styles but no scripts or external loads.
_REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"


@router.get("/reports/{job_id}", response_class=HTMLResponse)
def view_report(job_id: str):
    html = _report_html(job_id)
    return HTMLResponse(html, headers={"Content-Security-Policy": _REPORT_CSP})


@router.get("/reports/{job_id}/download")
def download_report(job_id: str):
    html = _report_html(job_id)

    with _lock:
        job = _jobs.get(job_id)
    source = job["source"]["name"] if job else job_id[:8]
    stamp = (job["created"] if job else "").replace(":", "").replace("-", "")
    filename = f"terraform-advisor-report-{_slug(Path(source).stem)}"
    filename += f"-{stamp}.html" if stamp else ".html"

    return HTMLResponse(
        html,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Security-Policy": _REPORT_CSP,
        },
    )
