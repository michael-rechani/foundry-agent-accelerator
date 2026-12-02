"""Pure-stdlib classification helpers for Foundry RAI content-filter blocks.

Kept separate from FastAPI request guards so isolated evaluation runners that
import `library_preview` do not require web-server dependencies.
"""

CONTENT_FILTER_CODES = frozenset({"content_filter", "responsibleaipolicyviolation"})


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
