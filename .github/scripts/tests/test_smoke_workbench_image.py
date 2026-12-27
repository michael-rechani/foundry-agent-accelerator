"""Offline checks for the image serve smoke. They use a local stand-in server, so they need no Docker."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import smoke_workbench_image as smoke

GOOD_ROUTES = {
    "/healthz": (200, "application/json", {"status": "ready", "mode": "preview"}),
    "/api/config": (200, "application/json", {"agents": [{"id": "support"}, {"id": "intake"}], "default_agent": "support"}),
    "/": (200, "text/html; charset=utf-8", b'<!doctype html><div id="root"></div>'),
}


class StandInServer:
    """Serves fixed routes on a free local port for the length of a test."""

    def __init__(self, routes):
        self.routes = routes

    def __enter__(self):
        routes = self.routes

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, content_type, body = routes.get(self.path, (404, "text/plain", b"missing"))
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


class CheckServiceTests(unittest.TestCase):
    def test_a_healthy_preview_server_passes_and_reports_its_agents(self):
        with StandInServer(GOOD_ROUTES) as url:
            self.assertEqual(smoke.check_service(url), 2)

    def test_each_problem_is_named(self):
        cases = {
            "/healthz returns 503": ({"/healthz": (503, "application/json", {})}, "returned 503"),
            "health is not ready": ({"/healthz": (200, "application/json", {"status": "starting"})}, "expected 'ready'"),
            "mode is not preview": ({"/healthz": (200, "application/json", {"status": "ready", "mode": "private"})}, "expected 'preview'"),
            "no agents": ({"/api/config": (200, "application/json", {"agents": [], "default_agent": "x"})}, "lists no agents"),
            "default agent not listed": (
                {"/api/config": (200, "application/json", {"agents": [{"id": "a"}], "default_agent": "b"})},
                "not one of the listed agents",
            ),
            "config is not JSON": ({"/api/config": (200, "application/json", b"<html>")}, "did not return JSON"),
            "page is missing": ({"/": (404, "text/plain", b"missing")}, "did not return the built page"),
            "page is not the app": ({"/": (200, "text/html", b"<h1>hello</h1>")}, "did not return the built page"),
        }
        for name, (changes, message) in cases.items():
            with self.subTest(name), StandInServer({**GOOD_ROUTES, **changes}) as url:
                with self.assertRaisesRegex(smoke.SmokeError, message):
                    smoke.check_service(url)


class WaitUntilReadyTests(unittest.TestCase):
    def test_it_retries_until_the_health_route_answers(self):
        answers = iter([ConnectionRefusedError(), (503, "", b""), (200, "", b"")])

        def fake_fetch(url, timeout=5):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(smoke, "fetch", fake_fetch):
            smoke.wait_until_ready("http://x", timeout=30, sleep=lambda seconds: None)

    def test_it_gives_up_with_the_last_result(self):
        ticks = iter(range(100))
        with patch.object(smoke, "fetch", side_effect=ConnectionRefusedError()):
            with self.assertRaisesRegex(smoke.SmokeError, r"not ready after 3s .*ConnectionRefusedError"):
                smoke.wait_until_ready("http://x", timeout=3, sleep=lambda seconds: None, clock=lambda: next(ticks))


class ContainerTests(unittest.TestCase):
    def test_the_container_listens_on_loopback_only_and_gets_no_azure_settings(self):
        command = " ".join(smoke.start_command("image:tag", 12345))
        self.assertIn("--publish 127.0.0.1:12345:8080", command)
        self.assertIn("--cap-drop ALL", command)
        self.assertIn("--security-opt no-new-privileges", command)
        self.assertNotIn("--privileged", command)
        self.assertNotIn("FOUNDRY", command)
        self.assertNotIn("AZURE", command)

    def test_the_container_is_removed_and_its_logs_are_printed_when_the_check_fails(self):
        calls = []

        def fake_docker(*args, check=True):
            calls.append(args)
            return type("Result", (), {"stdout": "abc123\n" if args[0] == "run" else "app log line", "stderr": ""})()

        with patch.object(smoke, "docker", fake_docker), \
                patch.object(smoke, "wait_until_ready", side_effect=smoke.SmokeError("not ready")), \
                patch("sys.stderr"):
            with self.assertRaises(smoke.SmokeError):
                smoke.main(["--image", "image:tag"])
        self.assertEqual([call[0] for call in calls], ["run", "logs", "rm"])
        self.assertEqual(calls[-1], ("rm", "--force", "abc123"))


if __name__ == "__main__":
    unittest.main()
