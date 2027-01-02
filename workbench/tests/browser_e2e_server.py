"""Start the real Lab app for the browser end-to-end test (workbench/frontend/e2e).

What is real: the FastAPI app in private mode, its middleware, the Foundry gateway and its stream handling, and the
built frontend. What is fake: the Foundry model call, which answers from a fixed script, and the startup probe that
would sign in to Azure. Nothing here reaches Azure.

Private mode only accepts HTTPS origins, so the app serves HTTPS with a throwaway certificate made at start-up and
kept in a temporary folder. The browser test trusts it with ignoreHTTPSErrors.

Every log line goes to the file named by E2E_LOG_FILE so the test can check that no prompt or reply text was logged.

Run from the repository root: PYTHONPATH=workbench python workbench/tests/browser_e2e_server.py
"""

import asyncio
import datetime
import ipaddress
import json
import logging
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import APIRouter

import app as lab
from agent_creation import CreationSettings
from app import FoundryGateway, Settings, create_app
from foundry_reference import linked_id, project_key
from request_guard import RateGate
from telemetry import LabTelemetry
from test_agent_creation import MemoryStore

HOST = "127.0.0.1"
FIRST_DELTA = "Escalate this ticket (REPLY-MARKER-7731) "
FINAL_REPLY = FIRST_DELTA + "to the regional duty manager."


class GatewayWithoutAzureProbe(FoundryGateway):
    async def check(self, agents, timings=None):
        """The startup probe signs in to Azure. This server never does."""

    async def classify_intent(self, model, instructions, excerpt, **kwargs):
        """Script the triage model as well as the specialist stream."""
        if "Northwind Logistics" in excerpt:
            return json.dumps({"agent_id": "customer-support-escalation", "readiness": "ready", "confidence": "high"})
        if "claim receipt" in excerpt:
            target = linked_id(project_key(self.settings.endpoint), "foundry:claims@2")
            return json.dumps({"agent_id": target, "readiness": "ready", "confidence": "high"})
        return json.dumps({
            "agent_id": "unclear", "readiness": "needs_clarification", "confidence": "high",
            "clarifying_question": "Hi! What would you like to try?",
        })


class ScriptedModelStream:
    def __init__(self, finish_turn):
        self.finish_turn = finish_turn

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def __aiter__(self):
        yield SimpleNamespace(type="response.output_text.delta", delta=FIRST_DELTA)
        await self.finish_turn.wait()
        final = SimpleNamespace(
            status="completed", output_text=FINAL_REPLY, model_dump=lambda: {"output": []}, model_extra={},
        )
        yield SimpleNamespace(type="response.completed", response=final)


def scripted_app(settings):
    # A single real admission slot makes a leaked lease observable on the next turn.
    model_gate = RateGate(per_minute=20, concurrent=1)
    finish_turn = asyncio.Event()
    store = MemoryStore()
    controls = APIRouter(prefix="/__e2e")

    @controls.post("/reset-chat", status_code=204)
    async def reset_chat():
        store.rows.clear()

    @controls.post("/finish-turn", status_code=204)
    async def release_terminal_event():
        finish_turn.set()

    @controls.get("/review-slot")
    async def review_slot():
        return {"available": not model_gate.slots.locked()}

    versions = [{"version": number, "definition": {"kind": "prompt", "model": "gpt-4.1-mini"}}
                for number in ("3", "2")]

    async def agents(**_):
        yield {"name": "claims", "versions": {"latest": versions[0]}}

    async def list_versions(*, agent_name, **_):
        if agent_name == "claims":
            for version in versions:
                yield version

    async def pinned_reply(reference):
        # Return the version actually requested by Quick Check or Chat, not the latest version.
        text = f"Scripted reply from {reference['name']} v{reference['version']}."
        yield SimpleNamespace(type="response.output_text.delta", delta=text)
        yield SimpleNamespace(type="response.completed", response=SimpleNamespace(
            status="completed", output_text=text, output=[], model="gpt-4.1-mini", incomplete_details=None,
            usage={"input_tokens": 30, "input_tokens_details": {"cached_tokens": 0},
                   "output_tokens": 10, "total_tokens": 40}))

    def start_stream(**options):
        reference = options.get("extra_body", {}).get("agent_reference")
        if reference:
            return pinned_reply(reference)
        finish_turn.clear()
        return ScriptedModelStream(finish_turn)

    openai_client = MagicMock()
    openai_client.responses.create = AsyncMock(side_effect=start_stream)
    project = MagicMock()
    project.agents.list.side_effect = agents
    project.agents.list_versions.side_effect = list_versions
    project.get_openai_client.return_value = openai_client
    telemetry = LabTelemetry()
    gateway = GatewayWithoutAzureProbe(settings, telemetry=telemetry)
    with patch.object(lab, "RateGate", return_value=model_gate):
        application = create_app(settings, gateway, history_store=store, telemetry=telemetry)
    # Register the test-only controls before the static catch-all.
    application.router.routes[:0] = controls.routes
    return application, gateway, project


def write_certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(HOST))]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = folder / "cert.pem", folder / "key.pem"
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    return cert_file, key_file


def main():
    port = int(os.environ.get("E2E_PORT", "4175"))
    log_file = os.environ["E2E_LOG_FILE"]
    origin = f"https://{HOST}:{port}"

    handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    # Warming creates a hosted session on the project, which this fake project does not have.
    # The in-Lab evaluation is off unless a test turns it on, as in the deployed Lab. Its saved runs stay in the
    # temporary folder below.
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(
            "private", "https://example.services.ai.azure.com/api/projects/test", (HOST,), (origin,), session_warm=False,
            creation=CreationSettings(private_presenter_mode=True),
            triage_model="scripted-triage",
            lab_evaluations_enabled=os.environ.get("E2E_LAB_EVALUATIONS_ENABLED") == "true",
            lab_evaluation_runs_dir=str(Path(folder) / "evaluations"),
        )
        application, gateway, project = scripted_app(settings)
        with patch.object(gateway, "_review_project", return_value=project):
            cert_file, key_file = write_certificate(Path(folder))
            config = uvicorn.Config(
                application, host=HOST, port=port,
                log_config=None, ssl_certfile=str(cert_file),
                ssl_keyfile=str(key_file), limit_concurrency=32, timeout_keep_alive=5,
            )
            uvicorn.Server(config).run()


if __name__ == "__main__":
    if not (lab.ROOT / "static" / "index.html").exists():
        sys.exit("Build the frontend first: `npm ci && npm run build` in workbench/frontend.")
    main()
