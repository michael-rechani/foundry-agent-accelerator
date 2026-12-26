"""One chat turn through the real app, with the built frontend, against a fake Foundry backend.

What is real: the FastAPI app and its middleware, the Foundry gateway and its stream handling, an HTTP server on a local
port, and the built frontend files served by the app. What is fake: the Foundry model call. Nothing here reaches Azure.

It checks three things the unit tests cannot see together: the page and the script it loads are served, the reply
reaches the client while the model is still answering (not buffered), and no prompt or reply text reaches the logs.

It needs the built frontend. Run `npm ci && npm run build` in workbench/frontend first. Without a build the test is
skipped; CI sets WORKBENCH_REQUIRE_BUILT_FRONTEND=1 so a missing build fails there instead.
"""

import asyncio
import json
import logging
import os
import re
import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import uvicorn

import app as lab
from app import FoundryGateway, Settings
from .availability_fixture import create_app_with_enabled_builtins as create_app
from log_capture import CapturedLabLogs

BUILT_PAGE = lab.ROOT / "static" / "index.html"
ORIGIN = "https://lab.example.test"
PROMPT_MARKER = "PROMPT-MARKER-4419"
REPLY_MARKER = "REPLY-MARKER-7731"
REPLY_PARTS = ["Escalate this ticket ", f"({REPLY_MARKER}) ", "to the regional duty manager."]
SECONDS = 10


class CapturedRecords(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


class GatewayWithoutAzureProbe(FoundryGateway):
    async def check(self, agents, timings=None):
        """The startup probe signs in to Azure. This test never does."""


class ScriptedModelStream:
    """The model's streamed reply. It holds back the last part until the test has seen the first one."""

    def __init__(self, release):
        self.release = release
        final = SimpleNamespace(
            status="completed", output_text="".join(REPLY_PARTS), model_dump=lambda: {"output": []}, model_extra={},
        )
        self.events = [SimpleNamespace(type="response.output_text.delta", delta=part) for part in REPLY_PARTS]
        self.events.append(SimpleNamespace(type="response.completed", response=final))
        self.sent = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.sent >= len(self.events):
            raise StopAsyncIteration
        if self.sent == 1:
            deadline = time.monotonic() + SECONDS
            while not self.release.is_set():
                if time.monotonic() > deadline:
                    raise TimeoutError("The client never received the first part of the reply")
                await asyncio.sleep(0.01)
        event = self.events[self.sent]
        self.sent += 1
        return event


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def read_events(response):
    """Yield (event, data) for each server-sent event as it arrives."""
    event, data = "message", []
    for line in response.iter_lines():
        if line == "":
            if data:
                yield event, json.loads("\n".join(data))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data.append(line.split(":", 1)[1].lstrip())


class EndToEndChatTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        if not BUILT_PAGE.exists():
            if os.getenv("WORKBENCH_REQUIRE_BUILT_FRONTEND") == "1":
                self.fail(f"The built frontend is missing ({BUILT_PAGE}). Run `npm run build` in workbench/frontend.")
            self.skipTest("Build the frontend first: `npm ci && npm run build` in workbench/frontend.")

        self.release = threading.Event()
        self.openai_client = MagicMock()
        self.openai_client.responses.create = AsyncMock(return_value=ScriptedModelStream(self.release))
        project = MagicMock()
        project.get_openai_client.return_value = self.openai_client

        port = free_port()
        self.base_url = f"http://127.0.0.1:{port}"
        # Private mode only accepts HTTPS origins. The request below sends this one, as a browser on the real host would.
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("127.0.0.1",), (ORIGIN,))
        gateway = GatewayWithoutAzureProbe(settings)
        backend = patch.object(gateway, "_review_project", return_value=project)
        backend.start()
        self.addCleanup(backend.stop)

        # No log config and no level, so the server leaves the process's logging alone, as the tests expect.
        self.server = uvicorn.Server(uvicorn.Config(
            create_app(settings, gateway), host="127.0.0.1", port=port, log_config=None, access_log=False,
            limit_concurrency=32, timeout_keep_alive=5,
        ))
        thread = threading.Thread(target=self.server.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, SECONDS)
        self.addCleanup(setattr, self.server, "should_exit", True)
        deadline = time.monotonic() + SECONDS
        while not self.server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                self.fail("The app did not start")
            time.sleep(0.02)

        self.records = CapturedRecords()
        root, lab_logger = logging.getLogger(), logging.getLogger(lab.LOGGER.name)
        root.addHandler(self.records)
        self.addCleanup(root.removeHandler, self.records)
        self.addCleanup(lab_logger.setLevel, lab_logger.level)
        lab_logger.setLevel(logging.INFO)

        self.client = httpx.Client(base_url=self.base_url, timeout=SECONDS)
        self.addCleanup(self.client.close)

    def test_the_built_page_loads_and_one_chat_turn_streams_without_logging_text(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers["content-type"])
        scripts = re.findall(r'<script[^>]+src="(/assets/[^"]+\.js)"', page.text)
        self.assertTrue(scripts, "The built page loads no script")
        script = self.client.get(scripts[0])
        self.assertEqual(script.status_code, 200)
        self.assertIn("javascript", script.headers["content-type"])
        # The turn below uses the route and header the built script itself uses.
        self.assertIn("/api/reviews", script.text)
        self.assertIn("X-Workbench-Request", script.text)

        config = self.client.get("/api/config").json()
        agent_id = config["default_agent"]
        agent = next(item for item in config["agents"] if item["id"] == agent_id)
        headers = {
            "Content-Type": "application/json", "X-Workbench-Request": "1", "Origin": ORIGIN,
            "Accept": "text/event-stream, application/json",
        }
        body = {"agent_id": agent_id, "input": f"Triage ticket SUP-DEMO-8841. {PROMPT_MARKER} asks for a refund."}
        events = []
        with self.client.stream("POST", "/api/reviews", json=body, headers=headers) as response:
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
            self.assertNotIn("content-encoding", response.headers)
            for name, data in read_events(response):
                events.append((name, data))
                if name == "delta" and not self.release.is_set():
                    # The model is still holding back the rest, so this part reached the client as it was written.
                    self.release.set()

        self.assertEqual([name for name, _ in events if name != "status"], ["start", "delta", "delta", "delta", "done"])
        self.assertEqual("".join(data["text"] for name, data in events if name == "delta"), "".join(REPLY_PARTS))
        done = events[-1][1]
        self.assertEqual((done["status"], done["agent"], done["text"]), ("completed", agent["agent"], "".join(REPLY_PARTS)))
        self.assertEqual(done["request_id"], events[0][1]["request_id"])

        call = self.openai_client.responses.create.await_args.kwargs
        self.assertIn(PROMPT_MARKER, json.dumps(call["input"]))
        self.assertIs(call["store"], False)
        self.assertIs(call["stream"], True)

        logged = "\n".join(self.records.lines)
        turn_logs = [line for line in self.records.lines if "workbench_request" in line and "/api/reviews" in line]
        self.assertTrue(turn_logs, "The turn left no request log, so the check below would prove nothing")
        self.assertNotIn(PROMPT_MARKER, logged)
        self.assertNotIn(REPLY_MARKER, logged)
        self.assertNotIn("SUP-DEMO-8841", logged)


if __name__ == "__main__":
    unittest.main()
