from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HOSTED_AGENTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HOSTED_AGENTS_DIR.parent
WORKBENCH_DIR = REPO_ROOT / "workbench"
AGENTS_CATALOG_PATH = WORKBENCH_DIR / "agents.json"
TEMPLATES_DIR = WORKBENCH_DIR / "agent_templates" / "agents"
RUNTIME_DIR = WORKBENCH_DIR / "agent_runtime"

for import_path in (str(HOSTED_AGENTS_DIR), str(WORKBENCH_DIR)):
    if import_path not in sys.path:
        sys.path.insert(0, import_path)

from agent_package import runtime_package  # noqa: E402
from agent_runtime.main import demo_policy  # noqa: E402
from agent_runtime.mcp_client import (  # noqa: E402
    DEFAULT_SEARCH_INDEX,
    can_access_restricted_knowledge,
    validate_ai_gateway_openai_base_url,
    validate_mcp_server_url,
    validate_search_endpoint,
    validate_search_index,
    validate_token_scope,
)
from deployment import (  # noqa: E402
    DEFAULT_IDLE_TIMEOUT_MINUTES,
    MAX_IDLE_TIMEOUT_MINUTES,
    MIN_IDLE_TIMEOUT_MINUTES,
    AgentProfile,
    _env_nonempty,
    deploy,
    idle_timeout_minutes,
    normalize_web_search_domains,
    positive_number,
    validate_deploy_args,
)

DEFAULT_KNOWLEDGE_SEARCH_INDEX = DEFAULT_SEARCH_INDEX
WEB_SEARCH_ALLOWED_TEMPLATE_IDS = frozenset({"document-intake"})


def _env_bool(name: str) -> bool:
    raw = (_env_nonempty(name) or "").lower()
    return raw in {"1", "true", "yes", "on"}


def load_flagship_catalog(
    catalog_path: Path = AGENTS_CATALOG_PATH,
    templates_dir: Path = TEMPLATES_DIR,
) -> list[dict[str, str]]:
    entries = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{catalog_path} must contain a nonempty list of flagship agents")
    catalog: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for entry in entries:
        agent_id = entry["id"]
        agent_name = entry["agent"]
        if agent_id in seen_ids:
            raise ValueError(f"Duplicate flagship agent id in {catalog_path}: {agent_id}")
        seen_ids.add(agent_id)
        template_path = templates_dir / f"{agent_id}.json"
        template_doc = json.loads(template_path.read_text(encoding="utf-8"))
        template = template_doc["template"]
        agent_kind = entry.get("agent_kind") or ("hosted" if template.get("tools") else "prompt")
        catalog.append(
            {
                "id": agent_id,
                "agent": agent_name,
                "agent_kind": agent_kind,
                "label": template["label"],
                "instructions": template["instructions"],
                "sample_input": template.get("sample_input", ""),
            }
        )
    return catalog


def resolve_flagship_entries(
    requested: list[str],
    catalog: list[dict[str, str]],
) -> list[dict[str, str]]:
    if not requested:
        raise ValueError("Specify --all or one or more --agent flagship IDs.")
    by_id = {entry["id"]: entry for entry in catalog}
    by_name = {entry["agent"]: entry for entry in catalog}
    resolved: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in requested:
        key = item.strip()
        if key in ("all", "flagship"):
            for entry in catalog:
                if entry["id"] not in seen:
                    seen.add(entry["id"])
                    resolved.append(entry)
            continue
        match = by_id.get(key) or by_name.get(key)
        if match is None:
            valid = ", ".join(entry["id"] for entry in catalog)
            raise ValueError(f"Unknown flagship agent '{key}'. Choose from: {valid}, all")
        if match["id"] not in seen:
            seen.add(match["id"])
            resolved.append(match)
    return resolved


