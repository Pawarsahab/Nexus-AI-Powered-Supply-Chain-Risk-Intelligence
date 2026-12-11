"""One error shape for every response (NFR-REL-1):

    {"error": {"code": "forbidden", "message": "...", "details": [...]}, "request_id": "..."}

Stack traces are logged on the server with the request ID and never sent to the client.
Domain modules raise their own PermissionError / ValueError subclasses; `classify` maps them to
HTTP statuses by what they mean (missing, not allowed, wrong state).
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("nexus.api")

_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
          409: "conflict", 411: "length_required", 413: "too_large", 422: "validation_error", 429: "rate_limited", 500: "internal_error",
          503: "unavailable", 504: "timeout"}


class ApiError(HTTPException):
    def __init__(self, status: int, message: str, code: str | None = None, details: list | None = None,
                 headers: dict | None = None):
        super().__init__(status_code=status, detail=message, headers=headers)
        self.code = code or _CODES.get(status, "error")
        self.details = details or []


def not_found(what: str) -> ApiError:
    return ApiError(404, f"{what} not found")


def forbidden(msg: str = "your role is not allowed to do this") -> ApiError:
    return ApiError(403, msg)


def classify(e: Exception) -> ApiError:
    """Map a domain error (AlertError, ApprovalError, ScenarioError, ...) to an HTTP error."""
    msg = str(e)
    m = msg.lower()
    if any(k in m for k in ("does not exist", "do not exist", "not found", "unknown threshold")):
        return ApiError(404, msg)
    if isinstance(e, PermissionError) and any(k in m for k in ("may not", "cannot be decided by", "only the requester",
                                                               "not allowed", "inactive")):
        return ApiError(403, msg)
    if isinstance(e, PermissionError):
        return ApiError(409, msg)
    return ApiError(422, msg)


def _body(request: Request, status: int, code: str, message: str, details: list | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or []},
            "request_id": getattr(request.state, "request_id", None)}


def response(request: Request, status: int, message: str, headers: dict | None = None) -> JSONResponse:
    """An error in the standard shape, for code that runs outside a route."""
    return JSONResponse(_body(request, status, _CODES.get(status, "error"), message), status, headers=headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(request: Request, e: ApiError):
        return JSONResponse(_body(request, e.status_code, e.code, e.detail, e.details), e.status_code, headers=e.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, e: StarletteHTTPException):
        msg = e.detail if isinstance(e.detail, str) else _CODES.get(e.status_code, "error")
        return JSONResponse(_body(request, e.status_code, _CODES.get(e.status_code, "error"), msg), e.status_code,
                            headers=getattr(e, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, e: RequestValidationError):
        details = [{"field": ".".join(str(x) for x in err.get("loc", ()) if x != "body"), "message": err.get("msg"),
                    "type": err.get("type")} for err in e.errors()]
        return JSONResponse(_body(request, 422, "validation_error", "the request is not valid", details), 422)

    @app.exception_handler(DataError)
    async def _data(request: Request, e: DataError):
        # a number beyond the column's range or a zero byte in a text: the caller's value, not our failure
        return JSONResponse(_body(request, 422, "validation_error", "a value is out of range or not valid"), 422)

    @app.exception_handler(OperationalError)
    async def _db(request: Request, e: OperationalError):
        timeout = "statement timeout" in str(e).lower() or "canceling statement" in str(e).lower()
        log.error("database error", extra={"request_id": getattr(request.state, "request_id", None),
                                           "error": type(e).__name__}, exc_info=not timeout)
        if timeout:
            return JSONResponse(_body(request, 504, "timeout", "the query took too long; narrow the filters"), 504)
        return JSONResponse(_body(request, 503, "unavailable", "the database is not available"), 503)

    @app.exception_handler(Exception)
    async def _any(request: Request, e: Exception):
        log.error("unhandled error", extra={"request_id": getattr(request.state, "request_id", None),
                                            "error": type(e).__name__}, exc_info=e)
        return JSONResponse(_body(request, 500, "internal_error", "something went wrong; quote the request_id"), 500)
