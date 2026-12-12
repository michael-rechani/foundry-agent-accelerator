"""Shared start-up helpers for Microsoft Foundry hosted agents.

A hosted agent is uploaded as a standalone zip. Agents that import this helper
ship it beside main.py. The basic-responses sample keeps its own start-up on
purpose so that it stays one self-contained file to read.
"""

import asyncio
import inspect
import os
import re
from collections.abc import Mapping
from typing import NamedTuple
from urllib.parse import urlparse

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer

MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
AI_GATEWAY_DEFAULT_SCOPE = "https://cognitiveservices.azure.com/.default"
AI_GATEWAY_MAX_URL_LENGTH = 2048
TOKEN_SCOPE_MAX_LENGTH = 512
HOSTNAME_PATTERN = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\Z"
)
SAFE_URI_PATH_PATTERN = re.compile(r"/[A-Za-z0-9._~/%-]*\Z")
SAFE_SCOPE_PATH_PATTERN = re.compile(r"/[A-Za-z0-9._~/-]*\Z")


class AgentSettings(NamedTuple):
    endpoint: str
    model: str
    name: str
    instructions: str
    store_responses: bool
    ai_gateway_openai_base_url: str = ""
    ai_gateway_token_scope: str = ""


def _valid_project_endpoint(value: str) -> bool:
    try:
        endpoint = urlparse(value)
        port = endpoint.port
    except ValueError:
        return False
    return (
        endpoint.scheme == "https"
        and (endpoint.hostname or "").endswith(".services.ai.azure.com")
        and not endpoint.username
        and not endpoint.password
        and port in (None, 443)
        and not endpoint.params
        and not endpoint.query
        and not endpoint.fragment
        and re.fullmatch(r"/api/projects/[A-Za-z0-9_-]+", endpoint.path) is not None
    )


def validate_ai_gateway_openai_base_url(value: str) -> str:
    """Validate and normalize an HTTPS APIM AI Gateway OpenAI v1 base URL."""
    if not isinstance(value, str) or not value or len(value) > AI_GATEWAY_MAX_URL_LENGTH:
        raise ValueError(
            f"AI_GATEWAY_OPENAI_BASE_URL must be a non-empty HTTPS URL (at most {AI_GATEWAY_MAX_URL_LENGTH} characters)"
        )
    if (
        any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in value)
        or "\\" in value
        or "?" in value
        or "#" in value
        or ";" in value
    ):
        raise ValueError(
            "AI_GATEWAY_OPENAI_BASE_URL must be a clean HTTPS base URL without whitespace, "
            "control characters, backslashes, queries, or fragments"
        )
    if not value.startswith("https://"):
        raise ValueError("AI_GATEWAY_OPENAI_BASE_URL must use the https:// scheme")
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError as problem:
        raise ValueError("AI_GATEWAY_OPENAI_BASE_URL must contain a valid port between 1 and 65535") from problem
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not hostname
        or len(hostname) > 253
        or not HOSTNAME_PATTERN.fullmatch(hostname)
        or parsed.username
        or parsed.password
        or "@" in parsed.netloc
        or (":" in parsed.netloc and port is None)
        or (port is not None and not 1 <= port <= 65535)
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("AI_GATEWAY_OPENAI_BASE_URL must be an HTTPS URL with a valid hostname and no embedded credentials")
    path = parsed.path.rstrip("/")
    if (
        not path
        or "//" in path
        or not SAFE_URI_PATH_PATTERN.fullmatch(path)
        or any(segment in (".", "..") for segment in path.split("/"))
    ):
        raise ValueError(
            "AI_GATEWAY_OPENAI_BASE_URL must include a non-empty OpenAI v1 base path "
            "(for example https://<apim>.azure-api.net/ai-gateway/openai/v1)"
        )
    if path.lower().endswith("/responses"):
        raise ValueError(
            "AI_GATEWAY_OPENAI_BASE_URL must be the OpenAI v1 base URL without a trailing /responses path "
            "(for example https://<apim>.azure-api.net/ai-gateway/openai/v1)"
        )
    authority = f"{hostname}:{port}" if port is not None else hostname
    return f"https://{authority}{path}"


