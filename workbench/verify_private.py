import argparse
import base64
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4


SAMPLE_PROMPT = (
    "Triage this example escalation. ESCALATION TICKET SUP-DEMO-8841 | Account: ACCT-DEMO-4091 "
    "| Policy: POL-DEMO-ESCALATION. Customer reports stall since 2027-05-14 02:00 UTC and requests $750 credit. "
    "Internal note N1 checked at 2027-05-14 09:30 UTC says alert fired at 2027-05-14 03:30 UTC. "
    "Flag missing confirmation and draft an unsent reply."
)


class CheckError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise CheckError(message)


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        raise CheckError("Unexpected redirect; use the verified Lab origin")


class KeepRedirects(HTTPRedirectHandler):
    """Report a redirect instead of following it: urllib then raises HTTPError with the 3xx status."""

    def redirect_request(self, request, file, code, message, headers, new_url):
        return None


SIGN_IN_REDIRECTS = (301, 302, 303, 307, 308)


def _is_sign_in(location):
    target = urlsplit(location or "")
    return target.path.startswith("/.auth/login/aad") or target.hostname == "login.microsoftonline.com"


def _loopback_easyauth_headers():
    principal_id = str(uuid4())
    principal_name = "verify-private@loopback.invalid"
    payload = {
        "auth_typ": "aad",
        "claims": [
            {"typ": "oid", "val": principal_id},
            {"typ": "preferred_username", "val": principal_name},
            {"typ": "name", "val": "Private Verification"},
        ],
    }
    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    return {
        "X-MS-CLIENT-PRINCIPAL": encoded,
        "X-MS-CLIENT-PRINCIPAL-ID": principal_id,
        "X-MS-CLIENT-PRINCIPAL-NAME": principal_name,
        "X-MS-CLIENT-PRINCIPAL-IDP": "aad",
    }


class PrivateClient:
    def __init__(self, base_url=None, loopback=False):
        self.extra_headers = {}
        if loopback:
            host = os.getenv("WORKBENCH_ALLOWED_HOSTS", "")
            require(os.getenv("WORKBENCH_MODE") == "private" and host and "," not in host,
                    "Loopback verification must run inside the configured private Lab container")
            self.base_url, self.origin = "http://127.0.0.1:8080", f"https://{host}"
            self.host = host
            if os.getenv("WORKBENCH_ENTRA_AUTH_ENABLED") == "true":
                self.extra_headers = _loopback_easyauth_headers()
        else:
            parsed = urlsplit(base_url or "")
            require(parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
                    and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment,
                    "Supply the exact private HTTPS origin, not a path or credentials")
            self.base_url = base_url.rstrip("/")
            self.origin, self.host = self.base_url, parsed.netloc
        self.opener = build_opener(NoRedirects)

    def probe(self, path):
        """GET without following redirects. Returns (status, Location header)."""
        headers = {"X-Workbench-Request": "1", "Origin": self.origin, "Host": self.host, **self.extra_headers}
        request = Request(self.base_url + path, method="GET", headers=headers)  # noqa: S310
        try:
            with build_opener(KeepRedirects).open(request, timeout=45) as response:
                return response.status, None
        except HTTPError as problem:
            return problem.code, problem.headers.get("Location")
        except (URLError, TimeoutError) as problem:
            raise CheckError(f"GET {path}: private connection unavailable or timed out") from problem

    def call(self, method, path, body=None, etag=None, expected=200):
        headers = {"X-Workbench-Request": "1", "Origin": self.origin, "Host": self.host, **self.extra_headers}
        if etag:
            headers["If-Match"] = etag
        if body is not None:
            headers["Content-Type"] = "application/json"
        # The constructor restricts base_url to HTTPS or the fixed loopback origin.
        request = Request(self.base_url + path, method=method, headers=headers,  # noqa: S310
                          data=json.dumps(body).encode() if body is not None else None)
        try:
            with self.opener.open(request, timeout=200 if path == "/api/reviews" else 45) as response:
                require(response.status == expected, f"{method} {path}: unexpected HTTP status")
                data = json.load(response)
        except HTTPError as problem:
            if problem.code == expected:
                return {}
            raise CheckError(f"{method} {path}: HTTP {problem.code}; no automatic retry performed") from problem
        except (URLError, TimeoutError) as problem:
            raise CheckError(f"{method} {path}: private connection unavailable or timed out") from problem
        except (ValueError, UnicodeError) as problem:
            raise CheckError(f"{method} {path}: invalid JSON response") from problem
        require(isinstance(data, dict), f"{method} {path}: expected a JSON object")
        return data


def check_agent_response(client, agent, prompt, expected_tool=None):
    result = client.call("POST", "/api/reviews", {"agent_id": agent["id"], "input": prompt})
    require(result.get("status") == "completed" and isinstance(result.get("text"), str) and result["text"].strip(),
            "Agent response is incomplete")
    require(result.get("agent") == agent["agent"], "Response did not identify the configured agent")
    bindings = agent.get("tools", {})
    require(isinstance(bindings, dict), "Agent tool bindings are invalid")
    if bindings or expected_tool:
        receipts = result.get("receipts")
        valid = isinstance(receipts, list) and len(receipts) == 1 and isinstance(receipts[0], dict)
        if valid:
            receipt = receipts[0]
            tool, call_id = receipt.get("tool"), receipt.get("call_id")
            valid = (
                receipt.get("verified") is True
                and isinstance(call_id, str) and bool(call_id.strip())
                and isinstance(tool, str) and tool in bindings
                and (expected_tool is None or tool == expected_tool)
                and receipt.get("agent") == bindings[tool]
                and isinstance(receipt.get("output"), str) and bool(receipt["output"].strip())
            )
        suffix = f" for {expected_tool}" if expected_tool else ""
        require(valid, f"Expected one verified specialist receipt{suffix}, not just a nonempty model answer")
    return result


