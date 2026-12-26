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

import app as lab
from agent_creation import CreationSettings
from app import FoundryGateway, Settings, create_app
from test_agent_creation import MemoryStore

HOST = "127.0.0.1"
REPLY_PARTS = ["Escalate this ticket ", "(REPLY-MARKER-7731) ", "to the regional duty manager."]
PART_DELAY_SECONDS = 0.05


class GatewayWithoutAzureProbe(FoundryGateway):
    async def check(self, agents, timings=None):
        """The startup probe signs in to Azure. This server never does."""


class ScriptedModelStream:
    def __init__(self):
        final = SimpleNamespace(
            status="completed", output_text="".join(REPLY_PARTS), model_dump=lambda: {"output": []}, model_extra={},
        )
        self.events = [SimpleNamespace(type="response.output_text.delta", delta=part) for part in REPLY_PARTS]
        self.events.append(SimpleNamespace(type="response.completed", response=final))
        self.sent = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.sent >= len(self.events):
            raise StopAsyncIteration
        await asyncio.sleep(PART_DELAY_SECONDS)
        event = self.events[self.sent]
        self.sent += 1
        return event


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

    openai_client = MagicMock()
    openai_client.responses.create = AsyncMock(side_effect=lambda **_: ScriptedModelStream())
    project = MagicMock()
    project.get_openai_client.return_value = openai_client

    # Warming creates a hosted session on the project, which this fake project does not have.
    # The in-Lab evaluation is off unless a test turns it on, as in the deployed Lab. Its saved runs stay in the
    # temporary folder below.
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(
            "private", "https://example.services.ai.azure.com/api/projects/test", (HOST,), (origin,), session_warm=False,
            creation=CreationSettings(private_presenter_mode=True),
            lab_evaluations_enabled=os.environ.get("E2E_LAB_EVALUATIONS_ENABLED") == "true",
            lab_evaluation_runs_dir=str(Path(folder) / "evaluations"),
        )
        gateway = GatewayWithoutAzureProbe(settings)
        with patch.object(gateway, "_review_project", return_value=project):
            cert_file, key_file = write_certificate(Path(folder))
            config = uvicorn.Config(
                create_app(settings, gateway, history_store=MemoryStore()), host=HOST, port=port,
                log_config=None, ssl_certfile=str(cert_file),
                ssl_keyfile=str(key_file), limit_concurrency=32, timeout_keep_alive=5,
            )
            uvicorn.Server(config).run()


if __name__ == "__main__":
    if not (lab.ROOT / "static" / "index.html").exists():
        sys.exit("Build the frontend first: `npm ci && npm run build` in workbench/frontend.")
    main()