def validate_token_scope(scope: str, *, setting_name: str = "AI_GATEWAY_TOKEN_SCOPE") -> str:
    """Validate a single-line Microsoft Entra v2 `.default` token scope."""
    if not isinstance(scope, str) or not scope or len(scope) > TOKEN_SCOPE_MAX_LENGTH:
        raise ValueError(f"{setting_name} must be a non-empty Entra .default token scope")
    if (
        any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in scope)
        or "\\" in scope
        or "?" in scope
        or "#" in scope
        or ";" in scope
        or "@" in scope
    ):
        raise ValueError(f"{setting_name} must be a single-line Entra .default scope without whitespace or query characters")
    if not scope.startswith(("https://", "api://")):
        raise ValueError(f"{setting_name} must start with https:// or api:// and end with /.default")
    parsed = urlparse(scope)
    try:
        port = parsed.port
    except ValueError as problem:
        raise ValueError(f"{setting_name} must contain a valid port") from problem
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme not in ("https", "api")
        or not hostname
        or len(hostname) > 253
        or not HOSTNAME_PATTERN.fullmatch(hostname)
        or parsed.username
        or parsed.password
        or (":" in parsed.netloc and port is None)
        or (parsed.scheme == "api" and port is not None)
        or (port is not None and not 1 <= port <= 65535)
        or parsed.params
        or parsed.query
        or parsed.fragment
        or not parsed.path.endswith("/.default")
        or "//" in parsed.path
        or not SAFE_SCOPE_PATH_PATTERN.fullmatch(parsed.path)
        or any(segment in (".", "..") for segment in parsed.path.split("/")[:-1])
    ):
        raise ValueError(
            f"{setting_name} must be a valid Entra v2 .default scope "
            "(for example api://<app-id>/.default or https://<host>/.default)"
        )
    return scope


def _build_async_bearer_token_provider(credential, scope: str):
    validated_scope = validate_token_scope(scope or AI_GATEWAY_DEFAULT_SCOPE)
    if credential is None:
        raise ValueError("An Azure credential is required for APIM AI Gateway authentication")

    async def _get_bearer_token() -> str:
        get_token = getattr(credential, "get_token", None)
        if not callable(get_token):
            raise ValueError("Azure credential must expose get_token(scope)")
        if inspect.iscoroutinefunction(get_token):
            token = await get_token(validated_scope)
        else:
            token = await asyncio.to_thread(get_token, validated_scope)
            if inspect.isawaitable(token):
                token = await token
        value = getattr(token, "token", None)
        if not isinstance(value, str) or not value:
            raise ValueError("Unable to acquire Entra bearer token for APIM AI Gateway")
        return value

    return _get_bearer_token


