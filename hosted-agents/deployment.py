from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import tempfile
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if TYPE_CHECKING:
    from azure.ai.projects import AIProjectClient

SOURCE_FILES = ("main.py", "requirements.txt")
OPTIONAL_SOURCE_FILES = ("instructions.md", "configuration.py")
MAX_FILE_BYTES = 256 * 1024
MAX_TEXT_BYTES = 32768
SUPPORTED_ALLOCATIONS = {"0.5": "1Gi", "1": "2Gi", "2": "4Gi"}
# Session idle timeout on the agent version. The service allows 2-240 minutes and defaults to 15.
DEFAULT_IDLE_TIMEOUT_MINUTES = 30
MIN_IDLE_TIMEOUT_MINUTES = 2
MAX_IDLE_TIMEOUT_MINUTES = 240
IDLE_TIMEOUT_MESSAGE = (
    f"idle timeout must be a whole number of minutes from {MIN_IDLE_TIMEOUT_MINUTES} to {MAX_IDLE_TIMEOUT_MINUTES}"
)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
RUNTIME = re.compile(r"[a-z][a-z0-9_]{0,63}")
TERMINAL_FAILURE_STATUSES = frozenset({"failed", "canceled", "cancelled", "deleted"})
AGENT_KINDS = frozenset({"hosted", "prompt"})
WEB_SEARCH_CONTEXT_SIZES = frozenset({"low", "medium", "high"})
WEB_SEARCH_DOMAIN_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
MAX_WEB_SEARCH_ALLOWED_DOMAINS = 20
# Prebuilt hosted-agent samples under hosted-agents/ (folders with main.py).
PREBUILT_AGENTS = {
    "basic-responses-agent": False,
}
SAMPLES = tuple(PREBUILT_AGENTS)
REVIEW_SAMPLES = frozenset(name for name, uses_shared_files in PREBUILT_AGENTS.items() if uses_shared_files)
# Optional shared runtime module beside deployment.py that sample packages may include.
SHARED_FILES = ("hosted_runtime.py",)
# The same choices as evaluations/run.py. A version create is not safe to replay, so a stalled
# call fails in about 90 seconds and the rollback below runs, instead of retrying with SDK defaults.
FOUNDRY_CLIENT_OPTIONS = {"allow_preview": True, "retry_total": 0, "connection_timeout": 30, "read_timeout": 60}


@dataclass(frozen=True)
class AgentProfile:
    source_directory: Path
    name: str
    description: str
    instructions: str
    smoke_test_prompt: str
    delegation_checks: tuple[tuple[str, str] | tuple[str, str, str], ...] = ()
    environment_variables: tuple[tuple[str, str], ...] = ()
    code_archive: bytes | None = None
    agent_kind: str = "hosted"
    web_search_enabled: bool = False
    web_search_allowed_domains: tuple[str, ...] = ()
    web_search_context_size: str = "medium"


def normalize_web_search_domains(raw: str | tuple[str, ...] | list[str] | None) -> tuple[str, ...]:
    """Validate and normalize optional public Web Search allowed domains (hostnames only)."""
    if raw is None:
        return ()
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    normalized: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise ValueError("web_search_allowed_domains entries must be strings")
        domain = item.strip().lower().rstrip(".")
        if not domain:
            continue
        if len(domain) > 253 or not WEB_SEARCH_DOMAIN_PATTERN.fullmatch(domain):
            raise ValueError(
                f"Invalid web search allowed domain {item!r}; use bare public hostnames like 'learn.microsoft.com'"
            )
        if domain not in seen:
            seen.add(domain)
            normalized.append(domain)
    if len(normalized) > MAX_WEB_SEARCH_ALLOWED_DOMAINS:
        raise ValueError(
            f"web_search_allowed_domains supports at most {MAX_WEB_SEARCH_ALLOWED_DOMAINS} domains"
        )
    return tuple(normalized)


