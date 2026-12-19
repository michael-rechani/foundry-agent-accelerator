"""Start the built Lab image and check that it serves requests.

The build step only imports the code. This starts the container for real, so a bad start command, a missing static file,
or a settings error shows up before anything is deployed. It needs Docker and nothing else: no Azure access, no
credentials, and no Foundry endpoint, so the Lab starts in preview mode. The container only listens on 127.0.0.1.
"""

import argparse
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

DEFAULT_IMAGE = "workbench-smoke:local"
CONTAINER_PORT = 8080
START_TIMEOUT_SECONDS = 60


class SmokeError(Exception):
    pass


def fetch(url, timeout=5):
    """Return (status, content type, body). A non-2xx answer is returned, not raised."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 -- only ever a loopback http URL.
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as problem:
        return problem.code, problem.headers.get("Content-Type", ""), problem.read()


def fetch_json(url):
    status, _, body = fetch(url)
    if status != 200:
        raise SmokeError(f"GET {url} returned {status}, expected 200")
    try:
        payload = json.loads(body)
    except ValueError as problem:
        raise SmokeError(f"GET {url} did not return JSON") from problem
    if not isinstance(payload, dict):
        raise SmokeError(f"GET {url} returned {type(payload).__name__}, expected an object")
    return payload


def wait_until_ready(base_url, timeout=START_TIMEOUT_SECONDS, sleep=time.sleep, clock=time.monotonic):
    """Poll /healthz until it answers 200. Connection errors are normal while the app starts."""
    deadline = clock() + timeout
    last = "no answer"
    while clock() < deadline:
        try:
            status, _, _ = fetch(f"{base_url}/healthz", timeout=2)
            if status == 200:
                return
            last = f"status {status}"
        except (OSError, urllib.error.URLError) as problem:
            last = type(problem).__name__
        sleep(1)
    raise SmokeError(f"/healthz was not ready after {timeout}s (last result: {last})")


def check_service(base_url):
    """Check the health route, the config the page loads, and the static page. Raises SmokeError on the first problem."""
    health = fetch_json(f"{base_url}/healthz")
    if health.get("status") != "ready":
        raise SmokeError(f"/healthz status is {health.get('status')!r}, expected 'ready'")
    if health.get("mode") != "preview":
        raise SmokeError(f"/healthz mode is {health.get('mode')!r}, expected 'preview' without Azure settings")

    config = fetch_json(f"{base_url}/api/config")
    agents = config.get("agents")
    if not isinstance(agents, list) or not agents:
        raise SmokeError("/api/config lists no agents, so agents.json is missing or empty in the image")
    agent_ids = {agent.get("id") for agent in agents if isinstance(agent, dict)}
    if config.get("default_agent") not in agent_ids:
        raise SmokeError(f"/api/config default_agent {config.get('default_agent')!r} is not one of the listed agents")

    status, content_type, body = fetch(f"{base_url}/")
    if status != 200 or "text/html" not in content_type or b"<div id=\"root\"" not in body:
        raise SmokeError(f"GET / did not return the built page (status {status}, content type {content_type!r})")
    return len(agents)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def docker(*args, check=True):
    executable = shutil.which("docker")
    if executable is None:
        raise SmokeError("Docker is not installed on this machine")
    return subprocess.run([executable, *args], capture_output=True, text=True, check=check)  # noqa: S603 -- fixed arguments.


def start_command(image, port):
    return [
        "run", "--detach", "--platform", "linux/amd64",
        "--publish", f"127.0.0.1:{port}:{CONTAINER_PORT}",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--env", "WORKBENCH_MODE=preview",
        image,
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="image to start (default: %(default)s)")
    parser.add_argument("--timeout", type=int, default=START_TIMEOUT_SECONDS, help="seconds to wait for /healthz")
    args = parser.parse_args(argv)

    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    container = docker(*start_command(args.image, port)).stdout.strip()
    try:
        try:
            wait_until_ready(base_url, args.timeout)
            agent_count = check_service(base_url)
        except SmokeError:
            logs = docker("logs", "--tail", "50", container, check=False)
            print(f"--- last container output ---\n{logs.stdout}{logs.stderr}", file=sys.stderr)
            raise
    finally:
        docker("rm", "--force", container, check=False)
    print(f"IMAGE_SERVE_SMOKE_PASSED=True agents={agent_count}")


if __name__ == "__main__":
    try:
        main()
    except (SmokeError, subprocess.CalledProcessError) as problem:
        print(f"Image serve smoke failed: {problem}", file=sys.stderr)
        sys.exit(1)
