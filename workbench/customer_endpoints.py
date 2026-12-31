"""Evaluate a customer-owned HTTPS endpoint with the Lab's Quick Check flow (S17, issue #896).

A Lab admin lists each authorized endpoint in WORKBENCH_CUSTOMER_ENDPOINTS and names its host again in
WORKBENCH_CUSTOMER_ENDPOINT_ALLOWED_HOSTS. People pick an endpoint by id only; they never send a URL, so the Lab can't
be pointed at an arbitrary destination. Two request contracts are supported: OpenAI-compatible Responses
(`responses`) and Chat Completions (`chat-completions`).

Credentials are fetched at run time and are scoped to the endpoint: an Entra token for the endpoint's own API scope
from the Lab's managed identity, or a secret read from Key Vault with that identity. The Lab's Foundry token is never
used or forwarded. Nothing here logs or saves a prompt, a reply, a URL or a credential.

The endpoint plugs into the existing evaluation routes through `wrap`, so the plan, cost cap, daily budget, run loop
and report are the same as for Lab agents. A failure (timeout, throttling, refused credential, server error, reply in
the wrong shape) is reported with its own fixed reason, never as a wrong answer.
"""
import asyncio
import ipaddress
import json
import logging
import os
import re
import time
import zlib
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

import httpcore
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import scoring_contract
from lab_evaluations import (EMPTY_ANSWER_REASON, INCOMPLETE_REASON, OUTPUT_LIMIT_REASON, PRICES_PATH,
                             EvaluationTurnFailed, load_json, resolve_rate)
from model_budget import ModelBudgetWait
from request_guard import request_allowed
from safety_errors import ContentFilterBlocked

LOGGER = logging.getLogger("uvicorn.error")

ENDPOINTS_ENV = "WORKBENCH_CUSTOMER_ENDPOINTS"
ALLOWED_HOSTS_ENV = "WORKBENCH_CUSTOMER_ENDPOINT_ALLOWED_HOSTS"
PREFIX = "endpoint:"
PROTOCOLS = ("responses", "chat-completions")
HEADERS = {"bearer": "Authorization", "api-key": "api-key", "x-api-key": "x-api-key"}
KEY_VAULT_SCOPE = "https://vault.azure.net/.default"
KEY_VAULT_API_VERSION = "7.4"
KEY_VAULT_SUFFIXES = (".vault.azure.net", ".vault.usgovcloudapi.net", ".vault.azure.cn")
SECRET_PATH = re.compile(r"/secrets/[0-9A-Za-z-]{1,127}(/[0-9a-f]{32})?/?\Z")
ENDPOINT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
HOST_NAME = re.compile(r"(?=.{1,253}\Z)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\Z")
API_SCOPE = re.compile(r"api://[0-9A-Za-z._-]{1,128}(/[0-9A-Za-z._-]{1,128})?/\.default\Z")
SECRET_QUERY_KEYS = frozenset({"key", "api-key", "api_key", "apikey", "code", "sig", "token", "access_token",
                               "subscription-key", "password", "secret"})
BLOCKED_HOSTS = frozenset({"localhost", "metadata", "metadata.azure.internal", "metadata.google.internal"})
# The Azure instance metadata service and the platform's wire server answer from inside every VNet.
BLOCKED_ADDRESSES = frozenset({ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("168.63.129.16")})
TOOL_ITEM_TYPES = frozenset({"function_call", "mcp_call", "file_search_call", "web_search_call",
                             "code_interpreter_call", "computer_call", "custom_tool_call"})
CONTENT_FILTER = "content_filter"

DEFAULT_TIMEOUT_SECONDS = 60
MAX_TIMEOUT_SECONDS = 120
DEFAULT_MAX_OUTPUT_TOKENS = 1000
MAX_OUTPUT_TOKENS = 4096
DEFAULT_MAX_CALLS_PER_DAY = 50
MAX_CALLS_PER_DAY = 1000
MAX_RESPONSE_BYTES = 1_048_576
SECRET_TTL_SECONDS = 300
MAX_ENDPOINTS = 10
MAX_BUSY_WAIT_SECONDS = 20