def validate_profile_web_search(profile: AgentProfile) -> tuple[str, ...]:
    """Enforce that public Web Search is strictly isolated to prompt-only agents without private tools."""
    if profile.agent_kind not in AGENT_KINDS:
        raise ValueError(f"Unsupported agent_kind: {profile.agent_kind!r}")
    if type(profile.web_search_enabled) is not bool:
        raise ValueError("web_search_enabled must be a boolean")
    if (
        not isinstance(profile.web_search_context_size, str)
        or profile.web_search_context_size not in WEB_SEARCH_CONTEXT_SIZES
    ):
        raise ValueError("web_search_context_size must be one of: low, medium, high")
    domains = normalize_web_search_domains(profile.web_search_allowed_domains)
    if domains and not profile.web_search_enabled:
        raise ValueError("web_search_allowed_domains requires web_search_enabled=True")
    if profile.web_search_enabled:
        if profile.agent_kind != "prompt":
            raise ValueError(
                "Public Web Search is only permitted on isolated prompt agents (agent_kind='prompt'), "
                "never on hosted or container agents"
            )
        if profile.environment_variables or profile.code_archive is not None or profile.delegation_checks:
            raise ValueError(
                "Public Web Search cannot be combined with hosted container code, environment variables, "
                "or private delegation tools"
            )
    return domains


def build_prompt_agent_tools(profile: AgentProfile) -> list:
    """Construct Foundry GA PromptAgentDefinition tools for an isolated prompt agent."""
    domains = validate_profile_web_search(profile)
    if not profile.web_search_enabled:
        return []
    from azure.ai.projects.models import WebSearchTool, WebSearchToolFilters

    kwargs: dict[str, object] = {
        "external_web_access": True,
        "search_context_size": profile.web_search_context_size,
    }
    if domains:
        kwargs["filters"] = WebSearchToolFilters(allowed_domains=list(domains))
    return [WebSearchTool(**kwargs)]


def deployment_is_router(deployment: object) -> bool:
    """Whether a Foundry model deployment serves model-router, read from the deployment's own model name (as the
    Lab's pricing reads a router: a name starting with "model-router"), never from the deployment name."""
    model = getattr(deployment, "model_name", None)
    if model is None and isinstance(deployment, dict):
        model = deployment.get("model_name")
    return isinstance(model, str) and model.strip().lower().startswith("model-router")


def positive_number(value: str) -> str:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return value


def check_idle_timeout_minutes(value: object) -> int:
    if type(value) is not int or not MIN_IDLE_TIMEOUT_MINUTES <= value <= MAX_IDLE_TIMEOUT_MINUTES:
        raise ValueError(IDLE_TIMEOUT_MESSAGE)
    return value


def idle_timeout_minutes(value: str) -> int:
    try:
        return check_idle_timeout_minutes(int(value))
    except ValueError:
        raise argparse.ArgumentTypeError(IDLE_TIMEOUT_MESSAGE) from None


def valid_project_endpoint(value: str) -> bool:
    """An HTTPS Foundry project URL. test_rule_copies.py checks that every copy of this rule agrees."""
    if not isinstance(value, str):
        return False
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