def agent_settings(default_name: str, default_instructions: str, environ: Mapping[str, str] | None = None) -> AgentSettings:
    """Read the settings every hosted agent needs, before any credential is opened."""
    environ = os.environ if environ is None else environ
    endpoint = (environ.get("FOUNDRY_PROJECT_ENDPOINT") or "").strip()
    model = (environ.get("FOUNDRY_MODEL_NAME") or "").strip()
    if not endpoint or not model:
        raise RuntimeError("FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL_NAME must both be set")
    if not _valid_project_endpoint(endpoint):
        raise ValueError(
            "FOUNDRY_PROJECT_ENDPOINT must be an HTTPS Microsoft Foundry project URL "
            "(https://<resource>.services.ai.azure.com/api/projects/<project>)"
        )
    if not MODEL.fullmatch(model):
        raise ValueError("FOUNDRY_MODEL_NAME must be a valid Foundry model deployment name")
    raw_name = environ.get("AGENT_NAME")
    name = raw_name.strip() if raw_name and raw_name.strip() else default_name
    raw_instructions = environ.get("AGENT_INSTRUCTIONS")
    instructions = raw_instructions if raw_instructions and raw_instructions.strip() else default_instructions
    if "\x00" in name or "\x00" in instructions:
        raise ValueError("AGENT_NAME and AGENT_INSTRUCTIONS must not contain NUL bytes")
    raw_gateway_url = environ.get("AI_GATEWAY_OPENAI_BASE_URL", "")
    if raw_gateway_url is None:
        raw_gateway_url = ""
    if not isinstance(raw_gateway_url, str):
        raise ValueError("AI_GATEWAY_OPENAI_BASE_URL must be a string")
    gateway_url = validate_ai_gateway_openai_base_url(raw_gateway_url.strip()) if raw_gateway_url.strip() else ""
    raw_gateway_scope = environ.get("AI_GATEWAY_TOKEN_SCOPE", "")
    if raw_gateway_scope is None:
        raw_gateway_scope = ""
    if not isinstance(raw_gateway_scope, str):
        raise ValueError("AI_GATEWAY_TOKEN_SCOPE must be a string")
    gateway_scope = validate_token_scope(raw_gateway_scope.strip()) if raw_gateway_scope.strip() else ""
    if gateway_scope and not gateway_url:
        raise ValueError("AI_GATEWAY_TOKEN_SCOPE requires AI_GATEWAY_OPENAI_BASE_URL")
    return AgentSettings(
        endpoint=endpoint,
        model=model,
        name=name,
        instructions=instructions,
        store_responses=environ.get("AGENT_STORE_RESPONSES", "false").strip().lower() == "true",
        ai_gateway_openai_base_url=gateway_url,
        ai_gateway_token_scope=gateway_scope or (AI_GATEWAY_DEFAULT_SCOPE if gateway_url else ""),
    )


def load_optimization_config():
    """Return the active Foundry Agent Optimizer candidate, or None when no run is active.

    The optimizer starts temporary agent versions with OPTIMIZATION_CONFIG or
    OPTIMIZATION_CANDIDATE_ID set. Anything else, including a missing package or the
    baseline folder beside main.py, leaves the agent exactly as deployed.
    """
    try:
        from azure.ai.agentserver.optimization import load_config
    except ImportError:
        return None
    config = load_config()
    source = getattr(config, "source", "") or ""
    return config if source.startswith(("env:", "api:")) else None


def apply_optimization(settings: AgentSettings, config) -> AgentSettings:
    """Overlay a candidate's instructions and model on the settings; no candidate changes nothing."""
    if config is None:
        return settings
    candidate_instructions = config.compose_instructions()
    instructions = (
        candidate_instructions
        if isinstance(candidate_instructions, str)
        and candidate_instructions.strip()
        and "\x00" not in candidate_instructions
        else settings.instructions
    )
    candidate_model = getattr(config, "model", None)
    model = (
        candidate_model.strip()
        if isinstance(candidate_model, str) and MODEL.fullmatch(candidate_model.strip())
        else settings.model
    )
    return settings._replace(instructions=instructions, model=model)


def build_agent(credential, settings: AgentSettings, *, middleware=(), tools=()) -> Agent:
    """Build the agent. Middleware and tools are passed on only when there are some."""
    client_options = {"middleware": list(middleware)} if middleware else {}
    agent_options = {"tools": tools} if tools else {}
    if settings.ai_gateway_openai_base_url:
        from agent_framework.openai import OpenAIChatClient

        client = OpenAIChatClient(
            model=settings.model,
            base_url=validate_ai_gateway_openai_base_url(settings.ai_gateway_openai_base_url),
            api_key=_build_async_bearer_token_provider(
                credential,
                settings.ai_gateway_token_scope or AI_GATEWAY_DEFAULT_SCOPE,
            ),
            **client_options,
        )
    else:
        client = FoundryChatClient(
            project_endpoint=settings.endpoint,
            model=settings.model,
            credential=credential,
            allow_preview=True,
            **client_options,
        )
    return Agent(
        client=client,
        name=settings.name,
        instructions=settings.instructions,
        default_options={"store": settings.store_responses},
        **agent_options,
    )


async def serve(agent: Agent) -> None:
    await ResponsesHostServer(agent).run_async()
