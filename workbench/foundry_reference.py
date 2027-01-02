"""Identifiers and safe discovery errors shared by Evaluate and the Foundry gateway."""

import hashlib
import re

PROJECT_AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
PROJECT_AGENT_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,54}\Z")
FOUNDRY_AGENT_ID = re.compile(r"foundry:[A-Za-z0-9][A-Za-z0-9_-]{0,63}@[A-Za-z0-9][A-Za-z0-9._-]{0,54}\Z")
LINKED_ID = re.compile(r"linked-[0-9a-f]{24}\Z")
# customer_endpoints.ENDPOINT_ID behind its prefix. An admin picks the id, so it can name a customer.
ENDPOINT_AGENT_ID = re.compile(r"endpoint:[a-z0-9][a-z0-9-]{0,39}\Z")
LOGGED_ENDPOINT = re.compile(r"endpoint-sha256:[0-9a-f]{12}\Z")


def project_key(endpoint):
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


def linked_id(project, target):
    """A version-specific Chat ID within the 64-character conversation and routing limit."""
    return "linked-" + hashlib.sha256(f"{project}:{target}".encode("ascii")).hexdigest()[:24]


async def released_version(gateway, target, *, fresh=False):
    if not FOUNDRY_AGENT_ID.fullmatch(target):
        raise FoundryDiscoveryError("foundry_agent_missing")
    name, version = target.removeprefix("foundry:").split("@")
    versions = (await gateway.list_agent_versions(name, fresh=True) if fresh
                else await gateway.list_agent_versions(name))
    selected = next((item for item in versions if item["version"] == version), None)
    if selected is None:
        raise FoundryDiscoveryError("foundry_agent_missing")
    if selected["kind"] == "hosted":
        served = selected.get("endpoint_version") if fresh else await gateway.hosted_endpoint_version(name)
        if served != version:
            raise FoundryDiscoveryError("foundry_version_unrouted")
    elif selected["kind"] != "prompt":
        raise FoundryDiscoveryError("foundry_version_unsupported")
    return selected


def logged_agent_name(agent_id):
    """How telemetry names a Foundry agent or a customer endpoint, or None for any other value. A Foundry id is kept.
    An endpoint id is replaced by a short hash: the same on every run, without the text the admin chose."""
    if not isinstance(agent_id, str):
        return None
    if FOUNDRY_AGENT_ID.fullmatch(agent_id):
        return agent_id
    if ENDPOINT_AGENT_ID.fullmatch(agent_id):
        return f"endpoint-sha256:{hashlib.sha256(agent_id.encode('ascii')).hexdigest()[:12]}"
    return None


class FoundryDiscoveryError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class HostedVersionUnverified(Exception):
    """A hosted reply could not be tied to the version that was asked for, so it must not be scored."""
