import os
import re
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .auth import SESSION_COOKIE, SESSION_SECONDS, StaffAuth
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


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class Clarification(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=160)
    date_of_birth: str | None = Field(default=None, min_length=1, max_length=10)
    phone: str | None = Field(default=None, min_length=1, max_length=32)
    reason: str | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("date_of_birth")
    @classmethod
    def valid_dob(cls, value):
        if value is not None:
            try:
                parsed = datetime.strptime(value, "%d/%m/%Y").date() if "/" in value else date.fromisoformat(value)
            except ValueError:
                raise ValueError("Enter a valid date of birth") from None
            if parsed > date.today():
                raise ValueError("Date of birth cannot be in the future")
        return value

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, value):
        if value is not None and (
            not re.fullmatch(r"\+?[0-9() .-]+", value)
            or not 7 <= sum(char.isdigit() for char in value) <= 15
        ):
            raise ValueError("Enter a valid phone number")
        return value


def create_app(db_path=None, extract=openai_extract):
    @asynccontextmanager
    async def lifespan(app):
        load_dotenv(ROOT / ".env")
        path = db_path or os.getenv("TRIAGE_DB_PATH") or ROOT / "data" / "triage.sqlite3"
        app.state.store = Store(path, SLOTS)
        app.state.auth = StaffAuth(
            app.state.store, os.getenv("STAFF_USERNAME", "").strip(), os.getenv("STAFF_PASSWORD", "")
        )
        app.state.secure_cookie = os.getenv("STAFF_SECURE_COOKIE", "false").lower() in {"1", "true"}
        configured_date = os.getenv("TRIAGE_REFERENCE_DATE")
        app.state.reference_date = date.fromisoformat(configured_date) if configured_date else None
        yield

    app = FastAPI(title="GP appointment triage", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def disable_api_caching(request, call_next):
        if request.url.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin is not None and origin != str(request.base_url).rstrip("/"):
                return JSONResponse(status_code=403, content={"detail": "Cross-origin requests are not allowed."},
                                    headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        return JSONResponse(status_code=422, content={"detail": "Check the submitted fields and try again."})

    def require_staff(request: Request):
        staff_id = app.state.auth.staff_id(request.cookies.get(SESSION_COOKIE))
        if staff_id is None:
            raise HTTPException(status_code=401, detail="Sign in as staff to continue.")
        return staff_id

    @app.post("/api/session")
    def login(body: Credentials, request: Request, response: Response):
        token = app.state.auth.login(body.username, body.password)
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid username or password.")
        old_token = request.cookies.get(SESSION_COOKIE)
        if old_token:
            app.state.auth.logout(old_token)
        response.set_cookie(
            SESSION_COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
            secure=app.state.secure_cookie, samesite="strict", path="/api",
        )
        return {"staff_id": body.username}

    @app.get("/api/session")
    def current_session(staff_id: str = Depends(require_staff)):
        return {"staff_id": staff_id}

    @app.delete("/api/session")
    def logout(request: Request, response: Response, staff_id: str = Depends(require_staff)):
        app.state.auth.logout(request.cookies[SESSION_COOKIE])
        response.delete_cookie(
            SESSION_COOKIE, path="/api", httponly=True,
            secure=app.state.secure_cookie, samesite="strict",
        )
        return {"signed_out": True}

    @app.get("/api/requests", dependencies=[Depends(require_staff)])
    def get_requests():
        return app.state.store.list_requests()

    @app.post("/api/requests", status_code=201, dependencies=[Depends(require_staff)])
    def submit_request(body: Intake):
        store = app.state.store
        reference_date = app.state.reference_date or date.today()
        return store.record(body.message, *assess(store, body.message, extract, reference_date))

    def update_triage(request_id, supplied=None):
        store = app.state.store

        def reassess(item):
            details = item["details"]
            if supplied is None:
                if not item["can_retry"]:
                    raise DecisionError("Only failed AI triage requests can be retried.")
            else:
                clarification = item["clarification"]
                allowed = {field["name"] for field in clarification["fields"]} if clarification else set()
                if not supplied.keys() <= allowed:
                    raise DecisionError("Supply only details that are missing from this pending request.")
            saved_date = details.get("reference_date")
            reference_date = date.fromisoformat(saved_date) if saved_date else app.state.reference_date or date.today()
            return assess(store, item["message"], extract, reference_date, previous=details, supplied=supplied)

        try:
            return store.update_triage(request_id, reassess)
        except KeyError:
            raise HTTPException(status_code=404, detail="Request not found.") from None
        except DecisionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @app.post("/api/requests/{request_id}/retry", dependencies=[Depends(require_staff)])
    def retry_request(request_id: int):
        return update_triage(request_id)

    @app.post("/api/requests/{request_id}/clarification", dependencies=[Depends(require_staff)])
    def clarify_request(request_id: int, body: Clarification):
        supplied = body.model_dump(exclude_none=True)
        if not supplied:
            raise HTTPException(status_code=422, detail="Enter at least one missing detail.")
        return update_triage(request_id, supplied)

    @app.post("/api/requests/{request_id}/decision")
    def decide(request_id: int, body: Decision, staff_id: str = Depends(require_staff)):
        try:
            return app.state.store.decide(request_id, body.decision, staff_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Request not found.") from None
        except DecisionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    if (ROOT / "dist" / "index.html").is_file():
        app.mount("/", StaticFiles(directory=ROOT / "dist", html=True))
    return app


app = create_app()

