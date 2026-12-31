import asyncio
import gzip
import json
import ssl
import tempfile
import unittest
import zlib
from types import SimpleNamespace

import httpcore
import httpx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import customer_endpoints as ce
import lab_evaluations as lab
from app import Settings
from log_capture import CapturedLabLogs
from model_budget import ModelBudgetWait
from safety_errors import ContentFilterBlocked
from usage_limits import UsageLimits

HOST = "agent.contoso.internal"
URL = f"https://{HOST}/v1/responses?api-version=2025-04-01"
SCOPE = "api://contoso-agent-api/.default"
SECRET_URI = "https://contoso-kv.vault.azure.net/secrets/agent-api-key"
SECRET = "SECRET-VALUE-THAT-MUST-NOT-LEAK"
TOKEN = "TOKEN-VALUE-THAT-MUST-NOT-LEAK"
QUESTION = "A question the person typed that must not be saved"
MARKER = "REPLY-TEXT-THAT-MUST-NOT-BE-SAVED"
HEADERS = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
FOUNDRY_SCOPES = ("https://ai.azure.com/.default", "https://cognitiveservices.azure.com/.default")


def config(**changes):
    item = {"id": "contoso", "label": "Contoso support API", "url": URL, "protocol": "responses",
            "auth": {"type": "managed-identity", "scope": SCOPE}, "price_model": "gpt-4.1-mini", "timeout_seconds": 5}
    item.update(changes)
    return item


def parse(*items, hosts=HOST):
    return ce.parse_endpoints(json.dumps(list(items)), hosts)


def settings(mode="private"):
    return Settings(mode, "https://example.services.ai.azure.com/api/projects/test", ("testserver",),
                    ("https://testserver",), lab_evaluations_enabled=True, lab_evaluation_cap_usd=1.0)


def responses_body(text=MARKER, usage=True, **extra):
    body = {"status": "completed", "output": [
        {"type": "message", "content": [{"type": "output_text", "text": text}]}]}
    if usage:
        body["usage"] = {"input_tokens": 900, "output_tokens": 120, "input_tokens_details": {"cached_tokens": 100}}
    body.update(extra)
    return body


class FakeCredential:
    def __init__(self):
        self.scopes = []

    async def get_token(self, scope):
        self.scopes.append(scope)
        return SimpleNamespace(token=TOKEN)


class RecordingStream(httpcore.AsyncMockStream):
    def __init__(self, record, buffer):
        super().__init__(buffer)
        self.record = record

    async def write(self, buffer, timeout=None):  # noqa: ASYNC109
        self.record["sent"] += buffer

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):  # noqa: ASYNC109
        self.record["tls"] = (server_hostname, ssl_context.check_hostname, ssl_context.verify_mode)
        return self


class RecordingBackend(httpcore.AsyncNetworkBackend):
    """A fake socket layer: records where the call dials and what TLS name it uses, then plays back a reply."""

    def __init__(self, reply):
        self.reply, self.record = reply, {"connects": [], "sent": b"", "tls": None}

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):  # noqa: ASYNC109
        self.record["connects"].append((host, port))
        return RecordingStream(self.record, [self.reply])

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


class Chunks(httpx.AsyncByteStream):
    """A reply body that arrives over the wire in pieces, as a real response does."""

    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        for start in range(0, len(self.data), 65536):
            yield self.data[start:start + 65536]


def http_reply(body, **headers):
    lines = [b"HTTP/1.1 200 OK", b"Content-Type: application/json", f"Content-Length: {len(body)}".encode()]
    lines += [f"{name}: {value}".encode() for name, value in headers.items()]
    return b"\r\n".join(lines) + b"\r\n\r\n" + body


