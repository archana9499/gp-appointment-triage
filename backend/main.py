import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .slots import SLOTS
from .store import DecisionError, Store
from .triage import assess, openai_extract

ROOT = Path(__file__).resolve().parents[1]


class Intake(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=4000)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["confirm", "reject"]


def create_app(db_path=None, extract=openai_extract):
    @asynccontextmanager
    async def lifespan(app):
        load_dotenv(ROOT / ".env")
        path = db_path or os.getenv("TRIAGE_DB_PATH") or ROOT / "data" / "triage.sqlite3"
        app.state.store = Store(path, SLOTS)
        configured_date = os.getenv("TRIAGE_REFERENCE_DATE")
        app.state.reference_date = date.fromisoformat(configured_date) if configured_date else None
        yield

    app = FastAPI(title="GP appointment triage", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def disable_api_caching(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        return JSONResponse(status_code=422, content={"detail": "Enter a valid request or decision."})

    @app.get("/api/requests")
    def get_requests():
        return app.state.store.list_requests()

    @app.post("/api/requests", status_code=201)
    def submit_request(body: Intake):
        store = app.state.store
        reference_date = app.state.reference_date or date.today()
        return store.record(body.message, *assess(store, body.message, extract, reference_date))

    @app.post("/api/requests/{request_id}/retry")
    def retry_request(request_id: int):
        store = app.state.store

        def reassess(item):
            saved_date = item["details"].get("reference_date")
            reference_date = date.fromisoformat(saved_date) if saved_date else app.state.reference_date or date.today()
            return assess(store, item["message"], extract, reference_date)

        try:
            return store.retry(request_id, reassess)
        except KeyError:
            raise HTTPException(status_code=404, detail="Request not found.") from None
        except DecisionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @app.post("/api/requests/{request_id}/decision")
    def decide(request_id: int, body: Decision):
        try:
            return app.state.store.decide(request_id, body.decision)
        except KeyError:
            raise HTTPException(status_code=404, detail="Request not found.") from None
        except DecisionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    if (ROOT / "dist" / "index.html").is_file():
        app.mount("/", StaticFiles(directory=ROOT / "dist", html=True))
    return app


app = create_app()

