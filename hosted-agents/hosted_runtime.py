"""Shared start-up helpers for Microsoft Foundry hosted agents.

A hosted agent is uploaded as a standalone zip. Agents that import this helper
ship it beside main.py. The basic-responses sample keeps its own start-up on
purpose so that it stays one self-contained file to read.
"""

import os
import re
from collections.abc import Mapping
from typing import NamedTuple
from urllib.parse import urlparse

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer

MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


class AgentSettings(NamedTuple):
    endpoint: str
    model: str
    name: str
    instructions: str
    store_responses: bool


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
    return AgentSettings(
        endpoint=endpoint,
        model=model,
        name=name,
        instructions=instructions,
        store_responses=environ.get("AGENT_STORE_RESPONSES", "false").strip().lower() == "true",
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
    return Agent(
        client=FoundryChatClient(
            project_endpoint=settings.endpoint,
            model=settings.model,
            credential=credential,
            allow_preview=True,
            **client_options,
        ),
        name=settings.name,
        instructions=settings.instructions,
        default_options={"store": settings.store_responses},
        **agent_options,
    )


async def serve(agent: Agent) -> None:
    await ResponsesHostServer(agent).run_async()