EVIDENCE_NOTE = (
    "Customer endpoint: answers came from an HTTPS API the customer runs, called through the Lab's {protocol} "
    "adapter. This is not a Foundry agent and not a simulation. The Lab sees only the reply text and any usage the "
    "endpoint reports, so tool use is not observed, and cost uses the {price_model} list price the Lab admin chose. "
    "Questions the endpoint did not answer (timeouts, throttling, errors) are listed with their own reason."
)

REASONS = {
    "timeout": "the endpoint did not answer in time",
    "unreachable": "the endpoint could not be reached",
    "auth": "the endpoint refused the Lab's credential",
    "credential": "the Lab could not get a credential for the endpoint",
    "server_error": "the endpoint returned a server error",
    "rejected": "the endpoint rejected the request",
    "redirect": "the endpoint answered with a redirect, which the Lab does not follow",
    "too_large": "the endpoint's reply was too large",
    "bad_response": "the endpoint's reply was not in the configured format",
    "failed": "the endpoint reported that its response failed",
    "destination": "the endpoint's address is not an allowed destination",
    "daily_cap": "the endpoint's daily call cap in this Lab was reached; nothing was sent",
}
# The failures where no request got through to the endpoint. The rest reached it and got no usable answer back.
NOT_REACHED = frozenset({"unreachable", "auth", "credential", "redirect", "destination", "daily_cap"})


class EndpointConfigError(ValueError):
    """The endpoint configuration is not valid. The message names the setting, never a secret."""


class EndpointFailure(EvaluationTurnFailed):
    """A call that ended without an answer because of the endpoint, not the answer. `plain_reason` is a fixed phrase.

    `outcome` is its scoring_contract infrastructure error, so the report counts it apart from the agent's answers.
    """

    def __init__(self, code):
        super().__init__(code)
        self.code = code
        self.plain_reason = REASONS[code]
        self.outcome = scoring_contract.ERROR_UNREACHABLE if code in NOT_REACHED else scoring_contract.ERROR_INCOMPLETE


class EndpointTimeout(TimeoutError):
    code = "timeout"
    plain_reason = REASONS["timeout"]


class PinnedBackend(httpcore.AsyncNetworkBackend):
    """Dials only the address `check_destination` validated, so the host name is never resolved a second time.

    TLS still runs against the host name: httpcore passes the URL's host as the SNI name and checks the certificate
    for it, and the Host header is the host name, so pinning the address changes where the socket goes and nothing
    else.
    """

    def __init__(self, host, address, backend=None):
        self.host, self.address = host, address
        self.backend = backend or httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):  # noqa: ASYNC109
        if host != self.host:
            raise httpcore.ConnectError("not the configured endpoint host")
        return await self.backend.connect_tcp(self.address, port, timeout=timeout, local_address=local_address,
                                              socket_options=socket_options)

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):  # noqa: ASYNC109
        raise httpcore.ConnectError("unix sockets are not used")

    async def sleep(self, seconds):
        await self.backend.sleep(seconds)


class PinnedTransport(httpx.AsyncHTTPTransport):
    """An httpx transport whose connections go to one validated address. No proxy, no retries."""

    def __init__(self, host, address, backend=None):
        super().__init__(trust_env=False)
        # httpx has no public option for the network backend, so swap in a pool that uses the pinned one.
        self._pool = httpcore.AsyncConnectionPool(ssl_context=httpx.create_ssl_context(trust_env=False),
                                                  network_backend=PinnedBackend(host, address, backend))


