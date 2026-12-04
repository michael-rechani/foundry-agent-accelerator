"""Builds a portable, self-contained hosted-agent bundle from an Agent designer spec, with no model call and nothing published.

The bundle matches what `hosted-agents/bundle.py export --sample basic-responses-agent --instructions-file ...`
writes: `manifest.json`, `agent.zip` (the generic basic Responses agent carrying the spec's instructions), and
a standalone `README.md` with Foundry Portal, CLI (`bundle.py`), and local-run instructions.
The Lab only builds the file. The agent code is a copy of hosted-agents/basic-responses-agent in
basic_agent_source/, and test_agent_bundle.py fails when the two differ or when bundle.py stops accepting the file.
"""

import hashlib
import io
import json
import re
import stat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import Field, ValidationError, field_validator

from history import StrictModel
from request_guard import MAX_REQUEST_BYTES, RequestRejected, api_error, read_json_body, request_allowed

SOURCE_DIRECTORY = Path(__file__).with_name("basic_agent_source")
# The order hosted-agents/deployment.py packages them in.
SOURCE_FILES = ("main.py", "requirements.txt", "instructions.md")
SMOKE_TEST_PROMPT = "Reply with a short confirmation that the hosted agent is ready."
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def bundle_name(slug):
    """The agent name a bundle carries: bundle.py needs it to start with a letter."""
    return slug if slug[0].isalpha() else f"agent-{slug}"


def zip_entry(archive, name, content):
    info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    # Foundry's remote build requires the Unix regular-file type bit.
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    archive.writestr(info, content)


def agent_package(directory=SOURCE_DIRECTORY):
    """The agent code as the zip a hosted agent is built from, and the hash of each file in it."""
    files = {name: (directory / name).read_bytes() for name in SOURCE_FILES}
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in files.items():
            zip_entry(archive, name, content)
    return output.getvalue(), {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}


def bundle_readme(manifest):
    """Standalone import and deployment instructions packaged inside an .agent-bundle.zip."""
    name = manifest["name"]
    bundle_file = f"{name}.agent-bundle.zip"
    files = ", ".join(f"`{entry}`" for entry in sorted(manifest["files"]))
    specialists = sorted({check[2] for check in manifest["delegation_checks"]})
    deploy_flags = "".join(f" \\\n  --specialist {item}=<destination-{item}>" for item in specialists)
    if manifest["kind"] == "lab-created" and manifest["environment"].get("AGENT_INCLUDE_ENCRYPTED_REASONING") == "true":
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


def build_bundle(name, description, instructions, directory=SOURCE_DIRECTORY):
    code, hashes = agent_package(directory)
    manifest = {
        "schema_version": 1, "kind": "prebuilt", "name": name, "description": description,
        "instructions": instructions, "model": None, "runtime": "python_3_14", "cpu": "0.5", "memory": "1Gi",
        "environment": {}, "smoke_test_prompt": SMOKE_TEST_PROMPT, "delegation_checks": [],
        "code_sha256": hashlib.sha256(code).hexdigest(), "files": hashes,
    }
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        zip_entry(archive, "manifest.json", json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"))
        zip_entry(archive, "agent.zip", code)
        zip_entry(archive, "README.md", bundle_readme(manifest).encode("utf-8"))
    return output.getvalue()


class BundleInput(StrictModel):
    name: str = Field(min_length=1, max_length=48)
    description: str = Field(min_length=1, max_length=500)
    instructions: str = Field(min_length=10, max_length=6000)

    @field_validator("name")
    @classmethod
    def slug(cls, value):
        if not SLUG.fullmatch(value):
            raise ValueError("Use lowercase letters, digits and single hyphens")
        return value

    @field_validator("description", "instructions")
    @classmethod
    def text(cls, value, info):
        if "\x00" in value or len(value.strip()) < (10 if info.field_name == "instructions" else 1):
            raise ValueError("Describe the agent")
        return value.strip()


class AgentBundles:
    """POST /api/agent-bundles answers a designer spec with a hosted-agent bundle file. It makes no model call and publishes nothing."""

    def __init__(self, settings):
        self.settings = settings
        self.router = APIRouter()
        self.router.add_api_route("/api/agent-bundles", self.export, methods=["POST"])

    async def export(self, request: Request):
        if not request_allowed(request, self.settings.origins):
            return api_error(request, 403, "request_not_allowed")
        if not self.settings.library_preview_enabled:
            return api_error(request, 503, "library_preview_disabled")
        try:
            body = await read_json_body(request, MAX_REQUEST_BYTES, wrong_type=(400, "invalid_bundle"))
            data = BundleInput.model_validate_json(body)
        except RequestRejected as problem:
            return api_error(request, problem.status, problem.code)
        except ValidationError:
            return api_error(request, 400, "invalid_bundle")
        return Response(
            build_bundle(bundle_name(data.name), data.description, data.instructions),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{data.name}.agent-bundle.zip"'},
        )