def verify(client, *, check_storage=False, run_agent=False):
    config = client.call("GET", "/api/config")
    require(config.get("mode") == "private" and config.get("history_enabled"), "Expected the private Cosmos-backed Lab")
    health = client.call("GET", "/api/health/dependencies")
    require(all(health.get(name) == value for name, value in
                {"status": "ready", "foundry": "ready", "cosmos": "ready"}.items()), "Foundry or Cosmos dependency checks are not ready")
    agents = [item for item in config.get("agents", []) if item.get("id") == config.get("default_agent")]
    require(len(agents) == 1, "Default agent is not uniquely configured")
    agent = agents[0]
    prompt = SAMPLE_PROMPT
    result = {"request_id": str(uuid4()), "status": "completed", "agent": agent["agent"],
              "text": "Storage verification test only; no agent was invoked.", "receipts": [], "elapsed_ms": 0}
    checks = ["private_configuration", "cached_dependencies"]
    if run_agent:
        availability = config.get("agent_availability")
        if availability is not None:
            require(agent["id"] in availability["enabled_agent_ids"],
                    "Enable the configured default agent for Chat in the Agent library before running this check")
        result = check_agent_response(client, agent, prompt)
        checks.append("agent_and_specialist_receipt" if agent.get("tools") else "agent_execution")
    if check_storage:
        body = {"agent_id": agent["id"], "turns": [{"question": prompt, "result": result}]}
        saved = client.call("POST", "/api/conversations", body)
        try:
            identifier = str(UUID(saved["id"]))
            require(identifier == saved["id"], "Storage returned an invalid conversation identifier")
        except (KeyError, ValueError, TypeError) as problem:
            raise CheckError("Storage did not return a usable conversation ID; inspect before retrying") from problem
        path = "/api/conversations/" + identifier
        try:
            read = client.call("GET", path)
            require(read.get("turns") and read["turns"][0]["result"]["text"] == result["text"], "Saved transcript did not match")
            updated = client.call("PUT", path, body, etag=read.get("_etag"))
            require(updated.get("_etag") and updated["_etag"] != read.get("_etag"), "Conditional update did not advance its ETag")
            client.call("PUT", path, body, etag=read["_etag"], expected=409)
            checks.append("cosmos_create_read_update_conflict")
        finally:
            current = client.call("GET", path)
            require(current.get("_etag"), f"Cleanup needs the current ETag for test conversation {identifier}")
            deleted = client.call("DELETE", path, etag=current["_etag"])
            require(deleted.get("deleted") is True, f"Cleanup was not confirmed for test conversation {identifier}")
            client.call("GET", path, expected=404)
        checks.append("synthetic_record_deleted")
    return checks


def verify_signed_out(client):
    """For a Lab with Microsoft Entra sign-in: /healthz answers, and a signed-out API call goes to sign-in.

    It reads no Lab data and calls no model. Checks behind sign-in need a signed-in browser or --loopback.
    """
    health = client.call("GET", "/healthz")
    require(health.get("status") == "ready", "GET /healthz: the Lab is not ready")
    status, location = client.probe("/api/config")
    require(status == 401 or (status in SIGN_IN_REDIRECTS and _is_sign_in(location)),
            f"GET /api/config answered HTTP {status} without sign-in; expected a redirect to Microsoft sign-in")
    return ["healthz", "sign_in_required"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify the existing Lab without deploying resources or logging review content.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--base-url", help="Verified private HTTPS origin")
    target.add_argument("--loopback", action="store_true", help="Existing-container runtime check only; not an ingress test")
    parser.add_argument("--check-storage", action="store_true", help="Create, read, update, and delete one test conversation")
    parser.add_argument("--run-agent", action="store_true",
                        help="Make one explicitly approved, billable test agent call")
    parser.add_argument("--signed-out", action="store_true",
                        help="For a Lab with Entra sign-in: check /healthz and that the API requires sign-in, nothing more")
    arguments = parser.parse_args(argv)
    if arguments.signed_out:
        if arguments.loopback or arguments.check_storage or arguments.run_agent:
            parser.error("--signed-out checks the private HTTPS origin only; it can't be combined with other checks")
        try:
            checks = verify_signed_out(PrivateClient(arguments.base_url))
        except CheckError as problem:
            print(json.dumps({"status": "failed", "error": str(problem)}), file=sys.stderr)
            return 1
        print(json.dumps({"status": "passed", "path": "private_https", "checks": checks, "ingress_verified": True,
                          "signed_in_checks": "not run; sign in with a browser or use --loopback",
                          "model_quality_verified": False}))
        return 0
    try:
        checks = verify(PrivateClient(arguments.base_url, arguments.loopback),
                        check_storage=arguments.check_storage, run_agent=arguments.run_agent)
    except CheckError as problem:
        print(json.dumps({"status": "failed", "error": str(problem)}), file=sys.stderr)
        return 1
    print(json.dumps({"status": "passed", "path": "container_loopback" if arguments.loopback else "private_https",
                      "checks": checks, "ingress_verified": not arguments.loopback,
                      "model_quality_verified": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