def build_runtime_integration_env(
    *,
    template_id: str | None = None,
    knowledge_search_endpoint: str | None = None,
    knowledge_search_index: str | None = None,
    knowledge_search_restricted_index: str | None = None,
    mcp_server_url: str | None = None,
    mcp_token_scope: str | None = None,
    ai_gateway_openai_url: str | None = None,
    ai_gateway_token_scope: str | None = None,
) -> tuple[tuple[str, str], ...]:
    """Validate optional Search, MCP, and APIM AI Gateway env vars for hosted flagship runtimes."""
    env_vars: list[tuple[str, str]] = []

    raw_search_endpoint = (knowledge_search_endpoint or "").strip()
    raw_search_index = (knowledge_search_index or "").strip()
    raw_restricted_index = (knowledge_search_restricted_index or "").strip()
    if raw_search_endpoint:
        validated_endpoint = validate_search_endpoint(raw_search_endpoint)
        validated_index = validate_search_index(raw_search_index or DEFAULT_KNOWLEDGE_SEARCH_INDEX)
        env_vars.append(("KNOWLEDGE_SEARCH_ENDPOINT", validated_endpoint))
        env_vars.append(("KNOWLEDGE_SEARCH_INDEX", validated_index))
        if raw_restricted_index:
            validated_restricted = validate_search_index(
                raw_restricted_index,
                setting_name="KNOWLEDGE_SEARCH_RESTRICTED_INDEX",
            )
            if validated_restricted == validated_index:
                raise ValueError(
                    "--knowledge-search-restricted-index must differ from --knowledge-search-index"
                )
            if template_id is None or can_access_restricted_knowledge(template_id):
                env_vars.append(("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", validated_restricted))
    elif raw_search_index:
        raise ValueError(
            "--knowledge-search-index (KNOWLEDGE_SEARCH_INDEX) requires "
            "--knowledge-search-endpoint (KNOWLEDGE_SEARCH_ENDPOINT)"
        )
    elif raw_restricted_index:
        raise ValueError(
            "--knowledge-search-restricted-index (KNOWLEDGE_SEARCH_RESTRICTED_INDEX) requires "
            "--knowledge-search-endpoint (KNOWLEDGE_SEARCH_ENDPOINT)"
        )

    raw_mcp_url = (mcp_server_url or "").strip()
    raw_mcp_scope = (mcp_token_scope or "").strip()
    if raw_mcp_url:
        validated_mcp_url = validate_mcp_server_url(raw_mcp_url)
        env_vars.append(("WORKBENCH_MCP_SERVER_URL", validated_mcp_url))
        if raw_mcp_scope:
            validated_mcp_scope = validate_token_scope(
                raw_mcp_scope,
                setting_name="WORKBENCH_MCP_TOKEN_SCOPE",
            )
            env_vars.append(("WORKBENCH_MCP_TOKEN_SCOPE", validated_mcp_scope))
    elif raw_mcp_scope:
        raise ValueError(
            "--mcp-token-scope (WORKBENCH_MCP_TOKEN_SCOPE) requires "
            "--mcp-server-url (WORKBENCH_MCP_SERVER_URL)"
        )

    raw_gateway_url = (ai_gateway_openai_url or "").strip()
    raw_gateway_scope = (ai_gateway_token_scope or "").strip()
    if raw_gateway_url:
        validated_gateway_url = validate_ai_gateway_openai_base_url(raw_gateway_url)
        env_vars.append(("AI_GATEWAY_OPENAI_BASE_URL", validated_gateway_url))
        if raw_gateway_scope:
            validated_gateway_scope = validate_token_scope(
                raw_gateway_scope,
                setting_name="AI_GATEWAY_TOKEN_SCOPE",
            )
            env_vars.append(("AI_GATEWAY_TOKEN_SCOPE", validated_gateway_scope))
    elif raw_gateway_scope:
        raise ValueError(
            "--ai-gateway-token-scope (AI_GATEWAY_TOKEN_SCOPE) requires "
            "--ai-gateway-openai-url (AI_GATEWAY_OPENAI_BASE_URL)"
        )

    return tuple(env_vars)