def _env_nonempty(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def validate_deploy_args(args: argparse.Namespace) -> None:
    if not valid_project_endpoint(args.endpoint):
        raise ValueError(
            "endpoint must be an HTTPS Microsoft Foundry project URL "
            "(https://<resource>.services.ai.azure.com/api/projects/<project>)"
        )
    if not isinstance(args.model, str) or not MODEL.fullmatch(args.model):
        raise ValueError("invalid model deployment name")
    if not isinstance(args.agent_name, str) or not NAME.fullmatch(args.agent_name):
        raise ValueError("invalid agent name")
    if not isinstance(args.runtime, str) or not RUNTIME.fullmatch(args.runtime):
        raise ValueError("invalid hosted-agent runtime")
    if (
        not isinstance(args.instructions, str)
        or "\x00" in args.instructions
        or len(args.instructions) > MAX_TEXT_BYTES
        or not args.instructions.strip()
    ):
        raise ValueError("instructions must be nonempty text without NUL bytes")
    if (
        not isinstance(args.smoke_test_prompt, str)
        or "\x00" in args.smoke_test_prompt
        or len(args.smoke_test_prompt) > MAX_TEXT_BYTES
    ):
        raise ValueError("smoke-test prompt must be bounded text without NUL bytes")
    if (
        type(args.poll_seconds) is not int
        or type(args.max_polls) is not int
        or args.poll_seconds <= 0
        or args.max_polls <= 0
    ):
        raise ValueError("--poll-seconds and --max-polls must be greater than zero")
    if SUPPORTED_ALLOCATIONS.get(args.cpu) != args.memory:
        raise ValueError(
            "unsupported allocation; use --cpu/--memory as 0.5/1Gi, "
            "1/2Gi, or 2/4Gi"
        )
    check_idle_timeout_minutes(getattr(args, "idle_timeout_minutes", DEFAULT_IDLE_TIMEOUT_MINUTES))


def parse_args(profile: AgentProfile, argv=None) -> argparse.Namespace:
    default_endpoint = _env_nonempty("FOUNDRY_PROJECT_ENDPOINT")
    default_model = _env_nonempty("FOUNDRY_MODEL_NAME")
    default_agent_name = _env_nonempty("FOUNDRY_HOSTED_AGENT_NAME", profile.name)

    parser = argparse.ArgumentParser(
        description="Package and deploy a Foundry hosted-agent version.",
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
        "--agent-name",
        default=default_agent_name,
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
            "Longer means fewer cold starts but more idle time billed."
        ),
    )
    parser.add_argument("--instructions", default=profile.instructions)
    parser.add_argument(
        "--smoke-test-prompt",
        default=profile.smoke_test_prompt,
        help="Prompt sent after routing the new version (empty to skip).",
    )
    parser.add_argument(
        "--memory-snapshot",
        dest="enable_memory_snapshot",
        action="store_true",
        help="Preview: restore new sessions from a warmed-up snapshot instead of a cold start.",
    )
    parser.add_argument("--poll-seconds", type=int, default=10)
    parser.add_argument("--max-polls", type=int, default=60)
    args = parser.parse_args(argv)

    args.endpoint = args.endpoint.strip()
    args.model = args.model.strip()
    args.agent_name = args.agent_name.strip()
    args.runtime = args.runtime.strip()
    try:
        validate_deploy_args(args)
    except ValueError as error:
        parser.error(str(error))

    return args


def zip_entry(archive: ZipFile, name: str, content: bytes) -> None:
    info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    archive.writestr(info, content)


def _read_package_file(source: Path) -> bytes:
    if source.is_symlink():
        raise ValueError(f"Refusing to package symlinked source file: {source.name}")
    info = source.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Refusing to package non-regular source file: {source.name}")
    with source.open("rb") as handle:
        content = handle.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"Source file {source.name} exceeds the {MAX_FILE_BYTES // 1024} KiB limit")
    return content


def create_package(source_directory: Path, destination: Path) -> None:
    missing = [
        name for name in SOURCE_FILES
        if not (source_directory / name).is_symlink() and not (source_directory / name).is_file()
    ]
    if missing:
        raise FileNotFoundError(f"Missing agent source files: {', '.join(missing)}")

    entries: list[tuple[str, bytes]] = []
    for name in (*SOURCE_FILES, *OPTIONAL_SOURCE_FILES):
        source = source_directory / name
        if source.is_symlink() or source.is_file():
            entries.append((name, _read_package_file(source)))
    if source_directory.name in REVIEW_SAMPLES:
        for name in SHARED_FILES:
            entries.append((name, _read_package_file(Path(__file__).parent / name)))

    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in entries:
            zip_entry(archive, name, content)


def wait_until_active(
    client: AIProjectClient,
    agent_name: str,
    version: str,
    poll_seconds: int,
    max_polls: int,
) -> None:
    for attempt in range(1, max_polls + 1):
        details = client.agents.get_version(
            agent_name=agent_name,
            agent_version=version,
        )
        status = details.get("status")
        print(f"Version {version}: {status} ({attempt}/{max_polls})")

        if status == "active":
            return
        if isinstance(status, str) and status.lower() in TERMINAL_FAILURE_STATUSES:
            raise RuntimeError(f"Agent version provisioning failed: {dict(details)}")
        if attempt < max_polls:
            time.sleep(poll_seconds)

    raise TimeoutError(f"Agent version {version} did not become active")