class BoundedBody:
    """Collects a reply body, decoding gzip or deflate here so decoded bytes are counted as they are produced.

    Decompression is asked for at most one byte past the cap at a time, so a small compressed reply that expands
    to gigabytes stops at the cap instead of being expanded in memory first.
    """

    def __init__(self, content_encoding, limit=MAX_RESPONSE_BYTES):
        encoding = (content_encoding or "").strip().lower()
        self.limit, self.raw, self.body = limit, 0, bytearray()
        self.wbits = {"": None, "identity": None, "gzip": 31, "x-gzip": 31, "deflate": 15}.get(encoding, 0)
        if self.wbits == 0:
            raise EndpointFailure("bad_response")
        self.inflater = zlib.decompressobj(self.wbits) if self.wbits else None
        self.started = False

    def add(self, data):
        if len(self.body) + len(data) > self.limit:
            raise EndpointFailure("too_large")
        self.body += data

    def feed(self, chunk):
        self.raw += len(chunk)
        if self.raw > self.limit:
            raise EndpointFailure("too_large")
        if self.inflater is None:
            self.add(chunk)
            return
        data = chunk
        while data:
            try:
                out = self.inflater.decompress(data, self.limit - len(self.body) + 1)
            except zlib.error:
                if self.wbits != 15 or self.started:
                    raise EndpointFailure("bad_response") from None
                # Some servers send raw deflate without the zlib header, as httpx also allows.
                self.wbits, self.inflater = -15, zlib.decompressobj(-15)
                continue
            self.started = True
            self.add(out)
            if self.inflater.unconsumed_tail:
                data = self.inflater.unconsumed_tail
            elif self.inflater.eof and self.inflater.unused_data and self.wbits == 31:
                data, self.inflater = self.inflater.unused_data, zlib.decompressobj(31)
            else:
                data = b""

    def finish(self):
        if self.inflater is not None:
            try:
                self.add(self.inflater.flush())
            except zlib.error:
                raise EndpointFailure("bad_response") from None
        return bytes(self.body)


@dataclass(frozen=True)
class EndpointConfig:
    id: str
    label: str
    url: str
    host: str
    port: int
    protocol: str
    auth: str
    scope: str = ""
    secret_uri: str = ""
    header: str = "bearer"
    model: str = ""
    price_model: str = ""
    timeout_s: float = DEFAULT_TIMEOUT_SECONDS
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    max_calls_per_day: int = DEFAULT_MAX_CALLS_PER_DAY

    @property
    def agent_id(self):
        return PREFIX + self.id

    def public(self):
        """What the Lab may show about the endpoint: never its URL, scope or secret reference."""
        return {"id": self.agent_id, "label": f"Customer endpoint: {self.label}", "kind": "customer-endpoint",
                "protocol": self.protocol, "auth": self.auth, "priceModel": self.price_model,
                "timeoutSeconds": self.timeout_s, "maxOutputTokens": self.max_output_tokens,
                "maxCallsPerDay": self.max_calls_per_day,
                "evidence": {"answers": "measured", "latency": "measured",
                             "tokens": "measured when the endpoint reports usage, otherwise unavailable",
                             "cost": f"estimated at the {self.price_model} list price",
                             "tools": "unavailable"}}


# Configuration ---------------------------------------------------------------------------------------------------

def blocked_address(address):
    return (address in BLOCKED_ADDRESSES or address.is_loopback or address.is_link_local or address.is_multicast
            or address.is_unspecified or address.is_reserved
            or (address.version == 6 and address.ipv4_mapped is not None and blocked_address(address.ipv4_mapped)))


def parse_allowed_hosts(raw):
    hosts = set()
    for item in (raw or "").split(","):
        host = item.strip().lower()
        if host:
            if not HOST_NAME.fullmatch(host) or host.rsplit(".", 1)[-1].isdigit():
                raise EndpointConfigError(f"{ALLOWED_HOSTS_ENV} must list host names, not IP addresses, separated by commas")
            hosts.add(host)
    return frozenset(hosts)


