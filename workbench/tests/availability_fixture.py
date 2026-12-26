from unittest.mock import patch

from agent_availability import AgentAvailability
from app import create_app


class EnabledBuiltins(AgentAvailability):
    async def document(self):
        # These tests exercise existing chat behavior after an operator has opted in.
        return {"enabled": list(self.configured)}


def create_app_with_enabled_builtins(*args, **kwargs):
    with patch("app.AgentAvailability", EnabledBuiltins):
        return create_app(*args, **kwargs)