class Fixture(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.credential = FakeCredential()
        self.addresses = ["10.20.0.4"]

    def endpoints(self, handler, *items, mode="private"):
        def route(request):
            self.requests.append(request)
            response = handler(request)
            if isinstance(response.stream, httpx.ByteStream):
                response = httpx.Response(response.status_code, headers=response.headers,
                                          stream=Chunks(b"".join(response.stream)))
            return response

        transport = httpx.MockTransport(route)

        async def resolver(host, port):
            return self.addresses

        return ce.CustomerEndpoints(
            settings(mode), parse(*(items or (config(),))), transport=transport, resolver=resolver,
            credentials=ce.EndpointCredentials(credential=self.credential, transport=transport))

    @staticmethod
    def agent(endpoints, identifier="endpoint:contoso"):
        return endpoints.resolve(identifier)


class ConfigurationTests(unittest.TestCase):
    def test_blank_means_no_endpoints(self):
        self.assertEqual(ce.parse_endpoints(None, ""), ())
        self.assertEqual(ce.parse_endpoints("  ", ""), ())

    def test_refuses_unsafe_or_unlisted_destinations(self):
        for url, hosts in (
            (f"http://{HOST}/v1/responses", HOST),
            ("https://other.contoso.internal/v1/responses", HOST),
            (f"https://user:pass@{HOST}/v1", HOST),
            (f"https://{HOST}/v1/responses?api-key=abc", HOST),
            (f"https://{HOST}/v1#frag", HOST),
            ("https://169.254.169.254/metadata", "169.254.169.254"),
            ("https://127.0.0.1/v1", "127.0.0.1"),
            ("https://10.1.2.3/v1", "10.1.2.3"),
            ("https://localhost/v1", "localhost"),
            ("https://[::ffff:169.254.169.254]/v1", HOST),
        ):
            with self.subTest(url=url), self.assertRaises(ce.EndpointConfigError):
                parse(config(url=url), hosts=hosts)

    def test_managed_identity_scope_must_be_the_endpoints_own(self):
        for scope in (*FOUNDRY_SCOPES, "https://management.azure.com/.default", ce.KEY_VAULT_SCOPE,
                      "https://other.contoso.internal/.default", "api://x"):
            with self.subTest(scope=scope), self.assertRaises(ce.EndpointConfigError):
                parse(config(auth={"type": "managed-identity", "scope": scope}))
        self.assertEqual(parse(config(auth={"type": "managed-identity", "scope": f"https://{HOST}/.default"}))[0].scope,
                         f"https://{HOST}/.default")

    def test_key_vault_reference_and_other_settings_are_checked(self):
        bad = (
            config(auth={"type": "key-vault", "secret_uri": "https://evil.example.com/secrets/x"}),
            config(auth={"type": "key-vault", "secret_uri": SECRET_URI, "header": "cookie"}),
            config(auth={"type": "key-vault", "secret_uri": SECRET_URI, "value": SECRET}),
            config(auth={"type": "none"}),
            config(protocol="grpc"),
            config(price_model="no-such-model"),
            config(price_model="model-router"),
            config(timeout_seconds=0),
            config(max_output_tokens=100000),
            config(id="Has Spaces"),
            config(api_key=SECRET),
        )
        for item in bad:
            with self.subTest(item=item), self.assertRaises(ce.EndpointConfigError) as raised:
                parse(item)
            self.assertNotIn(SECRET, str(raised.exception))
        with self.assertRaises(ce.EndpointConfigError):
            parse(config(), config())
        parsed = parse(config(auth={"type": "key-vault", "secret_uri": SECRET_URI, "header": "api-key"}))[0]
        self.assertEqual((parsed.auth, parsed.header), ("key-vault", "api-key"))

    def test_endpoints_are_ignored_outside_a_private_lab(self):
        environ = {ce.ENDPOINTS_ENV: json.dumps([config()]), ce.ALLOWED_HOSTS_ENV: HOST}
        self.assertEqual(list(ce.CustomerEndpoints.from_env(settings("preview"), environ).endpoints), [])
        self.assertEqual(list(ce.CustomerEndpoints.from_env(settings(), environ).endpoints), ["contoso"])


class TurnTests(Fixture):
    async def test_responses_call_uses_only_the_endpoint_scoped_token(self):
        endpoints = self.endpoints(lambda request: httpx.Response(200, json=responses_body()))
        reply = await endpoints.turn(self.agent(endpoints), QUESTION)
        sent = self.requests[0]
        self.assertEqual(str(sent.url), URL)
        self.assertEqual(sent.headers["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(json.loads(sent.content), {"input": QUESTION, "max_output_tokens": 1000, "store": False})
        self.assertEqual(self.credential.scopes, [SCOPE])
        self.assertEqual(reply["text"], MARKER)
        self.assertEqual(reply["usage"], [{"input_tokens": 900, "output_tokens": 120, "cached_tokens": 100}])
        self.assertEqual((reply["deployment"], reply["receipts"], reply["no_answer"]), ("gpt-4.1-mini", [], ""))

    async def test_key_vault_secret_is_read_at_run_time_cached_and_dropped_on_401(self):
        statuses = iter([200, 401, 200])

        def handler(request):
            if request.url.host.endswith(".vault.azure.net"):
                self.assertEqual(request.url.params["api-version"], ce.KEY_VAULT_API_VERSION)
                return httpx.Response(200, json={"value": SECRET})
            self.assertEqual(request.headers["api-key"], SECRET)
            self.assertNotIn("authorization", request.headers)
            return httpx.Response(next(statuses), json=responses_body())

        endpoints = self.endpoints(handler, config(auth={"type": "key-vault", "secret_uri": SECRET_URI,
                                                          "header": "api-key"}))
        agent = self.agent(endpoints)
        await endpoints.turn(agent, QUESTION)
        with self.assertRaises(ce.EndpointFailure) as refused:
            await endpoints.turn(agent, QUESTION)
        self.assertEqual(refused.exception.code, "auth")
        await endpoints.turn(agent, QUESTION)
        vault_reads = [request for request in self.requests if request.url.host.endswith(".vault.azure.net")]
        self.assertEqual(len(vault_reads), 2)
        self.assertEqual(set(self.credential.scopes), {ce.KEY_VAULT_SCOPE})

    async def test_chat_completions_output_limit_and_missing_usage(self):
        body = {"choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": "partial",
                                                                      "tool_calls": [{"id": "1"}]}}]}
        endpoints = self.endpoints(lambda request: httpx.Response(200, json=body),
                                   config(protocol="chat-completions", model="contoso-agent"))
        reply = await endpoints.turn(self.agent(endpoints), QUESTION)
        self.assertEqual(json.loads(self.requests[0].content), {
            "messages": [{"role": "user", "content": QUESTION}], "max_tokens": 1000, "model": "contoso-agent"})
        self.assertTrue(reply["output_limited"])
        self.assertEqual((reply["usage"], reply["usage_reported"], reply["tool_calls_seen"]), ([], False, 1))

    async def test_failures_are_classified_not_scored(self):
        cases = (
            (lambda request: httpx.Response(500), "server_error"),
            (lambda request: httpx.Response(404), "rejected"),
            (lambda request: httpx.Response(302, headers={"Location": "https://169.254.169.254/"}), "redirect"),
            (lambda request: httpx.Response(403), "auth"),
            (lambda request: httpx.Response(200, content=b"not json"), "bad_response"),
            (lambda request: httpx.Response(200, json={"status": "failed"}), "failed"),
            (lambda request: httpx.Response(200, content=b"x" * (ce.MAX_RESPONSE_BYTES + 1)), "too_large"),
        )
        for handler, code in cases:
            with self.subTest(code=code):
                endpoints = self.endpoints(handler)
                with self.assertRaises(ce.EndpointFailure) as raised:
                    await endpoints.turn(self.agent(endpoints), QUESTION)
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(raised.exception.plain_reason, ce.REASONS[code])
                self.assertEqual(raised.exception.outcome,
                                 "error_unreachable" if code in ("redirect", "auth") else "error_incomplete")
        self.assertEqual(len([r for r in self.requests if r.url.host == "169.254.169.254"]), 0)

    async def test_call_dials_the_validated_address_and_keeps_the_host_name_for_tls(self):
        backend = RecordingBackend(http_reply(json.dumps(responses_body()).encode()))
        resolved = []

        async def resolver(host, port):
            resolved.append(host)
            return ["10.20.0.4", "10.20.0.5"]

        endpoints = ce.CustomerEndpoints(settings(), parse(config()), network_backend=backend, resolver=resolver,
                                         credentials=ce.EndpointCredentials(credential=self.credential))
        reply = await endpoints.turn(self.agent(endpoints), QUESTION)
        self.assertEqual(reply["text"], MARKER)
        self.assertEqual(resolved, [HOST])
        self.assertEqual(backend.record["connects"], [("10.20.0.4", 443)])
        self.assertEqual(backend.record["tls"], (HOST, True, ssl.CERT_REQUIRED))
        self.assertIn(f"Host: {HOST}".encode(), backend.record["sent"])
        with self.assertRaises(httpcore.ConnectError):
            await ce.PinnedBackend(HOST, "10.20.0.4", backend).connect_tcp("169.254.169.254", 443)
        self.assertEqual(len(backend.record["connects"]), 1)

    async def test_compressed_replies_are_capped_while_they_are_decoded(self):
        bomb = gzip.compress(b"0" * (64 * ce.MAX_RESPONSE_BYTES))
        self.assertLess(len(bomb), ce.MAX_RESPONSE_BYTES)
        raw_deflate = zlib.compressobj(wbits=-15)
        cases = (
            ({"Content-Encoding": "gzip"}, gzip.compress(json.dumps(responses_body()).encode()), None),
            ({"Content-Encoding": "deflate"},
             raw_deflate.compress(json.dumps(responses_body()).encode()) + raw_deflate.flush(), None),
            ({"Content-Encoding": "gzip"}, bomb, "too_large"),
            ({"Content-Encoding": "br"}, b"anything", "bad_response"),
        )
        for headers, content, code in cases:
            with self.subTest(code=code, encoding=headers["Content-Encoding"]):
                endpoints = self.endpoints(lambda request, headers=headers, content=content: httpx.Response(
                    200, headers=headers, stream=Chunks(content)))
                if code is None:
                    self.assertEqual((await endpoints.turn(self.agent(endpoints), QUESTION))["text"], MARKER)
                    continue
                with self.assertRaises(ce.EndpointFailure) as raised:
                    await endpoints.turn(self.agent(endpoints), QUESTION)
                self.assertEqual(raised.exception.code, code)
        self.assertEqual(self.requests[0].headers["accept-encoding"], "gzip, deflate")
        body = ce.BoundedBody("gzip")
        with self.assertRaises(ce.EndpointFailure):
            body.feed(bomb)
        self.assertLessEqual(len(body.body), ce.MAX_RESPONSE_BYTES)

    async def test_timeouts_throttling_and_content_filter(self):
        def slow(request):
            raise httpx.ReadTimeout("slow", request=request)

        endpoints = self.endpoints(slow)
        with self.assertRaises(TimeoutError):
            await endpoints.turn(self.agent(endpoints), QUESTION)
        endpoints = self.endpoints(lambda request: httpx.Response(429, headers={"Retry-After": "7"}))
        with self.assertRaises(ModelBudgetWait) as busy:
            await endpoints.turn(self.agent(endpoints), QUESTION)
        self.assertEqual(busy.exception.retry_after, 7)
        endpoints = self.endpoints(lambda request: httpx.Response(400, json={"error": {"code": "content_filter"}}))
        with self.assertRaises(ContentFilterBlocked):
            await endpoints.turn(self.agent(endpoints), QUESTION)

    async def test_local_address_after_dns_change_and_daily_cap_send_nothing(self):
        endpoints = self.endpoints(lambda request: httpx.Response(200, json=responses_body()),
                                   config(max_calls_per_day=1))
        self.addresses = ["10.20.0.4", "169.254.169.254"]
        with self.assertRaises(ce.EndpointFailure) as raised:
            await endpoints.turn(self.agent(endpoints), QUESTION)
        self.assertEqual(raised.exception.code, "destination")
        self.assertEqual((self.requests, self.credential.scopes), ([], []))
        self.addresses = ["10.20.0.4"]
        await endpoints.turn(self.agent(endpoints), QUESTION)
        with self.assertRaises(ce.EndpointFailure) as capped:
            await endpoints.turn(self.agent(endpoints), QUESTION)
        self.assertEqual(capped.exception.code, "daily_cap")
        self.assertEqual(len(self.requests), 1)

    async def test_unknown_ids_never_reach_other_agents(self):
        endpoints = self.endpoints(lambda request: httpx.Response(200, json=responses_body()))
        called = []

        async def resolve_agent(identifier):
            called.append(identifier)
            return {"id": identifier}

        hooks = endpoints.wrap(resolve_agent=resolve_agent, turn=None, deployment_for=lambda agent: "x",
                               uses_tools=lambda agent: True)
        self.assertIsNone(await hooks["resolve_agent"]("endpoint:missing"))
        self.assertEqual(await hooks["resolve_agent"]("document-intake"), {"id": "document-intake"})
        self.assertEqual(called, ["document-intake"])
        agent = await hooks["resolve_agent"]("endpoint:contoso")
        self.assertEqual((hooks["deployment_for"](agent), hooks["uses_tools"](agent)), ("gpt-4.1-mini", False))