def validate_url(url, allowed_hosts):
    """(host, port) for an allowed HTTPS endpoint URL, or EndpointConfigError."""
    if not isinstance(url, str) or len(url) > 2048 or any(ord(char) < 33 for char in url):
        raise EndpointConfigError("url must be an HTTPS URL")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise EndpointConfigError("url must be an HTTPS URL")
    if parts.username is not None or parts.password is not None or parts.fragment:
        raise EndpointConfigError("url must not hold a user name, password or fragment")
    if any(key.lower() in SECRET_QUERY_KEYS for key, _ in parse_qsl(parts.query, keep_blank_values=True)):
        raise EndpointConfigError("url must not hold a key or token; use the auth setting")
    host = parts.hostname.lower().rstrip(".")
    try:
        port = parts.port or 443
    except ValueError as problem:
        raise EndpointConfigError("url has an invalid port") from problem
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if host in BLOCKED_HOSTS or host.endswith(".localhost") or (address is not None and blocked_address(address)):
        raise EndpointConfigError("url points at a local or platform address")
    if host not in allowed_hosts:
        raise EndpointConfigError(f"url host must be listed in {ALLOWED_HOSTS_ENV}")
    return host, port


def bounded_number(item, key, default, low, high, *, integer):
    value = item.get(key, default)
    kind = int if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, kind) or not low <= value <= high:
        raise EndpointConfigError(f"{key} must be a number from {low} to {high}")
    return value


def text_field(item, key, *, required=True, limit=200):
    value = item.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit \
            or any(ord(char) < 32 for char in value):
        raise EndpointConfigError(f"{key} must be {'a non-empty' if required else 'a'} string of at most {limit} characters")
    return value.strip()


def parse_endpoint(item, allowed_hosts, prices):
    if not isinstance(item, dict):
        raise EndpointConfigError("each endpoint must be an object")
    known = {"id", "label", "url", "protocol", "auth", "model", "price_model", "timeout_seconds",
             "max_output_tokens", "max_calls_per_day"}
    if unknown := set(item) - known:
        raise EndpointConfigError(f"unknown endpoint settings: {', '.join(sorted(unknown))}")
    endpoint_id = item.get("id")
    if not isinstance(endpoint_id, str) or not ENDPOINT_ID.fullmatch(endpoint_id):
        raise EndpointConfigError("id must be 1-40 lowercase letters, digits or hyphens")
    host, port = validate_url(item.get("url"), allowed_hosts)
    protocol = item.get("protocol")
    if protocol not in PROTOCOLS:
        raise EndpointConfigError(f"protocol must be one of {', '.join(PROTOCOLS)}")
    auth = item.get("auth")
    if not isinstance(auth, dict):
        raise EndpointConfigError("auth must be an object")
    mode, scope, secret_uri, header = auth.get("type"), "", "", auth.get("header", "bearer")
    if mode == "managed-identity":
        if set(auth) - {"type", "scope"}:
            raise EndpointConfigError("managed-identity auth takes only type and scope")
        scope = auth.get("scope")
        own_scope = f"https://{host}/.default"
        if not isinstance(scope, str) or not (API_SCOPE.fullmatch(scope) or scope == own_scope):
            # Only the endpoint's own app registration: never a Foundry, Azure management or Key Vault token.
            raise EndpointConfigError(f"auth.scope must be api://<app>/.default or {own_scope}")
        header = "bearer"
    elif mode == "key-vault":
        if set(auth) - {"type", "secret_uri", "header"}:
            raise EndpointConfigError("key-vault auth takes only type, secret_uri and header")
        secret_uri = auth.get("secret_uri")
        parts = urlsplit(secret_uri) if isinstance(secret_uri, str) else None
        if (parts is None or parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment
                or parts.username or parts.port not in (None, 443) or not parts.hostname.endswith(KEY_VAULT_SUFFIXES)
                or not SECRET_PATH.fullmatch(parts.path)):
            raise EndpointConfigError("auth.secret_uri must be a Key Vault secret URI")
        if header not in HEADERS:
            raise EndpointConfigError(f"auth.header must be one of {', '.join(HEADERS)}")
    else:
        raise EndpointConfigError("auth.type must be managed-identity or key-vault")
    price_model = text_field(item, "price_model", limit=80)
    if resolve_rate(prices["models"], price_model) is None or price_model.lower().startswith("model-router"):
        raise EndpointConfigError("price_model must name a model in the Lab's price list, so the cost cap holds")
    return EndpointConfig(
        id=endpoint_id, label=text_field(item, "label", limit=80), url=item["url"], host=host, port=port,
        protocol=protocol, auth=mode, scope=scope, secret_uri=secret_uri, header=header,
        model=text_field(item, "model", required=False, limit=120), price_model=price_model,
        timeout_s=bounded_number(item, "timeout_seconds", DEFAULT_TIMEOUT_SECONDS, 1, MAX_TIMEOUT_SECONDS, integer=False),
        max_output_tokens=bounded_number(item, "max_output_tokens", DEFAULT_MAX_OUTPUT_TOKENS, 16, MAX_OUTPUT_TOKENS,
                                         integer=True),
        max_calls_per_day=bounded_number(item, "max_calls_per_day", DEFAULT_MAX_CALLS_PER_DAY, 1, MAX_CALLS_PER_DAY,
                                         integer=True))


