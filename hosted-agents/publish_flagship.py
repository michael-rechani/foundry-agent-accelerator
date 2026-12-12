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
from deployment import (  # noqa: E402
    AgentProfile,
    _env_nonempty,
    deploy,
    positive_number,
    validate_deploy_args,
)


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


def build_flagship_profile(
    entry: dict[str, str],
    *,
    runtime_dir: Path = RUNTIME_DIR,
    include_encrypted_reasoning: bool = False,
) -> AgentProfile:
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
        ),
        code_archive=package_bytes,
        agent_kind="hosted",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_endpoint = _env_nonempty("FOUNDRY_PROJECT_ENDPOINT")
    default_model = _env_nonempty("FOUNDRY_MODEL_NAME")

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
    except ValueError as error:
        raise SystemExit(str(error)) from error

    for entry in targets:
        profile = build_flagship_profile(
            entry,
            include_encrypted_reasoning=args.include_encrypted_reasoning,
        )
        deploy_args = build_deploy_namespace(args, profile)
        print(f"Publishing flagship agent {entry['id']} -> {profile.name} (model: {deploy_args.model})")
        deploy(profile, deploy_args)


if __name__ == "__main__":
    main()