class LabRunTests(Fixture):
    async def test_quick_check_run_labels_the_endpoint_and_keeps_failures_apart(self):
        replies = iter([
            lambda request: httpx.Response(200, json=responses_body(f"{MARKER} refund policy")),
            lambda request: httpx.Response(200, json=responses_body("no match here", usage=False)),
            lambda request: httpx.Response(503),
        ])
        endpoints = self.endpoints(lambda request: next(replies)(request))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        async def no_agents():
            return []

        async def unused(*args):
            raise AssertionError("a Lab agent hook was called for a customer endpoint")

        evaluations = lab.LabEvaluations(
            settings(), list_agents=no_agents, **endpoints.wrap(
                resolve_agent=unused, turn=unused, deployment_for=unused, uses_tools=unused),
            limits=UsageLimits(200, 1000), directory=folder.name, sleep=lambda seconds: asyncio.sleep(0))
        application = FastAPI()

        @application.middleware("http")
        async def request_ids(request, call_next):
            request.state.request_id = "test-request"
            return await call_next(request)

        application.include_router(endpoints.router)
        application.include_router(evaluations.router)
        client = AsyncClient(transport=ASGITransport(app=application), base_url="https://testserver", headers=HEADERS)
        self.addAsyncCleanup(client.aclose)

        listed = (await client.get("/api/evaluate/endpoints")).json()
        self.assertEqual([item["id"] for item in listed], ["endpoint:contoso"])
        self.assertEqual(listed[0]["evidence"]["tools"], "unavailable")
        self.assertNotIn(HOST, json.dumps(listed))
        self.assertNotIn(SCOPE, json.dumps(listed))
        plan = (await client.get("/api/evaluate/test-sets", params={"agent": "endpoint:contoso"})).json()
        self.assertEqual([item["id"] for item in plan], ["custom"])
        self.assertIsNotNone(plan[0]["estimate"]["usdAtMost"])

        with self.assertLogs("uvicorn.error") as logs:
            started = await client.post("/api/evaluate/runs", json={
                "agent": "endpoint:contoso", "testSetId": "custom", "customQuestions": [
                    {"question": QUESTION, "expectedPoint": "refund policy"},
                    {"question": "Second?", "expectedPoint": "refund policy"}, "Third?"]})
            self.assertEqual(started.status_code, 202, started.text)
            run_id = started.json()["runId"]
            for _ in range(400):
                done = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
                if done["state"] not in ("queued", "running"):
                    break
                await asyncio.sleep(0.01)
        self.assertEqual(done["state"], "done")
        report = done["report"]
        self.assertTrue(report["title"].startswith("Customer endpoint: Contoso support API"))
        self.assertTrue(any(note.startswith("Customer endpoint: answers came from") for note in report["notes"]))
        self.assertNotIn("Quick Check — indicative", report["title"])
        failed = {item["case_id"]: item["reason"] for item in report["results"][0]["failed_cases"]}
        self.assertEqual(failed, {"your-question-2": "the expected point was not found",
                                  "your-question-3": ce.REASONS["server_error"]})
        result = report["results"][0]
        self.assertEqual({item["case_id"]: item["outcome"] for item in result["failed_cases"]},
                         {"your-question-2": "failed_check", "your-question-3": "error_incomplete"})
        self.assertEqual(result["outcome_counts"]["error_incomplete"], 1)
        self.assertEqual(result["pass_rate"]["mean"], 0.5)
        measured = report["results"][0]["case_measurements"]
        self.assertIsNotNone(measured[0]["cost_usd"])
        self.assertIsNone(measured[1]["cost_usd"])
        self.assertIsNone(report["results"][0]["cost_per_100_conversations_usd"])
        for text in (QUESTION, MARKER, TOKEN, SECRET, HOST, SCOPE):
            for payload in (json.dumps(done), str(logs.output)):
                self.assertNotIn(text, payload)
        for scope in FOUNDRY_SCOPES:
            self.assertNotIn(scope, self.credential.scopes)


if __name__ == "__main__":
    unittest.main()