def parse_endpoints(raw, allowed_hosts_raw, prices=None):
    """The configured endpoints. Unset or blank means none. Any invalid entry stops the Lab from starting."""
    if raw is None or not raw.strip():
        return ()
    try:
        items = json.loads(raw)
    except ValueError as problem:
        raise EndpointConfigError(f"{ENDPOINTS_ENV} must be a JSON list") from problem
    if not isinstance(items, list) or len(items) > MAX_ENDPOINTS:
        raise EndpointConfigError(f"{ENDPOINTS_ENV} must be a JSON list of at most {MAX_ENDPOINTS} endpoints")
    allowed_hosts = parse_allowed_hosts(allowed_hosts_raw)
    prices = prices or load_json(PRICES_PATH)
    endpoints, seen = [], set()
    for number, item in enumerate(items, 1):
        try:
            endpoint = parse_endpoint(item, allowed_hosts, prices)
        except EndpointConfigError as problem:
            raise EndpointConfigError(f"{ENDPOINTS_ENV} endpoint {number}: {problem}") from None
        if endpoint.id in seen:
            raise EndpointConfigError(f"{ENDPOINTS_ENV} endpoint {number}: id is used twice")
        seen.add(endpoint.id)
        endpoints.append(endpoint)
    return tuple(endpoints)


# Credentials -----------------------------------------------------------------------------------------------------

