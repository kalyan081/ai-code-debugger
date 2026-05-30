"""
main.py — FastAPI Backend for the AI Code Debugging Assistant

Endpoints
---------
POST /review   Accepts Python code, runs AST analysis + Ollama (local LLM) review,
               returns structured findings. Requires JWT Bearer token.
GET  /health   Liveness / readiness probe.

Security & Middleware
---------------------
• JWT authentication via python-jose (HS256)
• Rate limiting via slowapi (10 req/min per IP)
• CORS open for local development (tighten in production)
• Pydantic v2 models for request / response validation
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from jose import JWTError, jwt
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from ast_analyzer import analyse_code
from llm_reviewer import review_code

# ── configuration ────────────────────────────────────────────────────

load_dotenv()

# FIX 7: JWT_SECRET must not have an insecure default
JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    raise RuntimeError(
        "JWT_SECRET is not set. Add it to your .env file."
    )

JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "codellama")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)

# ── rate limiter ─────────────────────────────────────────────────────

limiter = Limiter(key_func=get_remote_address, default_limits=["10/minute"])

# ── FastAPI app ──────────────────────────────────────────────────────

app = FastAPI(
    title="AI Code Debugging Assistant",
    description="Submit Python code for AST analysis and Ollama (local LLM) review.",
    version="1.0.0",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── security ─────────────────────────────────────────────────────────

bearer_scheme = HTTPBearer()


def _verify_token(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict[str, Any]:
    """Validate the JWT Bearer token and return its claims."""
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except JWTError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid token: {exc}") from exc


# ── Pydantic models ─────────────────────────────────────────────────

class ReviewRequest(BaseModel):
    """Payload for POST /review."""
    code: str = Field(..., min_length=1, description="Python source code to review.")
    filename: str = Field(
        default="untitled.py",
        description="Original filename (used in response metadata).",
    )


class ReviewComment(BaseModel):
    """A single review finding."""
    line_number: int | None = None
    severity: str = "Info"
    issue: str = ""
    explanation: str = ""
    fix_suggestion: str = ""


class SeverityBreakdown(BaseModel):
    """Breakdown of findings by severity level."""
    critical: int = 0
    warning: int = 0
    info: int = 0


class ReviewResponse(BaseModel):
    """Structured response for POST /review."""
    filename: str
    total_issues: int
    severity_breakdown: SeverityBreakdown
    comments: list[ReviewComment]


class HealthResponse(BaseModel):
    """Response model for the health check endpoint."""
    status: str = "ok"
    model: str = OLLAMA_MODEL
    timestamp: str = ""


class TokenRequest(BaseModel):
    """Payload for POST /token (convenience endpoint)."""
    sub: str = Field(default="developer", description="Subject / username claim.")


class TokenResponse(BaseModel):
    """Response model for the token endpoint."""
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int = JWT_EXPIRE_MINUTES


# ── endpoints ────────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse, tags=["ops"])
async def health_check() -> HealthResponse:
    """Liveness / readiness probe."""
    return HealthResponse(
        status="ok",
        model=OLLAMA_MODEL,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


# ⚠️  DEV ONLY — remove or protect this endpoint before production deployment
@app.post("/token", response_model=TokenResponse, tags=["auth"])
async def create_token(body: TokenRequest) -> TokenResponse:
    """
    Convenience endpoint to generate a short-lived JWT for testing.
    In production, replace with a proper identity provider.
    """
    expire = datetime.now(timezone.utc) + timedelta(minutes=JWT_EXPIRE_MINUTES)
    payload = {"sub": body.sub, "exp": expire}
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return TokenResponse(access_token=token)


@app.post(
    "/review",
    response_model=ReviewResponse,
    tags=["review"],
    dependencies=[Depends(_verify_token)],
)
async def review_endpoint(
    request: Request,
    body: ReviewRequest,
) -> ReviewResponse:
    """
    Analyse submitted Python code via AST + Ollama (local LLM) and return findings.
    Requires a valid JWT Bearer token.
    """
    logger.info("Review requested for '%s' (%d chars).", body.filename, len(body.code))

    # ── AST analysis ────────────────────────────────────────────────
    try:
        ast_findings = analyse_code(body.code)
    except Exception as exc:
        logger.exception("AST analysis failed.")
        raise HTTPException(
            status_code=400,
            detail=f"AST analysis failed: {exc}",
        ) from exc

    # ── LLM review ──────────────────────────────────────────────────
    try:
        comments_raw = review_code(body.code, ast_findings)
    except EnvironmentError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("LLM review failed.")
        raise HTTPException(
            status_code=500,
            detail=f"LLM review failed: {exc}",
        ) from exc

    # ── build response ──────────────────────────────────────────────
    comments = [ReviewComment(**c) for c in comments_raw]
    breakdown = SeverityBreakdown(
        critical=sum(1 for c in comments if c.severity == "Critical"),
        warning=sum(1 for c in comments if c.severity == "Warning"),
        info=sum(1 for c in comments if c.severity == "Info"),
    )

    return ReviewResponse(
        filename=body.filename,
        total_issues=len(comments),
        severity_breakdown=breakdown,
        comments=comments,
    )


# ── global error handler ────────────────────────────────────────────

@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all error handler for unhandled exceptions."""
    logger.exception("Unhandled exception.")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please try again later."},
    )


# ── entrypoint ───────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("API_PORT", "8000")),
        reload=True,
    )