def verify_delegation(response, expected_tool: str, expected_agent: str | None = None) -> None:
    items = response.model_dump().get("output") or []
    if not isinstance(items, list):
        raise RuntimeError(f"Expected exactly one {expected_tool} tool call")
    calls = [item for item in items if isinstance(item, dict) and item.get("type") == "function_call"]
    if len(calls) != 1 or calls[0].get("name") != expected_tool or not calls[0].get("call_id"):
        raise RuntimeError(f"Expected exactly one {expected_tool} tool call")
    results = [
        item for item in items
        if isinstance(item, dict)
        and item.get("type") == "function_call_output"
        and item.get("call_id") == calls[0]["call_id"]
    ]
    if len(results) != 1:
        raise RuntimeError("Missing matching specialist result")
    try:
        result = json.loads(results[0].get("output", ""))
    except (ValueError, TypeError) as error:
        raise RuntimeError("Specialist result is not a success receipt") from error
    if (
        not isinstance(result, dict)
        or result.get("status") != "succeeded"
        or not isinstance(result.get("agent"), str)
        or not result["agent"].strip()
        or not isinstance(result.get("output"), str)
        or not result["output"].strip()
    ):
        raise RuntimeError("Specialist result is not a success receipt")
    # A lookup that matched nothing is an honest success receipt, but it proves nothing about the index.
    if result.get("retrieval") is True:
        source_ids = result.get("source_ids")
        if (
            not isinstance(source_ids, list)
            or not source_ids
            or not all(isinstance(source_id, str) and source_id.strip() for source_id in source_ids)
        ):
            raise RuntimeError("Retrieval result returned no passages")

    if expected_agent is not None and result["agent"] != expected_agent:
        raise RuntimeError("Specialist result came from an unexpected agent")


def smoke_test(
    client: AIProjectClient, agent_name: str, prompt: str, expected_tool: str | None = None,
    expected_agent: str | None = None,
) -> None:
    if not prompt or not prompt.strip():
        if expected_tool:
            raise RuntimeError(f"Delegation smoke test for {expected_tool} requires a nonempty prompt")
        print("Skipped hosted-agent smoke test")
        return

    with client.get_openai_client(agent_name=agent_name, timeout=180, max_retries=0) as openai_client:
        response = openai_client.responses.create(input=prompt, store=False)

    output_text = getattr(response, "output_text", None)
    if getattr(response, "status", None) != "completed" or not isinstance(output_text, str) or not output_text.strip():
        raise RuntimeError("Hosted-agent smoke test did not return a completed, nonempty response")
    if expected_tool:
        verify_delegation(response, expected_tool, expected_agent)
    print(f"Smoke test passed: {expected_tool or agent_name}")


def concrete_route(endpoint) -> bool:
    selector = getattr(endpoint, "version_selector", None)
    rules = getattr(selector, "version_selection_rules", None)
    return isinstance(rules, list) and bool(rules) and all(
        isinstance(getattr(rule, "agent_version", None), str)
        and bool(rule.agent_version.strip())
        and not rule.agent_version.startswith("@")
        for rule in rules
    )


def validate_traffic_rules(rules, description: str) -> None:
    percentages = [getattr(rule, "traffic_percentage", None) for rule in rules]
    if any(type(value) not in (int, float) or not 0 <= value <= 100 for value in percentages):
        raise RuntimeError(f"{description} has unsupported traffic rules")
    if not math.isclose(sum(percentages), 100):
        raise RuntimeError(f"{description} traffic must total 100 percent")


def active_release(details) -> bool:
    return details.get("status") == "active" and details.get("draft", False) is False


def verify_recovery_targets(client, agent_name: str, endpoint) -> None:
    if not concrete_route(endpoint):
        raise RuntimeError(
            "Pin the existing agent route to explicit versions before redeploying; "
            "an unrouted or symbolic route such as @latest is not a safe recovery target"
        )
    rules = endpoint.version_selector.version_selection_rules
    validate_traffic_rules(rules, "Recovery route")
    versions = {rule.agent_version for rule in rules if rule.traffic_percentage > 0}
    for version in sorted(versions):
        details = client.agents.get_version(agent_name=agent_name, agent_version=version)
        if not active_release(details):
            raise RuntimeError(f"Recovery version {version} is not an active release")


def endpoint_snapshot(client, agent_name: str):
    from azure.core.exceptions import ResourceNotFoundError

    try:
        endpoint = client.agents.get(agent_name=agent_name).agent_endpoint
    except ResourceNotFoundError:
        return None
    verify_recovery_targets(client, agent_name, endpoint)
    return deepcopy(endpoint)