class EndpointCredentials:
    """Run-time credentials for one endpoint at a time, from the Lab's managed identity. Held in memory only."""

    def __init__(self, credential=None, transport=None, clock=time.monotonic):
        self._credential, self._transport, self._clock = credential, transport, clock
        self._secrets = {}

    def credential(self):
        if self._credential is None:
            from azure.identity.aio import ManagedIdentityCredential
            self._credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        return self._credential

    async def token(self, scope):
        return (await self.credential().get_token(scope)).token

    async def secret(self, endpoint):
        cached = self._secrets.get(endpoint.id)
        if cached and cached[1] > self._clock():
            return cached[0]
        token = await self.token(KEY_VAULT_SCOPE)
        async with httpx.AsyncClient(transport=self._transport, follow_redirects=False, trust_env=False,
                                     timeout=httpx.Timeout(15)) as client:
            response = await client.get(endpoint.secret_uri, params={"api-version": KEY_VAULT_API_VERSION},
                                        headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 200:
            raise RuntimeError(f"key vault status {response.status_code}")
        value = response.json().get("value")
        if not isinstance(value, str) or not value or any(ord(char) < 32 for char in value):
            raise RuntimeError("key vault secret is empty or not a header value")
        self._secrets[endpoint.id] = (value, self._clock() + SECRET_TTL_SECONDS)
        return value

    async def headers(self, endpoint):
        if endpoint.auth == "managed-identity":
            return {"Authorization": f"Bearer {await self.token(endpoint.scope)}"}
        value = await self.secret(endpoint)
        name = HEADERS[endpoint.header]
        return {name: f"Bearer {value}" if endpoint.header == "bearer" else value}

    def forget(self, endpoint):
        self._secrets.pop(endpoint.id, None)

    async def close(self):
        self._secrets.clear()
        if self._credential is not None and hasattr(self._credential, "close"):
            await self._credential.close()


# Replies ---------------------------------------------------------------------------------------------------------

def request_body(endpoint, prompt):
    if endpoint.protocol == "responses":
        body = {"input": prompt, "max_output_tokens": endpoint.max_output_tokens, "store": False}
    else:
        body = {"messages": [{"role": "user", "content": prompt}], "max_tokens": endpoint.max_output_tokens}
    if endpoint.model:
        body["model"] = endpoint.model
    return body


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def usage_record(usage, input_key, output_key, details_key):
    """One usage record when the endpoint reported both token counts, otherwise none (cost becomes unknown)."""
    if not isinstance(usage, dict):
        return []
    input_tokens, output_tokens = count(usage.get(input_key)), count(usage.get(output_key))
    if input_tokens is None or output_tokens is None:
        return []
    record = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    details = usage.get(details_key)
    if isinstance(details, dict) and count(details.get("cached_tokens")) is not None:
        record["cached_tokens"] = details["cached_tokens"]
    return [record]


def parse_responses(data):
    """(text, status, output_limited, tool_calls_seen, usage) from a Responses-shaped body."""
    status = data.get("status", "completed")
    if status == "failed":
        raise EndpointFailure("failed")
    if status not in ("completed", "incomplete"):
        raise EndpointFailure("bad_response")
    reason = (data.get("incomplete_details") or {}).get("reason") if isinstance(data.get("incomplete_details"), dict) else None
    if status == "incomplete" and reason == CONTENT_FILTER:
        raise ContentFilterBlocked()
    output = data.get("output")
    if output is not None and not isinstance(output, list):
        raise EndpointFailure("bad_response")
    texts, tools = [], 0
    for item in output or []:
        if not isinstance(item, dict):
            raise EndpointFailure("bad_response")
        if item.get("type") in TOOL_ITEM_TYPES:
            tools += 1
        if item.get("type") == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                    texts.append(part["text"])
    text = data["output_text"] if isinstance(data.get("output_text"), str) else "".join(texts)
    if output is None and not isinstance(data.get("output_text"), str):
        raise EndpointFailure("bad_response")
    limited = status == "incomplete" and reason == "max_output_tokens"
    return text, status, limited, tools, usage_record(data.get("usage"), "input_tokens", "output_tokens",
                                                      "input_tokens_details")


def parse_chat(data):
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise EndpointFailure("bad_response")
    choice = choices[0]
    finish = choice.get("finish_reason")
    if finish == CONTENT_FILTER:
        raise ContentFilterBlocked()
    message = choice.get("message")
    if not isinstance(message, dict):
        raise EndpointFailure("bad_response")
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise EndpointFailure("bad_response")
    tools = len(message.get("tool_calls") or []) if isinstance(message.get("tool_calls"), list) else 0
    status = "completed" if finish in (None, "stop", "length", "tool_calls", "function_call") else "incomplete"
    return content or "", status, finish == "length", tools, usage_record(
        data.get("usage"), "prompt_tokens", "completion_tokens", "prompt_tokens_details")


def error_code(data):
    error = data.get("error") if isinstance(data, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code.lower() if isinstance(code, str) else ""


def retry_after(headers):
    try:
        return min(max(float(headers.get("retry-after", "5")), 1), MAX_BUSY_WAIT_SECONDS)
    except ValueError:
        return 5


# The adapter -----------------------------------------------------------------------------------------------------

class CustomerEndpoints:
    """The configured customer endpoints, the GET /api/evaluate/endpoints route and the `turn` that calls one."""

    def __init__(self, settings, endpoints=(), *, credentials=None, transport=None, network_backend=None,
                 resolver=None, clock=time.monotonic, day=None):
        self.settings = settings
        self.endpoints = {endpoint.id: endpoint for endpoint in endpoints}
        self.credentials = credentials or EndpointCredentials()
        # `transport` replaces the pinned transport in tests only; `network_backend` is what the pinned one dials with.
        self.transport, self.network_backend, self.clock = transport, network_backend, clock
        self.resolver = resolver or self.resolve_addresses
        self.day = day or (lambda: time.strftime("%Y-%m-%d", time.gmtime()))
        self.calls = {}
        self.router = APIRouter()
        self.router.add_api_route("/api/evaluate/endpoints", self.listing, methods=["GET"])

    @classmethod
    def from_env(cls, settings, environ=None, **options):
        environ = os.environ if environ is None else environ
        endpoints = parse_endpoints(environ.get(ENDPOINTS_ENV), environ.get(ALLOWED_HOSTS_ENV))
        if endpoints and settings.mode != "private":
            LOGGER.warning(json.dumps({"event": "workbench_customer_endpoints_ignored", "reason": "not_private"}))
            endpoints = ()
        return cls(settings, endpoints, **options)

    async def listing(self, request: Request):
        if not request_allowed(request, self.settings.origins):
            request.state.error_code = "request_not_allowed"
            return JSONResponse({"error": {"code": "request_not_allowed", "message": "That request was not allowed."},
                                 "request_id": request.state.request_id}, status_code=403)
        return [endpoint.public() for endpoint in self.endpoints.values()]

    def resolve(self, identifier):
        """The evaluation agent for `endpoint:<id>`, or None when no such endpoint is configured."""
        if not isinstance(identifier, str) or not identifier.startswith(PREFIX):
            return None
        endpoint = self.endpoints.get(identifier.removeprefix(PREFIX))
        if endpoint is None:
            return None
        return {"id": endpoint.agent_id, "agent": endpoint.agent_id, "label": f"Customer endpoint: {endpoint.label}",
                "customer_endpoint": endpoint.id, "model": endpoint.price_model, "tools": {},
                "evidence_note": EVIDENCE_NOTE.format(protocol=endpoint.protocol, price_model=endpoint.price_model)}

    def wrap(self, *, resolve_agent, turn, deployment_for, uses_tools):
        """The LabEvaluations hooks with customer endpoints added. Every other agent goes to the original hooks."""

        async def resolve(identifier):
            found = self.resolve(identifier)
            if found is not None or (isinstance(identifier, str) and identifier.startswith(PREFIX)):
                return found
            return await resolve_agent(identifier)

        async def ask(agent, prompt):
            return await (self.turn if agent.get("customer_endpoint") else turn)(agent, prompt)

        return {"resolve_agent": resolve, "turn": ask,
                "deployment_for": lambda agent: agent["model"] if agent.get("customer_endpoint") else deployment_for(agent),
                "uses_tools": lambda agent: False if agent.get("customer_endpoint") else uses_tools(agent)}

    @staticmethod
    async def resolve_addresses(host, port):
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=0)
        return [info[4][0] for info in infos]

    async def check_destination(self, endpoint):
        """The address to dial, after refusing a host that now resolves to a local or platform address.

        Every resolved address must be allowed, and the call then connects to the first one, so a DNS answer that
        changes between this check and the connection can't move the call somewhere else.
        """
        try:
            addresses = await self.resolver(endpoint.host, endpoint.port)
        except OSError:
            raise EndpointFailure("unreachable") from None
        checked = []
        for address in addresses:
            try:
                parsed = ipaddress.ip_address(address.split("%", 1)[0])
            except ValueError:
                raise EndpointFailure("destination") from None
            if blocked_address(parsed):
                raise EndpointFailure("destination")
            checked.append(str(parsed))
        if not checked:
            raise EndpointFailure("unreachable")
        return checked[0]

    def admit(self, endpoint):
        key = (endpoint.id, self.day())
        used = self.calls.get(key, 0)
        if used >= endpoint.max_calls_per_day:
            raise EndpointFailure("daily_cap")
        self.calls = {item: value for item, value in self.calls.items() if item[1] == key[1]}
        self.calls[key] = used + 1

    def log(self, endpoint, outcome, status=None):
        LOGGER.info(json.dumps({"event": "workbench_customer_endpoint_call", "endpoint": endpoint.id,
                                "outcome": outcome, "status": status}))

    async def turn(self, agent, prompt):
        """One call to the endpoint. Returns the Lab reply shape, or raises a classified failure."""
        endpoint = self.endpoints.get(agent.get("customer_endpoint"))
        if endpoint is None:
            raise EndpointFailure("destination")
        address = await self.check_destination(endpoint)
        try:
            headers = await self.credentials.headers(endpoint)
        except Exception as problem:
            self.log(endpoint, "credential_failed")
            LOGGER.warning(json.dumps({"event": "workbench_customer_endpoint_credential_failed",
                                       "endpoint": endpoint.id, "error_type": type(problem).__name__}))
            raise EndpointFailure("credential") from None
        self.admit(endpoint)
        headers.update({"Content-Type": "application/json", "Accept": "application/json",
                        "Accept-Encoding": "gzip, deflate"})
        started = self.clock()
        try:
            async with asyncio.timeout(endpoint.timeout_s):
                status, response_headers, body = await self.post(endpoint, address, headers,
                                                                  request_body(endpoint, prompt))
        except (TimeoutError, httpx.TimeoutException):
            self.log(endpoint, "timeout")
            raise EndpointTimeout() from None
        except httpx.HTTPError:
            self.log(endpoint, "unreachable")
            raise EndpointFailure("unreachable") from None
        elapsed = self.clock() - started
        data = self.classify(endpoint, status, response_headers, body)
        text, state, limited, tools, usage = (parse_responses if endpoint.protocol == "responses" else parse_chat)(data)
        no_answer = ""
        if state == "incomplete" and not limited:
            no_answer = INCOMPLETE_REASON
        elif not text.strip():
            no_answer = OUTPUT_LIMIT_REASON if limited else EMPTY_ANSWER_REASON
        self.log(endpoint, "answered" if not no_answer else "no_answer", status)
        return {"text": text, "receipts": [], "elapsed_s": elapsed, "usage": usage, "deployment": endpoint.price_model,
                "no_answer": no_answer, "output_limited": limited, "tool_calls_seen": tools,
                "usage_reported": bool(usage)}

    async def post(self, endpoint, address, headers, body):
        transport = self.transport or PinnedTransport(endpoint.host, address, self.network_backend)
        async with httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False,
                                     timeout=httpx.Timeout(endpoint.timeout_s)) as client:
            async with client.stream("POST", endpoint.url, headers=headers, json=body) as response:
                try:
                    reply = BoundedBody(response.headers.get("content-encoding"))
                    async for chunk in response.aiter_raw():
                        reply.feed(chunk)
                    return response.status_code, response.headers, reply.finish()
                except EndpointFailure as failure:
                    self.log(endpoint, failure.code, response.status_code)
                    raise

    def classify(self, endpoint, status, headers, body):
        try:
            data = json.loads(body) if body else None
        except ValueError:
            data = None
        if status == 429:
            self.log(endpoint, "throttled", status)
            raise ModelBudgetWait(retry_after(headers))
        if 300 <= status < 400:
            self.log(endpoint, "redirect", status)
            raise EndpointFailure("redirect")
        if status in (401, 403):
            self.log(endpoint, "auth", status)
            self.credentials.forget(endpoint)
            raise EndpointFailure("auth")
        if status == 400 and error_code(data) in ("content_filter", "content_policy_violation", "responsibleaipolicyviolation"):
            self.log(endpoint, "blocked", status)
            raise ContentFilterBlocked()
        if status >= 500:
            self.log(endpoint, "server_error", status)
            raise EndpointFailure("server_error")
        if status != 200:
            self.log(endpoint, "rejected", status)
            raise EndpointFailure("rejected")
        if not isinstance(data, dict):
            self.log(endpoint, "bad_response", status)
            raise EndpointFailure("bad_response")
        return data

    async def close(self):
        await self.credentials.close()
