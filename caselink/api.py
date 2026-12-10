"""Local review API. Run a separate process and database per collection."""

from __future__ import annotations

from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .brief import render
from .evidence import render as render_evidence
from .service import Conflict, Missing, Queue, Ticket, Unavailable
from .telemetry import Readiness, Telemetry

Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Item(Input):
    key: Key
    title: Title


class Batch(Input):
    batch: Key
    capacity: int = Field(ge=0, le=128)
    tickets: list[Item] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def validate_items(self):
        if self.capacity > len(self.tickets) or len(
            set(t.key for t in self.tickets)
        ) != len(self.tickets):
            raise ValueError("Duplicate ticket IDs or capacity larger than the batch")
        return self


class Feedback(Input):
    ticket: Key
    source: Key
    outcome: Literal["accept", "reject"]


class Removal(Input):
    source: Key


def app_for(queue: Queue, sample: list[str] | None = None) -> FastAPI:
    app = FastAPI(title="Case Link", version="1.0", docs_url=None, redoc_url=None)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        start = perf_counter()
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            response = JSONResponse({"detail": "Local requests only"}, status_code=403)
        else:
            try:
                response = await call_next(request)
            except Exception:
                # Avoid reflecting unexpected storage, inference or template details.
                response = JSONResponse(
                    {"detail": "Internal server error"}, status_code=500
                )
        telemetry.observe(
            request.method,
            getattr(request.scope.get("route"), "path", None),
            response.status_code,
            perf_counter() - start,
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = uuid4().hex
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # Validation errors can carry raw input. Only expose the schema location.
        return JSONResponse(
            {"detail": "Invalid batch, ticket or review. See /openapi.json."},
            status_code=422,
        )

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(
            {"detail": "The batch key or review no longer matches. Reload the queue."},
            status_code=409,
        )

    @app.exception_handler(Missing)
    async def missing(request, exc):
        return JSONResponse(
            {"detail": "Unknown batch, ticket or source"}, status_code=404
        )

    @app.exception_handler(Unavailable)
    async def unavailable(request, exc):
        return JSONResponse(
            {"detail": "Review unavailable. Retry the same request."},
            status_code=503,
            headers={"Retry-After": "2"},
        )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def board():
        return Path(__file__).with_name("review.html").read_text(encoding="utf-8")

    @app.get("/study", response_class=HTMLResponse, include_in_schema=False)
    def study():
        return render()

    @app.get("/evidence", response_class=HTMLResponse, include_in_schema=False)
    def evidence():
        return render_evidence()

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz", responses={503: {"description": "Queue unavailable"}})
    def ready():
        if not probe.ready():
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    @app.get("/metrics", response_class=PlainTextResponse)
    def scrape():
        return PlainTextResponse(
            telemetry.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
        )

    @app.get("/v1/sample")
    def examples():
        return {"titles": sample or []}

    @app.get("/v1/metrics")
    def metrics():
        return queue.metrics()

    @app.post("/v1/batches")
    def submit(batch: Batch):
        return queue.submit(
            batch.batch, [Ticket(t.key, t.title) for t in batch.tickets], batch.capacity
        )

    @app.get("/v1/batches/{batch}")
    def view(batch: Key):
        return queue.get(batch)

    @app.post("/v1/batches/{batch}/feedback")
    def review(batch: Key, vote: Feedback):
        return queue.vote(batch, vote.ticket, vote.source, vote.outcome)

    @app.post("/v1/retire")
    def retire(item: Removal):
        return queue.retire(item.source)

    probe = Readiness(queue)
    telemetry = Telemetry({route.path for route in app.routes})
    return app
