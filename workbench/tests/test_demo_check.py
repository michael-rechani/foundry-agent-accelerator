"""Offline regression tests for the read-only pre-demo helper (`workbench/scripts/demo-check.ps1`).

Exercises `demo-check.ps1` end-to-end against a local loopback HTTP server with real
`curl` / `curl.exe` HTTP framing, verifying that the default preflight never makes
POST/model calls, stays within 4 requests, sends `X-Workbench-Request: 1`, and fails
on degraded dependencies, empty library, bad configuration, or unreachable healthz.
"""

from __future__ import annotations

from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

WORKBENCH_DIR = Path(__file__).resolve().parents[1]
DEMO_CHECK_SCRIPT = WORKBENCH_DIR / "scripts" / "demo-check.ps1"

PROXY_ENV_KEYS = frozenset(
    {
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
    }
)


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    path: str
    workbench_header: str | None


class _DemoCheckServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.requests: list[RecordedRequest] = []
        self._lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), _DemoCheckHandler)

    def record(self, method: str, path: str, workbench_header: str | None) -> None:
        with self._lock:
            self.requests.append(RecordedRequest(method=method, path=path, workbench_header=workbench_header))


class _DemoCheckHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _DemoCheckServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_json(self, status: int, body: object) -> None:
        payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        self.server.record("GET", self.path, self.headers.get("X-Workbench-Request"))
        scenario = self.server.scenario

        if self.path == "/healthz":
            if scenario == "unreachable-health":
                self._send_json(503, {"status": "unavailable"})
                return
            self._send_json(200, {"status": "ready"})
            return

        if self.path == "/api/config":
            if scenario == "bad-config":
                self._send_json(503, None)
                return
            self._send_json(
                200,
                {
                    "agents": [{"id": "sample"}],
                    "default_agent": "sample",
                    "library_preview": {"enabled": True},
                    "agent_creation": {"enabled": False},
                },
            )
            return

        if self.path == "/api/agent-templates":
            if scenario == "empty-library":
                self._send_json(200, {})
                return
            self._send_json(200, {"templates": [{"id": "sample"}]})
            return

        if self.path == "/api/health/dependencies":
            if scenario == "degraded":
                self._send_json(200, {"status": "degraded"})
                return
            self._send_json(200, {"status": "ready"})
            return

        self._send_json(404, {"error": f"unexpected path {self.path}"})

    def do_POST(self) -> None:
        self.server.record("POST", self.path, self.headers.get("X-Workbench-Request"))
        self._send_json(405, {"error": "The read-only preflight attempted a model call."})


def _powershell_bin() -> str:
    binary = shutil.which("pwsh") or shutil.which("powershell")
    if binary is None:
        raise AssertionError("PowerShell (pwsh or powershell) is required to run demo-check.ps1 tests.")
    return binary


def _build_env(shim_dir: Path | None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in PROXY_ENV_KEYS}
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"
    if shim_dir is not None:
        existing_path = env.get("PATH", "")
        env["PATH"] = f"{shim_dir}{os.pathsep}{existing_path}" if existing_path else str(shim_dir)
    return env


def _run_demo_check(scenario: str) -> tuple[subprocess.CompletedProcess[str], list[RecordedRequest]]:
    server = _DemoCheckServer(scenario)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        with tempfile.TemporaryDirectory(prefix="demo-check-bin-", ignore_cleanup_errors=True) as temp_dir:
            shim_dir: Path | None = None
            if shutil.which("curl.exe") is None:
                curl_bin = shutil.which("curl")
                if curl_bin is None:
                    raise AssertionError("curl is required to run demo-check.ps1 tests.")
                shim_dir = Path(temp_dir)
                os.symlink(curl_bin, shim_dir / "curl.exe")

            result = subprocess.run(
                [_powershell_bin(), "-NoProfile", "-File", str(DEMO_CHECK_SCRIPT), "-BaseUrl", base_url],
                env=_build_env(shim_dir),
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            return result, list(server.requests)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class DemoCheckTests(unittest.TestCase):
    def test_read_only_preflight_scenarios(self) -> None:
        cases = (
            ("ready", True, 4, "Ready to present."),
            ("empty-library", False, 4, "1 check(s) failed."),
            ("degraded", False, 4, "1 check(s) failed."),
            ("bad-config", False, 2, "The Lab configuration could not be read (HTTP 503)."),
            ("unreachable-health", False, 1, "The Lab is not reachable"),
        )
        for scenario, should_pass, expected_request_count, expected_output in cases:
            with self.subTest(scenario=scenario):
                result, requests = _run_demo_check(scenario)
                combined = f"{result.stdout}\n{result.stderr}"
                if should_pass:
                    self.assertEqual(
                        result.returncode,
                        0,
                        f"Expected scenario {scenario!r} to pass:\n{combined}",
                    )
                else:
                    self.assertNotEqual(
                        result.returncode,
                        0,
                        f"Expected scenario {scenario!r} to fail:\n{combined}",
                    )

                self.assertIn(expected_output, combined)
                self.assertLessEqual(
                    len(requests),
                    4,
                    f"The read-only preflight made extra requests for {scenario!r}: {requests}",
                )
                self.assertEqual(len(requests), expected_request_count)
                self.assertEqual(
                    [req for req in requests if req.method == "POST"],
                    [],
                    f"The read-only preflight attempted a POST/model call in {scenario!r}.",
                )
                for req in requests:
                    self.assertEqual(req.method, "GET")
                    self.assertEqual(req.workbench_header, "1")


if __name__ == "__main__":
    unittest.main()
