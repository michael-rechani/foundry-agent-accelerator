"""Offline source/configuration bundles; only the deploy subcommand calls Azure."""

import argparse
import ast
import hashlib
import io
import json
import re
import runpy
import stat
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from deployment import (
    MAX_FILE_BYTES,
    MODEL,
    NAME,
    SAMPLES,
    SHARED_FILES,
    SUPPORTED_ALLOCATIONS,
    AgentProfile,
    create_package,
    deploy,
    parse_args,
    valid_project_endpoint,
    zip_entry,
)


HERE = Path(__file__).resolve().parent
MAX_BYTES = 2 * 1024 * 1024
MAX_README_BYTES = 64 * 1024
# Every file a prebuilt package may hold. Lab-created packages have a separate allowlist.
PACKAGE_FILES = {"main.py", "requirements.txt", "instructions.md", "configuration.py", *SHARED_FILES}
REQUIRED_LAB_RUNTIME_FILES = {"main.py", "requirements.txt", "demo_tools.py"}
LAB_RUNTIME_FILES = REQUIRED_LAB_RUNTIME_FILES | {"mcp_client.py", "router_context.py"}
REQUIRED_BUNDLE_FILES = {"manifest.json", "agent.zip"}
ALLOWED_BUNDLE_FILES = REQUIRED_BUNDLE_FILES | {"README.md"}
SHA256 = re.compile(r"[a-f0-9]{64}")
ENCRYPTED_REASONING = "AGENT_INCLUDE_ENCRYPTED_REASONING"
REASONING_CAPABILITY = b'HOSTED_RUNTIME_CAPABILITIES = ("encrypted_reasoning_v1",)'
CAPABILITIES_PREFIX = b"HOSTED_RUNTIME_CAPABILITIES = "
FIELDS = {
    "schema_version", "kind", "name", "description", "instructions", "model",
    "runtime", "cpu", "memory", "environment", "smoke_test_prompt",
    "delegation_checks", "code_sha256", "files",
}


def digest(content):
    return hashlib.sha256(content).hexdigest()


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def reject_json_constant(token):
    raise ValueError(f"Unsupported JSON constant: {token}")


def read_json(content):
    return json.loads(content, object_pairs_hook=json_object, parse_constant=reject_json_constant)


def read_bounded(path):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Input must be a regular file")
    with path.open("rb") as source:
        content = source.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("Input exceeds the 2 MiB bundle limit")
    return content