def build_flagship_profile(
    entry: dict[str, str],
    *,
    runtime_dir: Path = RUNTIME_DIR,
    include_encrypted_reasoning: bool = False,
    knowledge_search_endpoint: str | None = None,
    knowledge_search_index: str | None = None,
    knowledge_search_restricted_index: str | None = None,
    mcp_server_url: str | None = None,
    mcp_token_scope: str | None = None,
    ai_gateway_openai_url: str | None = None,
    ai_gateway_token_scope: str | None = None,
    web_search_enabled: bool = False,
    web_search_allowed_domains: tuple[str, ...] = (),
) -> AgentProfile:
    integration_env = build_runtime_integration_env(
        template_id=entry["id"],
        knowledge_search_endpoint=knowledge_search_endpoint,
        knowledge_search_index=knowledge_search_index,
        knowledge_search_restricted_index=knowledge_search_restricted_index,
        mcp_server_url=mcp_server_url,
        mcp_token_scope=mcp_token_scope,
        ai_gateway_openai_url=ai_gateway_openai_url,
        ai_gateway_token_scope=ai_gateway_token_scope,
    )
    agent_kind = entry.get("agent_kind", "hosted")
    if agent_kind == "prompt":
        enable_web_search = bool(web_search_enabled) and entry["id"] in WEB_SEARCH_ALLOWED_TEMPLATE_IDS
        allowed_domains = (
            normalize_web_search_domains(web_search_allowed_domains) if enable_web_search else ()
        )
        return AgentProfile(
            source_directory=runtime_dir,
            name=entry["agent"],
            description=f"Flagship Lab prompt agent: {entry['label']} ({entry['id']})",
            instructions=demo_policy(entry["id"]) + entry["instructions"],
            smoke_test_prompt=entry.get("sample_input", ""),
            agent_kind="prompt",
            web_search_enabled=enable_web_search,
            web_search_allowed_domains=allowed_domains,
        )
    package_bytes, _ = runtime_package(runtime_dir)
    return AgentProfile(
        source_directory=runtime_dir,
        name=entry["agent"],
        description=f"Flagship Lab agent: {entry['label']} ({entry['id']})",
        instructions=entry["instructions"],
        smoke_test_prompt=entry.get("sample_input", ""),
        environment_variables=(
            ("DEMO_TEMPLATE_ID", entry["id"]),
            ("AGENT_INCLUDE_ENCRYPTED_REASONING", str(include_encrypted_reasoning).lower()),
            *integration_env,
        ),
        code_archive=package_bytes,
        agent_kind="hosted",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_endpoint = _env_nonempty("FOUNDRY_PROJECT_ENDPOINT")
    default_model = _env_nonempty("FOUNDRY_MODEL_NAME")
    default_search_endpoint = _env_nonempty("KNOWLEDGE_SEARCH_ENDPOINT")
    default_search_index = _env_nonempty("KNOWLEDGE_SEARCH_INDEX")
    default_restricted_index = _env_nonempty("KNOWLEDGE_SEARCH_RESTRICTED_INDEX")
    default_mcp_server_url = _env_nonempty("WORKBENCH_MCP_SERVER_URL")
    default_mcp_token_scope = _env_nonempty("WORKBENCH_MCP_TOKEN_SCOPE")
    default_ai_gateway_url = _env_nonempty("AI_GATEWAY_OPENAI_BASE_URL")
    default_ai_gateway_scope = _env_nonempty("AI_GATEWAY_TOKEN_SCOPE")
    default_web_search = _env_bool("DOCUMENT_ASSISTANT_WEB_SEARCH_ENABLED")
    default_web_search_domains = _env_nonempty("DOCUMENT_ASSISTANT_WEB_SEARCH_ALLOWED_DOMAINS")

    parser = argparse.ArgumentParser(
        description=(
            "Package and publish the Lab's flagship hosted and prompt agents from "
            "workbench/agents.json and workbench/agent_templates/agents/."
        ),
        allow_abbrev=False,
    )
    parser.add_argument(
        "--endpoint",
        default=default_endpoint,
        required=default_endpoint is None,
        help="Foundry project endpoint (or FOUNDRY_PROJECT_ENDPOINT).",
    )
    parser.add_argument(
        "--model",
        default=default_model,
        required=default_model is None,
        help="Foundry model deployment name (or FOUNDRY_MODEL_NAME).",
    )
    parser.add_argument(
        "--agent",
        action="append",
        default=[],
        help="Flagship ID (for example customer-support-escalation) or Foundry agent name. Repeat for multiple.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Publish all flagship agents listed in workbench/agents.json.",
    )
    parser.add_argument("--cpu", type=positive_number, default="0.5")
    parser.add_argument("--memory", default="1Gi")
    parser.add_argument("--runtime", default="python_3_14")
    parser.add_argument(
        "--idle-timeout-minutes",
        type=idle_timeout_minutes,
        default=DEFAULT_IDLE_TIMEOUT_MINUTES,
        help=(
            f"Minutes a hosted session stays allocated with no requests, from {MIN_IDLE_TIMEOUT_MINUTES} to "
            f"{MAX_IDLE_TIMEOUT_MINUTES} (default {DEFAULT_IDLE_TIMEOUT_MINUTES}; the service default is 15). "
            "Longer means fewer cold starts but more idle time billed. Hosted agents only."
        ),
    )
    parser.add_argument(
        "--memory-snapshot",
        dest="enable_memory_snapshot",
        action="store_true",
        help="Preview: restore new sessions of hosted agents from a warmed-up snapshot instead of a cold start.",
    )
    parser.add_argument(
        "--skip-smoke-test",
        action="store_true",
        help="Skip the post-promotion smoke prompt (reduces billable model tokens).",
    )
    parser.add_argument(
        "--include-encrypted-reasoning",
        action="store_true",
        help="Enable encrypted reasoning retention on tool-calling flagship runtimes.",
    )
    parser.add_argument(
        "--knowledge-search-endpoint",
        default=default_search_endpoint,
        help=(
            "Optional Azure AI Search base URL (https://<service>.search.windows.net; "
            "or KNOWLEDGE_SEARCH_ENDPOINT) injected into hosted flagship runtimes."
        ),
    )
    parser.add_argument(
        "--knowledge-search-index",
        default=default_search_index,
        help=(
            "Optional Azure AI Search index name (or KNOWLEDGE_SEARCH_INDEX; defaults to "
            "'policy-guidance' when --knowledge-search-endpoint is set)."
        ),
    )
    parser.add_argument(
        "--knowledge-search-restricted-index",
        default=default_restricted_index,
        help=(
            "Optional Tier 2 Restricted Azure AI Search index name (or KNOWLEDGE_SEARCH_RESTRICTED_INDEX), "
            "injected ONLY into finance-contract-control (requires --knowledge-search-endpoint)."
        ),
    )
    parser.add_argument(
        "--mcp-server-url",
        default=default_mcp_server_url,
        help=(
            "Optional private MCP Streamable-HTTP URL (or WORKBENCH_MCP_SERVER_URL) "
            "injected into hosted flagship runtimes."
        ),
    )
    parser.add_argument(
        "--mcp-token-scope",
        default=default_mcp_token_scope,
        help=(
            "Optional Entra v2 .default token scope for MCP bearer auth "
            "(or WORKBENCH_MCP_TOKEN_SCOPE; requires --mcp-server-url)."
        ),
    )
    parser.add_argument(
        "--ai-gateway-openai-url",
        default=default_ai_gateway_url,
        help=(
            "Optional APIM AI Gateway OpenAI v1 base URL "
            "(https://<apim>.azure-api.net/ai-gateway/openai/v1; or AI_GATEWAY_OPENAI_BASE_URL) "
            "injected into hosted flagship runtimes."
        ),
    )
    parser.add_argument(
        "--ai-gateway-token-scope",
        default=default_ai_gateway_scope,
        help=(
            "Optional Entra v2 .default token scope for APIM AI Gateway bearer auth "
            "(or AI_GATEWAY_TOKEN_SCOPE; requires --ai-gateway-openai-url)."
        ),
    )
    parser.add_argument(
        "--web-search",
        action=argparse.BooleanOptionalAction,
        default=default_web_search,
        help=(
            "Enable GA Foundry WebSearchTool strictly on Document Assistant (document-intake-prompt-agent; "
            "or DOCUMENT_ASSISTANT_WEB_SEARCH_ENABLED). Never applied to hosted private-data agents."
        ),
    )
    parser.add_argument(
        "--web-search-allowed-domains",
        default=default_web_search_domains,
        help=(
            "Optional comma-separated public domain allowlist for Document Assistant Web Search "
            "(or DOCUMENT_ASSISTANT_WEB_SEARCH_ALLOWED_DOMAINS; requires --web-search)."
        ),
    )
    parser.add_argument("--poll-seconds", type=int, default=10)
    parser.add_argument("--max-polls", type=int, default=60)

    args = parser.parse_args(argv)
    args.endpoint = args.endpoint.strip()
    args.model = args.model.strip()
    args.runtime = args.runtime.strip()
    if args.all:
        args.agent = ["all"]
    if not args.agent:
        parser.error("specify --all or at least one --agent flagship ID")
    try:
        validated = dict(
            build_runtime_integration_env(
                knowledge_search_endpoint=args.knowledge_search_endpoint,
                knowledge_search_index=args.knowledge_search_index,
                knowledge_search_restricted_index=args.knowledge_search_restricted_index,
                mcp_server_url=args.mcp_server_url,
                mcp_token_scope=args.mcp_token_scope,
                ai_gateway_openai_url=args.ai_gateway_openai_url,
                ai_gateway_token_scope=args.ai_gateway_token_scope,
            )
        )
        normalized_domains = normalize_web_search_domains(args.web_search_allowed_domains)
        if normalized_domains and not args.web_search:
            raise ValueError(
                "--web-search-allowed-domains (DOCUMENT_ASSISTANT_WEB_SEARCH_ALLOWED_DOMAINS) "
                "requires --web-search (DOCUMENT_ASSISTANT_WEB_SEARCH_ENABLED)"
            )
    except ValueError as error:
        parser.error(str(error))
    args.knowledge_search_endpoint = validated.get("KNOWLEDGE_SEARCH_ENDPOINT")
    args.knowledge_search_index = validated.get("KNOWLEDGE_SEARCH_INDEX")
    args.knowledge_search_restricted_index = validated.get("KNOWLEDGE_SEARCH_RESTRICTED_INDEX")
    args.mcp_server_url = validated.get("WORKBENCH_MCP_SERVER_URL")
    args.mcp_token_scope = validated.get("WORKBENCH_MCP_TOKEN_SCOPE")
    args.ai_gateway_openai_url = validated.get("AI_GATEWAY_OPENAI_BASE_URL")
    args.ai_gateway_token_scope = validated.get("AI_GATEWAY_TOKEN_SCOPE")
    args.web_search_allowed_domains = normalized_domains
    return args


def build_deploy_namespace(args: argparse.Namespace, profile: AgentProfile) -> argparse.Namespace:
    deploy_args = argparse.Namespace(
        endpoint=args.endpoint,
        model=args.model,
        agent_name=profile.name,
        cpu=args.cpu,
        memory=args.memory,
        runtime=args.runtime,
        idle_timeout_minutes=args.idle_timeout_minutes,
        enable_memory_snapshot=args.enable_memory_snapshot,
        instructions=profile.instructions,
        smoke_test_prompt="" if args.skip_smoke_test else profile.smoke_test_prompt,
        poll_seconds=args.poll_seconds,
        max_polls=args.max_polls,
    )
    validate_deploy_args(deploy_args)
    return deploy_args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    catalog = load_flagship_catalog()
    try:
        targets = resolve_flagship_entries(args.agent, catalog)
        planned = []
        for entry in targets:
            profile = build_flagship_profile(
                entry,
                include_encrypted_reasoning=args.include_encrypted_reasoning,
                knowledge_search_endpoint=args.knowledge_search_endpoint,
                knowledge_search_index=args.knowledge_search_index,
                knowledge_search_restricted_index=args.knowledge_search_restricted_index,
                mcp_server_url=args.mcp_server_url,
                mcp_token_scope=args.mcp_token_scope,
                ai_gateway_openai_url=args.ai_gateway_openai_url,
                ai_gateway_token_scope=args.ai_gateway_token_scope,
                web_search_enabled=args.web_search,
                web_search_allowed_domains=args.web_search_allowed_domains,
            )
            deploy_args = build_deploy_namespace(args, profile)
            planned.append((entry, profile, deploy_args))
    except ValueError as error:
        raise SystemExit(str(error)) from error

    for entry, profile, deploy_args in planned:
        grounding_note = ""
        if profile.agent_kind == "prompt":
            if profile.web_search_enabled:
                domains_label = (
                    f", allowed_domains={','.join(profile.web_search_allowed_domains)}"
                    if profile.web_search_allowed_domains
                    else ", unrestricted public web"
                )
                grounding_note = f", public_web_search=enabled{domains_label}"
            else:
                grounding_note = ", public_web_search=disabled"
        print(
            f"Publishing flagship agent {entry['id']} -> {profile.name} "
            f"(kind: {profile.agent_kind}, model: {deploy_args.model}{grounding_note})"
        )
        deploy(profile, deploy_args)


if __name__ == "__main__":
    main()
