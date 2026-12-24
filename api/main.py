from dotenv import load_dotenv

# Load .env before the modules below read their settings (rate limits, API docs).
load_dotenv()

from fastapi import (
    FastAPI,
    Request,
    UploadFile,
    File
)
from fastapi.concurrency import run_in_threadpool

from api.schemas import (
    TerraformReviewRequest,
    TerraformReviewResponse
)

from models.analysis_state import AnalysisState
from graphs.review_graph import graph
from services.report_storage import (
    save_report
)
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from api.rate_limit import client_ip, limiter
from api.ui import API_DOCS_ENABLED, router as ui_router

# The interactive API docs are off unless ENABLE_API_DOCS=1 (see .env).
app = FastAPI(
    title="Terraform AI Infrastructure Advisor",
    version="0.3.0",
    docs_url="/docs" if API_DOCS_ENABLED else None,
    redoc_url="/redoc" if API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if API_DOCS_ENABLED else None
)


def run_review(http_request: Request, terraform_code: str):
    """Run the whole graph synchronously, within the same limits as the UI."""

    limiter.acquire(client_ip(http_request))

    try:
        return graph.invoke(
            AnalysisState(
                terraform_code=terraform_code
            )
        )
    finally:
        limiter.release()

# Showcase UI: page at /ui, its JSON endpoints under /api
app.include_router(ui_router)

app.mount(
    "/ui",
    StaticFiles(
        directory=Path(__file__).resolve().parent.parent / "ui",
        html=True
    ),
    name="ui"
)

@app.get("/")
def health():

    return {
        "status": "ok"
    }


@app.post(
    "/review",
    response_model=TerraformReviewResponse
)
def review(
    request: TerraformReviewRequest,
    http_request: Request
):

    result = run_review(
        http_request,
        request.terraform_code
    )

    findings = []

    for finding in result["findings"]:

        findings.append(
            {
                "title": finding.title,
                "category": finding.category,
                "severity": finding.severity,
                "score": finding.score
            }
        )

    return TerraformReviewResponse(
        total_score=result["total_score"],
        findings=findings,
        executive_summary=result.get(
            "executive_summary",
            ""
        ),
        remediation_plan=result.get(
            "remediation_plan",
            ""
        )
    )

@app.post("/review/file")
async def review_file(
    http_request: Request,
    terraform_file: UploadFile = File(...)
):

    terraform_code = (
        await terraform_file.read()
    ).decode("utf-8")

    result = await run_in_threadpool(
        run_review,
        http_request,
        terraform_code
    )

    findings = []

    for finding in result["findings"]:

        findings.append(
            {
                "title": finding.title,
                "category": finding.category,
                "severity": finding.severity,
                "score": finding.score
            }
        )

    return {
        "filename": terraform_file.filename,
        "total_score": result["total_score"],
        "findings": findings,
        "executive_summary": result.get(
            "executive_summary",
            ""
        ),
        "remediation_plan": result.get(
            "remediation_plan",
            ""
        )
    }

@app.post(
    "/review/file/report"
)
async def review_file_report(
    http_request: Request,
    terraform_file: UploadFile = File(...)
):

    terraform_code = (
        await terraform_file.read()
    ).decode("utf-8")

    result = await run_in_threadpool(
        run_review,
        http_request,
        terraform_code
    )

    report_path = save_report(
        result["report_html"]
    )

    return {
        "filename": terraform_file.filename,
        "total_score": result["total_score"],
        "report_file": report_path
    }

@app.get(
    "/report",
    response_class=HTMLResponse
)
def get_report():

    with open(
        "reports/report.html",
        "r",
        encoding="utf-8"
    ) as f:

        return f.read()