def zip_contents(content, *, max_file_bytes=MAX_FILE_BYTES):
    if len(content) > MAX_BYTES:
        raise ValueError("Archive exceeds the 2 MiB bundle limit")
    with ZipFile(io.BytesIO(content)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(entries) > len(PACKAGE_FILES) or len(set(names)) != len(names):
            raise ValueError("Archive has duplicate or excessive entries")
        if sum(entry.file_size for entry in entries) > MAX_BYTES:
            raise ValueError("Expanded archive exceeds the 2 MiB bundle limit")
        files = {}
        total_bytes = 0
        for entry in entries:
            if (entry.filename in (".", "..")
                    or not re.fullmatch(r"[A-Za-z0-9_.-]+", entry.filename)
                    or entry.file_size < 0
                    or entry.file_size > max_file_bytes
                    or entry.flag_bits & 1
                    or entry.compress_type not in (0, ZIP_DEFLATED)
                    or not stat.S_ISREG(entry.external_attr >> 16)):
                raise ValueError("Archive contains an unsupported path, file type, or size")
            remaining = MAX_BYTES - total_bytes
            limit = min(max_file_bytes, remaining)
            chunks = bytearray()
            with archive.open(entry) as member:
                while len(chunks) <= limit:
                    chunk = member.read(min(65536, limit + 1 - len(chunks)))
                    if not chunk:
                        break
                    chunks.extend(chunk)
                decompressor = getattr(member, "_decompressor", None)
                if getattr(member, "_compress_left", 0) > 0 or (
                    decompressor is not None and not decompressor.eof
                ):
                    raise ValueError("Archive contains an unsupported path, file type, or size")
            data = bytes(chunks)
            if len(data) > remaining:
                raise ValueError("Expanded archive exceeds the 2 MiB bundle limit")
            if len(data) > max_file_bytes or len(data) != entry.file_size:
                raise ValueError("Archive contains an unsupported path, file type, or size")
            total_bytes += len(data)
            files[entry.filename] = data
        return files


def zip_bytes(files):
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, content in files.items():
            zip_entry(archive, name, content)
    return output.getvalue()


def nonempty(value, maximum=32768):
    return isinstance(value, str) and "\x00" not in value and len(value) <= maximum and len(value.strip()) > 0


def validate_fields(manifest):
    if not isinstance(manifest, dict) or set(manifest) != FIELDS:
        raise ValueError("Bundle manifest has missing or unknown fields")
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise ValueError("Unsupported bundle schema version")
    if manifest["kind"] not in ("prebuilt", "lab-created"):
        raise ValueError("Unsupported bundle kind")
    if not isinstance(manifest["name"], str) or not NAME.fullmatch(manifest["name"]):
        raise ValueError("Invalid bundled agent name")
    if any(not nonempty(manifest[key]) for key in ("description", "instructions")):
        raise ValueError("Description and instructions must be nonempty and bounded")
    model = manifest["model"]
    if model is not None and (not isinstance(model, str) or not MODEL.fullmatch(model)):
        raise ValueError("Invalid source model deployment name")
    if (manifest["runtime"] != "python_3_14"
            or not isinstance(manifest["cpu"], str)
            or SUPPORTED_ALLOCATIONS.get(manifest["cpu"]) != manifest["memory"]):
        raise ValueError("Unsupported runtime or CPU/memory allocation")
    if (not isinstance(manifest["smoke_test_prompt"], str)
            or "\x00" in manifest["smoke_test_prompt"]
            or len(manifest["smoke_test_prompt"]) > 32768):
        raise ValueError("Invalid smoke-test prompt")


def validate_archive(manifest, code):
    if not isinstance(manifest["code_sha256"], str) or manifest["code_sha256"] != digest(code):
        raise ValueError("Runtime archive hash does not match the manifest")
    files = zip_contents(code)
    required = {"main.py", "requirements.txt"}
    allowed = PACKAGE_FILES
    if manifest["kind"] == "lab-created":
        required = REQUIRED_LAB_RUNTIME_FILES
        allowed = LAB_RUNTIME_FILES
    if not required <= files.keys() <= allowed:
        raise ValueError("Runtime archive has missing or unsupported files")
    if manifest["files"] != {name: digest(content) for name, content in files.items()}:
        raise ValueError("Source/dependency hashes do not match the manifest")
    return files


def supports_encrypted_reasoning(files):
    matches = [line for line in files["main.py"].splitlines() if line.startswith(CAPABILITIES_PREFIX)]
    if len(matches) != 1:
        return False
    try:
        parsed = ast.literal_eval(matches[0][len(CAPABILITIES_PREFIX):].decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return False
    return isinstance(parsed, tuple) and all(isinstance(item, str) for item in parsed) and "encrypted_reasoning_v1" in parsed


def validate_lab_environment(manifest, environment, checks, files):
    if (not {"DEMO_TEMPLATE_ID"} <= set(environment) <= {"DEMO_TEMPLATE_ID", ENCRYPTED_REASONING} or checks
            or not isinstance(environment["DEMO_TEMPLATE_ID"], str)
            or not re.fullmatch(r"[a-z][a-z-]{0,63}", environment["DEMO_TEMPLATE_ID"])):
        raise ValueError("Lab bundles require a template ID, reviewed runtime settings, and no specialist bindings")
    if ENCRYPTED_REASONING in environment and (
        environment[ENCRYPTED_REASONING] not in ("true", "false") or not supports_encrypted_reasoning(files)
    ):
        raise ValueError("Encrypted reasoning requires a supported runtime and a true or false setting")
    if not 10 <= len(manifest["instructions"].strip()) <= 6000:
        raise ValueError("Lab instructions must contain 10 to 6000 characters")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", manifest["name"]):
        raise ValueError("Invalid Lab runtime name")


def specialist_bindings(manifest, environment):
    if set(environment) != {"SPECIALIST_CONFIG"} or not isinstance(environment["SPECIALIST_CONFIG"], str):
        raise ValueError("Only reviewed specialist configuration may travel with a prebuilt bundle")
    specialists = read_json(environment["SPECIALIST_CONFIG"])
    if not isinstance(specialists, list) or not 1 <= len(specialists) <= 16:
        raise ValueError("Invalid specialist registry")
    bindings = {}
    for specialist in specialists:
        if not isinstance(specialist, dict) or set(specialist) != {"tool", "agent", "description"}:
            raise ValueError("Invalid specialist binding")
        if any(not isinstance(specialist[key], str) or not NAME.fullmatch(specialist[key])
               for key in ("tool", "agent")) or not nonempty(specialist["description"]):
            raise ValueError("Invalid specialist name or description")
        if specialist["tool"] in bindings or specialist["agent"] == manifest["name"]:
            raise ValueError("Duplicate tool or self-delegation")
        bindings[specialist["tool"]] = specialist["agent"]
    return bindings


def validate_delegation(manifest, environment, checks, files):
    bindings = specialist_bindings(manifest, environment)
    covered = set()
    for check in checks:
        if (not isinstance(check, list) or len(check) != 3 or not nonempty(check[0])
                or not isinstance(check[1], str) or bindings.get(check[1]) != check[2]):
            raise ValueError("Delegation checks must match the bundled specialists")
        covered.add(check[1])
    if covered != set(bindings) or "configuration.py" not in files:
        raise ValueError("Every bundled specialist requires its runtime configuration and a check")


def validate_manifest(manifest, code):
    validate_fields(manifest)
    files = validate_archive(manifest, code)
    environment = manifest["environment"]
    checks = manifest["delegation_checks"]
    if not isinstance(environment, dict) or not isinstance(checks, list):
        raise ValueError("Invalid environment or delegation checks")
    if manifest["kind"] == "lab-created":
        validate_lab_environment(manifest, environment, checks, files)
    elif environment:
        validate_delegation(manifest, environment, checks, files)
    elif checks:
        raise ValueError("Delegation checks require explicit specialist bindings")
    return manifest


def bundle_readme(manifest):
    """Standalone import and deployment instructions packaged inside an .agent-bundle.zip."""
    name = manifest["name"]
    bundle_file = f"{name}.agent-bundle.zip"
    files = ", ".join(f"`{entry}`" for entry in sorted(manifest["files"]))
    specialists = sorted({check[2] for check in manifest["delegation_checks"]})
    deploy_flags = "".join(f" \\\n  --specialist {item}=<destination-{item}>" for item in specialists)
    if manifest["kind"] == "lab-created" and manifest["environment"].get(ENCRYPTED_REASONING) == "true":
        deploy_flags += " \\\n  --encrypted-reasoning # or --no-encrypted-reasoning"
    extra_env = "".join(
        f"   - `{key}`: copy the value from `manifest.json` under `\"environment\"`\n"
        for key in sorted(manifest["environment"])
    )
    return (
        f"# {name}\n\n"
        f"Portable Microsoft Foundry agent bundle (`{manifest['kind']}`, runtime `{manifest['runtime']}`, "
        f"`{manifest['cpu']}` CPU / `{manifest['memory']}` memory).\n\n"
        "## What is in this archive\n\n"
        "- `manifest.json`: Agent metadata, system `instructions`, runtime allocation, environment settings, "
        "and SHA-256 hashes of `agent.zip` and each source file.\n"
        f"- `agent.zip`: Hosted-agent Python source archive ({files}).\n"
        "- `README.md`: These import and deployment instructions.\n\n"
        "Review `manifest.json` and `agent.zip` before deploying. This bundle contains no Azure credentials, "
        "no target model deployment, and no extra Lab safety wrapper beyond `agent.zip`.\n\n"
        "## Option 1: Import in Microsoft Foundry Portal (prompt agent, no code)\n\n"
        "1. Open your Microsoft Foundry project and choose **Agents** -> **Create agent**.\n"
        f"2. Set the agent name (`{name}`) and copy `\"description\"` from `manifest.json`.\n"
        "3. Choose a model deployment in your Foundry project.\n"
        "4. Copy `\"instructions\"` from `manifest.json` into **Instructions** and save.\n\n"
        "## Option 2: Deploy as a Foundry Hosted Agent (with `bundle.py`)\n\n"
        "From a clone of `foundry-agent-accelerator`, inspect offline first (no Azure calls), then deploy "
        "with your own Azure credentials:\n\n"
        "```bash\n"
        f"python hosted-agents/bundle.py inspect {bundle_file}\n"
        f"python hosted-agents/bundle.py deploy {bundle_file} \\\n"
        "  --endpoint https://<your-resource>.services.ai.azure.com/api/projects/<your-project> \\\n"
        "  --model <your-model-deployment> \\\n"
        f"  --agent-name {name}{deploy_flags}\n"
        "```\n\n"
        "## Option 3: Run locally or deploy standalone (no repository clone)\n\n"
        "1. Unzip `agent.zip` into a working directory.\n"
        "2. Create a Python virtual environment and install dependencies:\n"
        "   ```bash\n"
        "   pip install -r requirements.txt\n"
        "   ```\n"
        "3. Sign in to Azure (`az login` or another `DefaultAzureCredential` source) and set:\n"
        "   - `FOUNDRY_PROJECT_ENDPOINT`: your Foundry project HTTPS URL\n"
        "   - `FOUNDRY_MODEL_NAME`: your Foundry model deployment name\n"
        f"   - `AGENT_NAME`: `{name}` (or your preferred agent name)\n"
        "   - `AGENT_INSTRUCTIONS`: the `\"instructions\"` value from `manifest.json`\n"
        f"{extra_env}"
        "4. Run `python main.py` to test locally, or deploy `agent.zip` to your Foundry project as a "
        f"`{manifest['runtime']}` hosted agent (`{manifest['cpu']}` CPU, `{manifest['memory']}` memory).\n"
    )


def make_bundle(profile, code, *, kind="prebuilt", model=None, cpu="0.5", memory="1Gi"):
    manifest = {
        "schema_version": 1, "kind": kind, "name": profile.name,
        "description": profile.description, "instructions": profile.instructions, "model": model,
        "runtime": "python_3_14", "cpu": cpu, "memory": memory,
        "environment": dict(profile.environment_variables),
        "smoke_test_prompt": profile.smoke_test_prompt,
        "delegation_checks": [list(check) for check in profile.delegation_checks],
        "code_sha256": digest(code),
        "files": {name: digest(content) for name, content in zip_contents(code).items()},
    }
    validate_manifest(manifest, code)
    content = zip_bytes({
        "manifest.json": json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"),
        "agent.zip": code,
        "README.md": bundle_readme(manifest).encode("utf-8"),
    })
    zip_contents(content, max_file_bytes=MAX_BYTES)
    return content


def read_bundle(path):
    content = read_bounded(path)
    files = zip_contents(content, max_file_bytes=MAX_BYTES)
    if not REQUIRED_BUNDLE_FILES <= set(files) <= ALLOWED_BUNDLE_FILES:
        raise ValueError("A bundle must contain manifest.json, agent.zip, and optional README.md")
    if "README.md" in files:
        readme = files["README.md"]
        if len(readme) > MAX_README_BYTES or b"\x00" in readme:
            raise ValueError("Bundle README.md must be bounded UTF-8 text")
        try:
            readme.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Bundle README.md must be bounded UTF-8 text") from error
    manifest = validate_manifest(read_json(files["manifest.json"]), files["agent.zip"])
    return manifest, files["agent.zip"], digest(content)


def export_sample(sample, profile_path=None, instructions_path=None, **options):
    if sample not in SAMPLES:
        raise ValueError("Select a repository sample")
    if profile_path is not None:
        raise ValueError("Profiles are not supported for this sample")
    source = HERE / sample
    previous_path = sys.path[:]
    try:
        sys.path.insert(0, str(source))
        module = runpy.run_path(str(source / "deploy.py"))
        profile = module["default_profile"]()
    finally:
        sys.path[:] = previous_path
    if instructions_path is not None:
        profile = replace(profile, instructions=read_bounded(instructions_path).decode("utf-8-sig"))
    output = io.BytesIO()
    create_package(source, output)
    return make_bundle(profile, output.getvalue(), **options)


def export_created(record_path, runtime_directory=None):
    record = read_json(read_bounded(record_path))
    if not isinstance(record, dict) or record.get("status") != "ready":
        raise ValueError("Export requires a ready saved Lab agent record")
    required = {"runtime_name", "instructions", "template_id", "model", "runtime_hash"}
    if not required <= record.keys() or not isinstance(record["runtime_hash"], str):
        raise ValueError("Saved record is missing its configuration or runtime_hash; refresh it from the Lab")
    if not SHA256.fullmatch(record["runtime_hash"]):
        raise ValueError("Invalid saved runtime hash")
    previous_path = sys.path[:]
    try:
        sys.path.insert(0, str(HERE.parent / "workbench"))
        from agent_package import RUNTIME_DIRECTORY, runtime_package
        directory = runtime_directory or RUNTIME_DIRECTORY
        code, runtime_hash = runtime_package(directory)
    finally:
        sys.path[:] = previous_path
    if runtime_hash != record["runtime_hash"]:
        raise ValueError("Runtime changed: supply the original runtime source; exporting newer code is not a backup")
    environment = {"DEMO_TEMPLATE_ID": record["template_id"]}
    if "include_encrypted_reasoning" in record:
        requested = record["include_encrypted_reasoning"]
        if type(requested) is not bool:
            raise ValueError("Saved encrypted reasoning setting must be a boolean")
        environment[ENCRYPTED_REASONING] = str(requested).lower()
    profile = AgentProfile(
        HERE, record["runtime_name"], "Portable Lab demonstration agent",
        record["instructions"], "",
        environment_variables=tuple(environment.items()),
    )
    return make_bundle(profile, code, kind="lab-created", model=record["model"])


def deployment_profile(manifest, code, name, mappings, include_encrypted_reasoning=None):
    validate_manifest(manifest, code)
    manifest = deepcopy(manifest)
    manifest["name"] = name
    mapping = {}
    for item in mappings:
        old, separator, new = item.partition("=")
        if not separator or not NAME.fullmatch(old) or not NAME.fullmatch(new) or old in mapping:
            raise ValueError("Use distinct --specialist OLD=NEW mappings")
        mapping[old] = new
    environment = manifest["environment"]
    if include_encrypted_reasoning is not None and type(include_encrypted_reasoning) is not bool:
        raise ValueError("Destination encrypted reasoning setting must be a boolean")
    if manifest["kind"] != "lab-created" and include_encrypted_reasoning is not None:
        raise ValueError("Destination encrypted reasoning is only supported for compatible Lab-created bundles")
    if manifest["kind"] == "lab-created":
        source_setting = environment.get(ENCRYPTED_REASONING)
        if source_setting == "true" and include_encrypted_reasoning is None:
            raise ValueError("Choose --encrypted-reasoning or --no-encrypted-reasoning for the destination model")
        supported = supports_encrypted_reasoning(zip_contents(code))
        if include_encrypted_reasoning is not None and not supported:
            raise ValueError("This archived runtime cannot honor destination encrypted reasoning options")
        if supported and (source_setting is not None or include_encrypted_reasoning is not None):
            environment[ENCRYPTED_REASONING] = str(include_encrypted_reasoning is True).lower()
    if mapping:
        if "SPECIALIST_CONFIG" not in environment:
            raise ValueError("This bundle has no specialists to remap")
        specialists = read_json(environment["SPECIALIST_CONFIG"])
        if mapping.keys() - {item["agent"] for item in specialists}:
            raise ValueError("A specialist mapping names an agent absent from the bundle")
        for specialist in specialists:
            specialist["agent"] = mapping.get(specialist["agent"], specialist["agent"])
        environment["SPECIALIST_CONFIG"] = json.dumps(specialists)
        for check in manifest["delegation_checks"]:
            check[2] = mapping.get(check[2], check[2])
    validate_manifest(manifest, code)
    return AgentProfile(
        HERE, name, manifest["description"], manifest["instructions"],
        manifest["smoke_test_prompt"],
        tuple(tuple(check) for check in manifest["delegation_checks"]),
        tuple(environment.items()), code,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    source = commands.add_parser("export", allow_abbrev=False, help="Export reviewed repository source, not live overrides")
    source.add_argument("--sample", choices=SAMPLES, required=True)
    source.add_argument("--profile", type=Path)
    source.add_argument("--instructions-file", type=Path)
    source.add_argument("--model", help="Record a source model name; deployment still requires an explicit target model")
    source.add_argument("--cpu", default="0.5")
    source.add_argument("--memory", default="1Gi")
    source.add_argument("--output", type=Path, required=True)
    created = commands.add_parser("export-created", allow_abbrev=False, help="Export a saved Lab record with matching runtime source")
    created.add_argument("--record", type=Path, required=True)
    created.add_argument("--runtime-directory", type=Path)
    created.add_argument("--output", type=Path, required=True)
    inspect = commands.add_parser("inspect", allow_abbrev=False)
    inspect.add_argument("bundle", type=Path)
    publish = commands.add_parser("deploy", allow_abbrev=False, help="Create a billable version and promote its route")
    publish.add_argument("bundle", type=Path)
    publish.add_argument("--endpoint", required=True)
    publish.add_argument("--model", required=True)
    publish.add_argument("--agent-name", required=True, help="Explicit destination agent name; an existing name is updated")
    publish.add_argument("--specialist", action="append", default=[], metavar="OLD=NEW")
    reasoning = publish.add_mutually_exclusive_group()
    reasoning.add_argument("--encrypted-reasoning", dest="include_encrypted_reasoning", action="store_true",
                           default=None, help="Enable for the verified destination model and compatible Lab runtime")
    reasoning.add_argument("--no-encrypted-reasoning", dest="include_encrypted_reasoning", action="store_false",
                           help="Disable for the destination model")
    publish.add_argument("--poll-seconds", type=int, default=10)
    publish.add_argument("--max-polls", type=int, default=120)
    args = parser.parse_args(argv)
    try:
        if args.command in ("export", "export-created"):
            if args.command == "export":
                content = export_sample(
                    args.sample, args.profile, args.instructions_file,
                    model=args.model, cpu=args.cpu, memory=args.memory,
                )
            else:
                content = export_created(args.record, args.runtime_directory)
            with args.output.open("xb") as output:
                output.write(content)
            print(f"Exported {args.output}; SHA-256 {digest(content)}")
            return
        manifest, code, bundle_hash = read_bundle(args.bundle)
        if args.command == "inspect":
            details = {
                "schema_version": manifest["schema_version"], "kind": manifest["kind"],
                "name": manifest["name"], "source_model": manifest["model"],
                "runtime": manifest["runtime"], "cpu": manifest["cpu"], "memory": manifest["memory"],
                "files": manifest["files"], "code_sha256": manifest["code_sha256"],
                "bundle_sha256": bundle_hash,
                "specialists": sorted({check[2] for check in manifest["delegation_checks"]}),
            }
            if manifest["kind"] == "lab-created":
                source_setting = manifest["environment"].get(ENCRYPTED_REASONING)
                details["source_encrypted_reasoning"] = (
                    source_setting == "true" if source_setting is not None else None
                )
                details["runtime_supports_encrypted_reasoning"] = supports_encrypted_reasoning(zip_contents(code))
            print(json.dumps(details, indent=2))
            return
        if not valid_project_endpoint(args.endpoint):
            raise ValueError("Supply the verified destination Foundry HTTPS project endpoint")
        if not MODEL.fullmatch(args.model):
            raise ValueError("Invalid destination model deployment name")
        profile = deployment_profile(manifest, code, args.agent_name, args.specialist, args.include_encrypted_reasoning)
        options = parse_args(profile, [
            "--endpoint", args.endpoint, "--model", args.model, "--agent-name", args.agent_name,
            "--cpu", manifest["cpu"], "--memory", manifest["memory"], "--runtime", manifest["runtime"],
            "--poll-seconds", str(args.poll_seconds), "--max-polls", str(args.max_polls),
        ])
        deploy(profile, options)
    except (OSError, ValueError, BadZipFile) as error:
        parser.exit(1, f"Bundle operation failed: {error}\n")


if __name__ == "__main__":
    main()
