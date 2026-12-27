"""Build and run the disconnected Foundry Agent Lab preview."""

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import venv
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = 8080
URL = f"http://{HOST}:{PORT}"


def prepare_local_preview():
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("Install Node.js with npm, then run this command again.")
    environment = ROOT / "workbench" / ".venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.create(environment, with_pip=True)
    commands = (
        [python, "-m", "pip", "install", "-r", "workbench/requirements.txt"],
        [npm, "--prefix", "workbench/frontend", "ci"],
        [npm, "--prefix", "workbench/frontend", "run", "build"],
    )
    for command in commands:
        subprocess.run(command, check=True, cwd=ROOT)  # noqa: S603
    return python


def preview_environment(in_container):
    # Do not inherit live Lab settings or enable telemetry in a preview.
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("WORKBENCH_", "UVICORN_", "FOUNDRY_", "AI_GATEWAY_",
                                      "KNOWLEDGE_SEARCH_", "DOCUMENT_ASSISTANT_"))
    }
    env.update(WORKBENCH_MODE="preview", OTEL_SDK_DISABLED="true")
    if in_container and env.get("CODESPACE_NAME"):
        domain = env.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
        forwarded_host = f"{env['CODESPACE_NAME']}-{PORT}.{domain}"
        env["WORKBENCH_ALLOWED_HOSTS"] = f"localhost,{HOST},{forwarded_host}"
        env["WORKBENCH_ORIGINS"] = f"{URL},http://localhost:{PORT},https://{forwarded_host}"
    return env


def wait_until_ready(server):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and server.poll() is None:
        try:
            with opener.open(f"{URL}/healthz", timeout=1) as response:
                if json.load(response) == {"status": "ready", "mode": "preview"}:
                    return
        except (URLError, TimeoutError):
            pass
        time.sleep(0.2)
    raise RuntimeError(f"Lab preview did not become ready at {URL} (server exit: {server.poll()}).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--container", action="store_true",
        help="Use existing dev container dependencies and skip opening a browser.",
    )
    args = parser.parse_args()
    try:
        with socket.socket() as probe:
            option = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
            probe.setsockopt(socket.SOL_SOCKET, option, 1)
            probe.bind((HOST, PORT))
        python = sys.executable if args.container else prepare_local_preview()
        with subprocess.Popen(  # noqa: S603
            [python, "-m", "uvicorn", "app:create_app", "--factory", "--app-dir", "workbench",
             "--host", HOST, "--port", str(PORT), "--no-access-log"],
            cwd=ROOT,
            env=preview_environment(args.container),
        ) as server:
            try:
                wait_until_ready(server)
                print(f"Lab preview ready at {URL}.", flush=True)
                if not args.container and not webbrowser.open(URL):
                    print(f"No browser opened. Open {URL} in your browser.", file=sys.stderr)
                return server.wait()
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Could not start the Lab preview: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