def routes_to_version(endpoint, version: str) -> bool:
    rules = getattr(getattr(endpoint, "version_selector", None), "version_selection_rules", None)
    return (
        getattr(getattr(endpoint, "protocol_configuration", None), "responses", None) is not None
        and isinstance(rules, list)
        and len(rules) == 1
        and str(getattr(rules[0], "agent_version", "")) == str(version)
        and type(getattr(rules[0], "traffic_percentage", None)) in (int, float)
        and rules[0].traffic_percentage == 100
    )


def verify_route(client, agent_name: str, version: str) -> None:
    endpoint = client.agents.get(agent_name=agent_name).agent_endpoint
    if not routes_to_version(endpoint, version):
        raise RuntimeError("The promoted Responses route was not confirmed")
    details = client.agents.get_version(agent_name=agent_name, agent_version=version)
    if not active_release(details):
        raise RuntimeError("The promoted agent version is not active")


def recovery_endpoint(original_endpoint):
    endpoint = deepcopy(original_endpoint)
    protocols = getattr(endpoint, "protocol_configuration", None)
    # Foundry uses merge-patch, so omitted protocol fields would survive the rollback.
    if protocols is None:
        endpoint["protocol_configuration"] = None
    elif getattr(protocols, "responses", None) is None:
        protocols["responses"] = None
    return endpoint


def cleanup_failed_version(
    client, agent_name: str, version: str, original_endpoint, attempted_endpoint
) -> None:
    if not concrete_route(original_endpoint) or (
        attempted_endpoint is not None and not routes_to_version(attempted_endpoint, version)
    ):
        print(f"Warning: recovery route is not confirmed; retained version {version}")
        return

    try:
        endpoint = client.agents.get(agent_name=agent_name).agent_endpoint
        if endpoint != original_endpoint and (attempted_endpoint is None or endpoint != attempted_endpoint):
            print(f"Warning: route changed during deployment; retained version {version}")
            return
        verify_recovery_targets(client, agent_name, original_endpoint)
        if endpoint != original_endpoint:
            if client.agents.get(agent_name=agent_name).agent_endpoint != endpoint:
                print(f"Warning: route changed during recovery; retained version {version}")
                return
            try:
                client.agents.update_details(
                    agent_name=agent_name, agent_endpoint=recovery_endpoint(original_endpoint)
                )
            except Exception:
                print(f"Warning: rollback failed; retained version {version}")
                return
            endpoint = client.agents.get(agent_name=agent_name).agent_endpoint
            if endpoint != original_endpoint:
                print(f"Warning: restored route was not confirmed; retained version {version}")
                return
            verify_recovery_targets(client, agent_name, endpoint)
        endpoint = client.agents.get(agent_name=agent_name).agent_endpoint
        if endpoint != original_endpoint:
            print(f"Warning: route changed during cleanup; retained version {version}")
            return
        selector = getattr(endpoint, "version_selector", None)
        rules = getattr(selector, "version_selection_rules", None)
        if not concrete_route(endpoint) or any(str(rule.agent_version) == str(version) for rule in rules):
            print(f"Warning: route not confirmed safe; retained version {version}")
            return
        client.agents.delete_version(
            agent_name=agent_name, agent_version=version, force=True
        )
        print(f"Deleted failed version {version}")
    except Exception:
        print(f"Warning: recovery status or cleanup incomplete; retained version {version} if present")


def verify_specialist_endpoints(client, profile: AgentProfile, coordinator_name: str) -> None:
    agent_names = sorted({check[2] for check in profile.delegation_checks if len(check) == 3})
    for agent_name in agent_names:
        if agent_name == coordinator_name:
            raise ValueError("A coordinator cannot delegate to its own endpoint")
        endpoint = client.agents.get(agent_name=agent_name).agent_endpoint
        protocols = getattr(endpoint, "protocol_configuration", None)
        selector = getattr(endpoint, "version_selector", None)
        rules = getattr(selector, "version_selection_rules", None)
        if getattr(protocols, "responses", None) is None or not isinstance(rules, list) or not rules:
            raise RuntimeError(f"Specialist {agent_name} has no routed Responses endpoint")
        validate_traffic_rules(rules, f"Specialist {agent_name}")
        positive_rules = [rule for rule in rules if rule.traffic_percentage > 0]
        if any(
            not isinstance(getattr(rule, "agent_version", None), str) or not rule.agent_version.strip()
            for rule in positive_rules
        ):
            raise RuntimeError(f"Specialist {agent_name} has an unversioned traffic rule")
        versions = {rule.agent_version for rule in positive_rules}
        for version in sorted(versions):
            details = client.agents.get_version(agent_name=agent_name, agent_version=version)
            if not active_release(details):
                raise RuntimeError(f"Specialist {agent_name} version {version} is not active")
        print(f"Specialist preflight passed: {agent_name}")


