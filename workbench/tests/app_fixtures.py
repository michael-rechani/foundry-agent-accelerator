import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import azure.ai.projects.models  # noqa: F401  Loaded before tests replace `openai` in sys.modules.
from app import Settings
from fastapi.testclient import TestClient

from .availability_fixture import create_app_with_enabled_builtins as create_app


class ContentFilterError(Exception):
    """Stands in for a Foundry HTTP 400 content_filter rejection."""

    status_code = 400
    code = "content_filter"

    def __init__(self, detail="prompt blocked by ResponsibleAIPolicyViolation"):
        super().__init__(detail)
        self.body = {"code": "content_filter", "innererror": {"code": "ResponsibleAIPolicyViolation"}}


class RateLimitError(Exception):
    """Stands in for the model client's rate-limit error, which carries the HTTP status and response headers."""

    status_code = 429

    def __init__(self, headers=None):
        super().__init__("rate limited")
        self.response = SimpleNamespace(headers=headers if headers is not None else {})


class ReviewFixture:
    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Finding APP-1", [])
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                 ("testserver",), ("https://testserver",))
        self.client = TestClient(create_app(self.settings, self.gateway))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
        self.body = {"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841"}


def parse_sse(text):
    """Parse an SSE body into a list of (event_name, parsed_data) tuples and comment lines."""
    events, comments = [], []
    event_name, data_lines = None, []
    for line in text.splitlines():
        if not line:
            if event_name is not None or data_lines:
                events.append((event_name or "message", json.loads("\n".join(data_lines))))
                event_name, data_lines = None, []
            continue
        if line.startswith(":"):
            comments.append(line[1:].strip())
        elif line.startswith("event:"):
            event_name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].lstrip())
    if event_name is not None or data_lines:
        events.append((event_name or "message", json.loads("\n".join(data_lines))))
    return events, comments


def parse_sse_events(body):
    events = []
    for block in body.strip().split("\n\n"):
        event_name, data_lines = None, []
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: "):]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: "):])
        if event_name is not None:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events
