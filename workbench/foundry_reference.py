"""Identifiers and safe discovery errors shared by Evaluate and the Foundry gateway."""

import hashlib
import re

PROJECT_AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
PROJECT_AGENT_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,54}\Z")
FOUNDRY_AGENT_ID = re.compile(r"foundry:[A-Za-z0-9][A-Za-z0-9_-]{0,63}@[A-Za-z0-9][A-Za-z0-9._-]{0,54}\Z")
# customer_endpoints.ENDPOINT_ID behind its prefix. An admin picks the id, so it can name a customer.
ENDPOINT_AGENT_ID = re.compile(r"endpoint:[a-z0-9][a-z0-9-]{0,39}\Z")
LOGGED_ENDPOINT = re.compile(r"endpoint-sha256:[0-9a-f]{12}\Z")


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
