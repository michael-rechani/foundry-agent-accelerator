import asyncio
import time
from collections import deque

from fastapi.responses import JSONResponse


MAX_REQUEST_BYTES = 65536
MAX_CONVERSATION_BYTES = 524288
MAX_SETUP_BYTES = 32768
CONTENT_FILTER_CODES = frozenset({"content_filter", "responsibleaipolicyviolation"})


class BodyReadTimeout(TimeoutError):
    pass


class ContentFilterBlocked(Exception):
    """Raised when Foundry blocks a prompt or completion under its content safety policy."""


def is_content_filter_error(problem):
    """Return True when a Foundry or OpenAI SDK error represents an RAI content-filter block."""
    if isinstance(problem, ContentFilterBlocked):
        return True
    status = getattr(problem, "status_code", None)
    if status is not None and status != 400:
        return False
    code = getattr(problem, "code", None)
    if isinstance(code, str) and code.lower() in CONTENT_FILTER_CODES:
        return True
    body = getattr(problem, "body", None)
    if isinstance(body, dict):
        error = body.get("error") if isinstance(body.get("error"), dict) else body
        for container in (error, error.get("innererror")):
            if isinstance(container, dict):
                value = container.get("code")
                if isinstance(value, str) and value.lower() in CONTENT_FILTER_CODES:
                    return True
    return False


def response_content_filtered(response):
    """Return True when a Responses API payload ended because of Foundry content filtering."""
    status = getattr(response, "status", None)
    if status == "incomplete":
        details = getattr(response, "incomplete_details", None)
        reason = details.get("reason") if isinstance(details, dict) else getattr(details, "reason", None)
        if isinstance(reason, str) and reason.lower() in CONTENT_FILTER_CODES:
            return True
    if status == "failed":
        error = getattr(response, "error", None)
        code = error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
        if isinstance(code, str) and code.lower() in CONTENT_FILTER_CODES:
            return True
    return False


async def read_bounded_body(request, limit):
    """Bound uploads before parsing, including chunked bodies without Content-Length."""
    body = bytearray()
    try:
        async with asyncio.timeout(5):
            async for chunk in request.stream():
                if len(chunk) > limit - len(body):
                    raise OverflowError("Request too large")
                body.extend(chunk)
    except TimeoutError as problem:
        raise BodyReadTimeout("Upload timed out") from problem
    return body


def record_request_failure(request, problem, dependency):
    # Exception messages, URLs and tracebacks may contain submitted content or credentials.
    request.state.failure = {"error_type": type(problem).__name__, "dependency": dependency}


def request_allowed(request, origins):
    """Require the Lab header (which forces a CORS preflight this app never grants), no cross-site fetch, and an allowed origin."""
    return (
        request.headers.get("x-workbench-request") == "1"
        and request.headers.get("sec-fetch-site") != "cross-site"
        and request.headers.get("origin") in (None, *origins)
    )


def is_json(request):
    """True for an application/json body; media types are case-insensitive and may carry parameters."""
    return request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json"


def api_error(request, status, code, *, retry_after=None, **extra):
    """Build the API's error body and record its code for the request log. The correlation header comes from the app's middleware."""
    request.state.error_code = code
    return JSONResponse(
        {"error": code, "request_id": request.state.request_id, **extra}, status_code=status,
        headers=None if retry_after is None else {"Retry-After": str(retry_after)},
    )


def cosmos_failure(request, problem, *, missing, changed, unavailable, conflicts=(412,)):
    """Answer a Cosmos error: 404 is `missing`, a version conflict is `changed` (409), and anything else is logged and answered 503 `unavailable`."""
    status = getattr(problem, "status_code", None)
    if status == 404:
        return api_error(request, 404, missing)
    if status in conflicts:
        return api_error(request, 409, changed)
    record_request_failure(request, problem, "cosmos")
    return api_error(request, 503, unavailable)


class RateGate:
    """A request budget per window plus a cap on requests running at once; a full gate means a 429."""

    def __init__(self, per_minute, concurrent=4, window_seconds=60.0):
        self.per_minute, self.window_seconds = per_minute, window_seconds
        self.slots = asyncio.Semaphore(concurrent)
        self.recent = deque()

    def try_admit(self, now=None):
        """Count this request and return True, or return False (counting nothing) when the window or every slot is full."""
        now = time.monotonic() if now is None else now
        while self.recent and self.recent[0] <= now - self.window_seconds:
            self.recent.popleft()
        if len(self.recent) >= self.per_minute or self.slots.locked():
            return False
        self.recent.append(now)
        return True


class RequestRejected(Exception):
    """A request the router must answer with this status and error code."""

    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


async def read_json_body(request, limit, *, too_large="request_too_large", wrong_type=(415, "json_required")):
    """Return the bounded body of a JSON request, or raise RequestRejected for a wrong type (default 415), too much data (413) or a stalled upload (408)."""
    if not is_json(request):
        raise RequestRejected(*wrong_type)
    try:
        return await read_bounded_body(request, limit)
    except OverflowError as problem:
        raise RequestRejected(413, too_large) from problem
    except BodyReadTimeout as problem:
        raise RequestRejected(408, "request_timeout") from problem
