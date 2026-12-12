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
    validate_ai_gateway_openai_base_url,
    validate_mcp_server_url,
    validate_search_endpoint,
    validate_search_index,
    validate_token_scope,
)
from deployment import (  # noqa: E402
    AgentProfile,
    _env_nonempty,
    deploy,
    positive_number,
    validate_deploy_args,
)

DEFAULT_KNOWLEDGE_SEARCH_INDEX = "policy-guidance"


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
    knowledge_search_endpoint: str | None = None,
    knowledge_search_index: str | None = None,
    mcp_server_url: str | None = None,
    mcp_token_scope: str | None = None,
    ai_gateway_openai_url: str | None = None,
    ai_gateway_token_scope: str | None = None,
) -> tuple[tuple[str, str], ...]:
    """Validate optional Search, MCP, and APIM AI Gateway env vars for hosted flagship runtimes."""
    env_vars: list[tuple[str, str]] = []

    raw_search_endpoint = (knowledge_search_endpoint or "").strip()
    raw_search_index = (knowledge_search_index or "").strip()
    if raw_search_endpoint:
        validated_endpoint = validate_search_endpoint(raw_search_endpoint)
        validated_index = validate_search_index(raw_search_index or DEFAULT_KNOWLEDGE_SEARCH_INDEX)
        env_vars.append(("KNOWLEDGE_SEARCH_ENDPOINT", validated_endpoint))
        env_vars.append(("KNOWLEDGE_SEARCH_INDEX", validated_index))
    elif raw_search_index:
        raise ValueError(
            "--knowledge-search-index (KNOWLEDGE_SEARCH_INDEX) requires "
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
    mcp_server_url: str | None = None,
    mcp_token_scope: str | None = None,
    ai_gateway_openai_url: str | None = None,
    ai_gateway_token_scope: str | None = None,
) -> AgentProfile:
    integration_env = build_runtime_integration_env(
        knowledge_search_endpoint=knowledge_search_endpoint,
        knowledge_search_index=knowledge_search_index,
        mcp_server_url=mcp_server_url,
        mcp_token_scope=mcp_token_scope,
        ai_gateway_openai_url=ai_gateway_openai_url,
        ai_gateway_token_scope=ai_gateway_token_scope,
    )
    agent_kind = entry.get("agent_kind", "hosted")
    if agent_kind == "prompt":
        return AgentProfile(
            source_directory=runtime_dir,
            name=entry["agent"],
            description=f"Flagship Lab prompt agent: {entry['label']} ({entry['id']})",
            instructions=demo_policy(entry["id"]) + entry["instructions"],
            smoke_test_prompt=entry.get("sample_input", ""),
            agent_kind="prompt",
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
    default_mcp_server_url = _env_nonempty("WORKBENCH_MCP_SERVER_URL")
    default_mcp_token_scope = _env_nonempty("WORKBENCH_MCP_TOKEN_SCOPE")
    default_ai_gateway_url = _env_nonempty("AI_GATEWAY_OPENAI_BASE_URL")
    default_ai_gateway_scope = _env_nonempty("AI_GATEWAY_TOKEN_SCOPE")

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
                mcp_server_url=args.mcp_server_url,
                mcp_token_scope=args.mcp_token_scope,
                ai_gateway_openai_url=args.ai_gateway_openai_url,
                ai_gateway_token_scope=args.ai_gateway_token_scope,
            )
        )
    except ValueError as error:
        parser.error(str(error))
    args.knowledge_search_endpoint = validated.get("KNOWLEDGE_SEARCH_ENDPOINT")
    args.knowledge_search_index = validated.get("KNOWLEDGE_SEARCH_INDEX")
    args.mcp_server_url = validated.get("WORKBENCH_MCP_SERVER_URL")
    args.mcp_token_scope = validated.get("WORKBENCH_MCP_TOKEN_SCOPE")
    args.ai_gateway_openai_url = validated.get("AI_GATEWAY_OPENAI_BASE_URL")
    args.ai_gateway_token_scope = validated.get("AI_GATEWAY_TOKEN_SCOPE")
    return args


def build_deploy_namespace(args: argparse.Namespace, profile: AgentProfile) -> argparse.Namespace:
    deploy_args = argparse.Namespace(
        endpoint=args.endpoint,
        model=args.model,
        agent_name=profile.name,
        cpu=args.cpu,
        memory=args.memory,
        runtime=args.runtime,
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
                mcp_server_url=args.mcp_server_url,
                mcp_token_scope=args.mcp_token_scope,
                ai_gateway_openai_url=args.ai_gateway_openai_url,
                ai_gateway_token_scope=args.ai_gateway_token_scope,
            )
            deploy_args = build_deploy_namespace(args, profile)
            planned.append((entry, profile, deploy_args))
    except ValueError as error:
        raise SystemExit(str(error)) from error

    for entry, profile, deploy_args in planned:
        print(f"Publishing flagship agent {entry['id']} -> {profile.name} (model: {deploy_args.model})")
        deploy(profile, deploy_args)


if __name__ == "__main__":
    main()