def report_agent_identity(created) -> None:
    principal = getattr(getattr(created, "instance_identity", None), "principal_id", None)
    if principal:
        print(f"Agent identity principal ID: {principal}")
    else:
        print("No agent instance identity was reported; a legacy agent uses the shared project identity")


def report_idle_timeout(created, minutes: int) -> None:
    """Print the idle timeout the service stored on the new version, and warn if it differs from the request."""
    session_configuration = getattr(getattr(created, "definition", None), "session_configuration", None)
    stored = getattr(session_configuration, "idle_timeout_seconds", None)
    if isinstance(stored, timedelta):
        stored = stored.total_seconds()
    if stored == minutes * 60:
        print(f"Session idle timeout: {minutes} minutes")
    else:
        reported = "no value" if stored is None else f"{stored} seconds"
        print(f"Warning: requested a {minutes}-minute session idle timeout but the service reported {reported}")


def deploy(profile: AgentProfile, args: argparse.Namespace) -> None:
    validate_deploy_args(args)
    web_search_domains = validate_profile_web_search(profile)

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        AgentEndpointConfig,
        CodeConfiguration,
        CodeDependencyResolution,
        FixedRatioVersionSelectionRule,
        HostedAgentDefinition,
        PromptAgentDefinition,
        ProtocolConfiguration,
        ProtocolVersionRecord,
        ResponsesProtocolConfiguration,
        SessionConfiguration,
        VersionSelector,
    )
    from azure.identity import DefaultAzureCredential

    is_prompt_agent = profile.agent_kind == "prompt"
    idle_minutes = getattr(args, "idle_timeout_minutes", DEFAULT_IDLE_TIMEOUT_MINUTES)
    with tempfile.TemporaryDirectory(prefix="foundry-agent-") as temporary:
        package_path = Path(temporary) / "agent.zip"
        digest = ""
        if not is_prompt_agent:
            if profile.code_archive is None:
                create_package(profile.source_directory, package_path)
            else:
                package_path.write_bytes(profile.code_archive)
            digest = hashlib.sha256(package_path.read_bytes()).hexdigest()

        with (
            DefaultAzureCredential() as credential,
            AIProjectClient(endpoint=args.endpoint, credential=credential, **FOUNDRY_CLIENT_OPTIONS) as client,
        ):
            verify_specialist_endpoints(client, profile, args.agent_name)
            routed = deployment_is_router(client.deployments.get(name=args.model))
            original_endpoint = endpoint_snapshot(client, args.agent_name)
            if is_prompt_agent:
                instructions_sha256 = hashlib.sha256(args.instructions.encode("utf-8")).hexdigest()
                prompt_tools = build_prompt_agent_tools(profile)
                prompt_metadata = {
                    "agent_kind": "prompt",
                    "instructions_sha256": instructions_sha256,
                }
                definition_kwargs: dict[str, object] = {
                    "model": args.model,
                    "instructions": args.instructions,
                }
                if prompt_tools:
                    definition_kwargs["tools"] = prompt_tools
                    prompt_metadata["web_search_enabled"] = "true"
                    if web_search_domains:
                        prompt_metadata["web_search_allowed_domains"] = ",".join(web_search_domains)
                created = client.agents.create_version(
                    agent_name=args.agent_name,
                    description=profile.description,
                    metadata=prompt_metadata,
                    definition=PromptAgentDefinition(**definition_kwargs),
                )
                print(f"Created prompt agent {args.agent_name} version {created.version}")
            else:
                # Sent only when asked for, so default requests stay exactly as before.
                snapshot_options = (
                    {"enable_memory_snapshot": True}
                    if getattr(args, "enable_memory_snapshot", False)
                    else {}
                )
                with package_path.open("rb") as package:
                    created = client.agents.create_version_from_code(
                        agent_name=args.agent_name,
                        description=profile.description,
                        metadata={"source_sha256": digest},
                        definition=HostedAgentDefinition(
                            cpu=args.cpu,
                            memory=args.memory,
                            code_configuration=CodeConfiguration(
                                runtime=args.runtime,
                                entry_point=["python", "main.py"],
                                dependency_resolution=CodeDependencyResolution.REMOTE_BUILD,
                            ),
                            environment_variables={
                                **dict(profile.environment_variables),
                                "FOUNDRY_PROJECT_ENDPOINT": args.endpoint,
                                "FOUNDRY_MODEL_NAME": args.model,
                                # The runtime asks a router for one tool call per step (#985, #991).
                                "FOUNDRY_MODEL_IS_ROUTER": str(routed).lower(),
                                "AGENT_NAME": args.agent_name,
                                "AGENT_INSTRUCTIONS": args.instructions,
                                "AGENT_STORE_RESPONSES": "false",
                                "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false",
                                "ENABLE_SENSITIVE_DATA": "false",
                                "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED": "false",
                                "APPLICATIONINSIGHTS_AUTH_MODE": "entra",
                                "APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL": "true",
                            },
                            protocol_versions=[
                                ProtocolVersionRecord(protocol="responses", version="2.0.0")
                            ],
                            session_configuration=SessionConfiguration(
                                idle_timeout_seconds=timedelta(minutes=idle_minutes),
                            ),
                            **snapshot_options,
                        ),
                        code=package,
                        code_zip_sha256=digest,
                    )
                print(f"Created {args.agent_name} version {created.version}")
                report_idle_timeout(created, idle_minutes)
            report_agent_identity(created)

            attempted_endpoint = None
            try:
                wait_until_active(
                    client,
                    args.agent_name,
                    created.version,
                    args.poll_seconds,
                    args.max_polls,
                )
                current_endpoint = client.agents.get(
                    agent_name=args.agent_name,
                ).agent_endpoint
                if original_endpoint is not None and current_endpoint != original_endpoint:
                    raise RuntimeError("The agent route changed during deployment; refusing promotion")
                if original_endpoint is not None:
                    verify_recovery_targets(client, args.agent_name, original_endpoint)
                protocols = deepcopy(getattr(current_endpoint, "protocol_configuration", None))
                if protocols is None:
                    protocols = ProtocolConfiguration()
                if getattr(protocols, "responses", None) is None:
                    protocols.responses = ResponsesProtocolConfiguration()
                endpoint_config = (
                    deepcopy(current_endpoint) if current_endpoint is not None else AgentEndpointConfig()
                )
                selector = getattr(endpoint_config, "version_selector", None)
                if selector is None:
                    selector = VersionSelector()
                selector.version_selection_rules = [
                    FixedRatioVersionSelectionRule(
                        agent_version=created.version,
                        traffic_percentage=100,
                    )
                ]
                endpoint_config.version_selector = selector
                endpoint_config.protocol_configuration = protocols
                if client.agents.get(agent_name=args.agent_name).agent_endpoint != current_endpoint:
                    raise RuntimeError("The agent route changed during deployment; refusing promotion")
                attempted_endpoint = deepcopy(endpoint_config)
                client.agents.update_details(
                    agent_name=args.agent_name,
                    agent_endpoint=endpoint_config,
                )
                verify_route(client, args.agent_name, created.version)
                smoke_test(client, args.agent_name, args.smoke_test_prompt)
                for check in profile.delegation_checks:
                    smoke_test(client, args.agent_name, *check)
                verify_route(client, args.agent_name, created.version)
            except (Exception, KeyboardInterrupt):
                cleanup_failed_version(
                    client, args.agent_name, created.version,
                    original_endpoint, attempted_endpoint,
                )
                raise

            print(
                f"Promoted {args.agent_name} version {created.version} "
                "to 100% of endpoint traffic"
            )


def run(profile: AgentProfile, argv=None) -> None:
    deploy(profile, parse_args(profile, argv))