"""Identifiers and safe discovery errors shared by Evaluate and the Foundry gateway."""

import re

PROJECT_AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
PROJECT_AGENT_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,54}\Z")


class FoundryDiscoveryError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class HostedVersionUnverified(Exception):
    """A hosted reply could not be tied to the version that was asked for, so it must not be scored."""
