import io
import json
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from zipfile import ZipFile

from deployment import (
    AgentProfile, cleanup_failed_version, create_package, smoke_test,
    verify_delegation, verify_specialist_endpoints, concrete_route, verify_recovery_targets, verify_route,
)


class DeploymentPackageTests(unittest.TestCase):
    def test_packages_are_deterministic_with_portable_regular_file_permissions(self):
        source = Path(__file__).parent / "basic-responses-agent"
        with tempfile.TemporaryDirectory() as temporary:
            first, second = Path(temporary) / "first.zip", Path(temporary) / "second.zip"
            create_package(source, first)
            create_package(source, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with ZipFile(first) as archive:
                for info in archive.infolist():
                    self.assertEqual(info.create_system, 3)
                    self.assertTrue(stat.S_ISREG(info.external_attr >> 16))

    def test_package_includes_reviewed_instructions_and_optional_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            source.mkdir()
            (source / "main.py").write_text("print('ready')\n", encoding="utf-8")
            (source / "requirements.txt").write_text("example==1\n", encoding="utf-8")
            (source / "instructions.md").write_text("Use supplied facts.\n", encoding="utf-8")
            (source / "configuration.py").write_text("SPECIALISTS = ()\n", encoding="utf-8")
            destination = Path(temporary) / "agent.zip"

            create_package(source, destination)

            with ZipFile(destination) as archive:
                self.assertEqual(
                    set(archive.namelist()),
                    {"main.py", "requirements.txt", "instructions.md", "configuration.py"},
                )

    def test_package_requires_runtime_sources(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            destination = source / "agent.zip"

            with self.assertRaisesRegex(FileNotFoundError, "main.py"):
                create_package(source, destination)

    def test_basic_responses_package_stays_standalone_with_reviewed_instructions(self) -> None:
        source = Path(__file__).parent / "basic-responses-agent"
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "agent.zip"
            create_package(source, destination)
            with ZipFile(destination) as archive:
                self.assertEqual(set(archive.namelist()), {"main.py", "requirements.txt", "instructions.md"})
                self.assertEqual(
                    archive.read("instructions.md"),
                    (source / "instructions.md").read_bytes(),
                )


class DelegationTests(unittest.TestCase):
    def response(self, items):
        response = MagicMock()
        response.model_dump.return_value = {"output": items}
        return response

    def items(self, tool="run_specialist", call_id="call-1", output=None):
        return [
            {"type": "function_call", "name": tool, "call_id": "call-1"},
            {"type": "function_call_output", "call_id": call_id, "output": output or json.dumps(
                {"status": "succeeded", "agent": "specialist-agent", "output": "finding"}
            )},
        ]

    def test_requires_matching_successful_execution_for_each_tool(self):
        for tool in ("run_specialist", "run_secondary"):
            verify_delegation(self.response(self.items(tool=tool)), tool)

    def test_rejects_unverified_delegation(self):
        for items in (
            [], self.items(tool="wrong"), self.items(call_id="unrelated"),
            self.items(output="Tool failed"), self.items(output='{"status":"failed"}'),
            self.items(output='[]'), self.items()[:1], self.items() * 2,
        ):
            with self.subTest(items=items), self.assertRaises(RuntimeError):
                verify_delegation(self.response(items), "run_specialist")

    def test_nonempty_failed_response_does_not_pass_smoke_test(self):
        client = MagicMock()
        response = SimpleNamespace(status="failed", output_text="Something went wrong")
        client.get_openai_client.return_value.__enter__.return_value.responses.create.return_value = response
        with self.assertRaisesRegex(RuntimeError, "completed"):
            smoke_test(client, "agent", "review")

    def test_checks_expected_agent_when_configured(self):
        response = self.response(self.items())
        verify_delegation(response, "run_specialist", "specialist-agent")
        with self.assertRaisesRegex(RuntimeError, "unexpected agent"):
            verify_delegation(response, "run_specialist", "different-agent")


class SmokeTestTests(unittest.TestCase):
    TOOL = "run_specialist"
    REPLY = "UNIQUE-REPLY-TEXT"
    GOOD = {"status": "succeeded", "agent": "specialist-agent", "output": "passage", "retrieval": True,
            "source_ids": ["DOC-001"]}

    def response(self, items=None, text=REPLY, status="completed"):
        return SimpleNamespace(
            status=status, output_text=text, model_dump=lambda: {"output": [] if items is None else items},
        )

    def tool_reply(self, receipt=None, tool=TOOL, call_id="call-1"):
        items = [{"type": "function_call", "name": tool, "call_id": "call-1"}]
        if receipt is not False:
            items.append({"type": "function_call_output", "call_id": call_id,
                          "output": json.dumps(self.GOOD if receipt is None else receipt)})
        return self.response(items)

    def run_check(self, response, tool=TOOL, agent=None):
        client = MagicMock()
        create = client.get_openai_client.return_value.__enter__.return_value.responses.create
        create.return_value = response
        output = io.StringIO()
        error = None
        with redirect_stdout(output):
            try:
                smoke_test(client, "basic-responses-agent", "Check tool delegation", tool, agent)
            except RuntimeError as raised:
                error = raised
        return create.call_count, output.getvalue(), error

    def test_successful_tool_call_passes_without_printing_reply_text(self):
        calls, output, error = self.run_check(self.tool_reply(), agent="specialist-agent")
        self.assertIsNone(error)
        self.assertEqual(calls, 1)
        self.assertIn(f"Smoke test passed: {self.TOOL}", output)
        self.assertNotIn(self.REPLY, output)

    def test_invalid_or_missing_tool_calls_fail_closed_in_one_attempt(self):
        two_calls = self.tool_reply()
        two_calls = self.response(two_calls.model_dump()["output"] * 2)
        failures = {
            "missing call": self.response(),
            "wrong tool": self.tool_reply(tool="other_tool"),
            "two calls": two_calls,
            "no receipt": self.tool_reply(receipt=False),
            "unmatched receipt": self.tool_reply(call_id="unrelated"),
            "invalid receipt": self.tool_reply(receipt={"status": "failed"}),
            "no passages": self.tool_reply({**self.GOOD, "source_ids": []}),
            "not completed": self.response(status="failed"),
            "empty reply": self.response(text=" "),
        }
        for name, response in failures.items():
            with self.subTest(failure=name):
                calls, output, error = self.run_check(response)
                self.assertIsInstance(error, RuntimeError)
                self.assertEqual(calls, 1)
                self.assertNotIn("Smoke test passed", output)

    def test_wrong_agent_fails_closed(self):
        calls, _, error = self.run_check(self.tool_reply(), agent="different-agent")
        self.assertRegex(str(error), "unexpected agent")
        self.assertEqual(calls, 1)


class SpecialistPreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = MagicMock()
        self.profile = AgentProfile(Path("."), "coordinator", "description", "instructions", "", (
            ("review", "inspect", "specialist"),
            ("review again", "inspect", "specialist"),
        ))
        self.rule = SimpleNamespace(agent_version="1", traffic_percentage=100)
        self.endpoint = SimpleNamespace(
            protocol_configuration=SimpleNamespace(responses=SimpleNamespace()),
            version_selector=SimpleNamespace(version_selection_rules=[self.rule]),
        )
        self.client.agents.get.return_value.agent_endpoint = self.endpoint
        self.client.agents.get_version.return_value = {"status": "active"}

    def test_checks_each_dependency_once_without_mutations(self) -> None:
        verify_specialist_endpoints(self.client, self.profile, "coordinator")
        self.assertEqual([call[0] for call in self.client.agents.mock_calls], ["get", "get_version"])
        self.client.agents.get.assert_called_once_with(agent_name="specialist")
        self.client.agents.get_version.assert_called_once_with(agent_name="specialist", agent_version="1")

    def test_rejects_missing_or_unrouted_responses_endpoint(self) -> None:
        for endpoint in (None, SimpleNamespace(), SimpleNamespace(
            protocol_configuration=SimpleNamespace(responses=None),
            version_selector=self.endpoint.version_selector,
        )):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(RuntimeError, "Responses endpoint"):
                self.client.agents.get.return_value.agent_endpoint = endpoint
                verify_specialist_endpoints(self.client, self.profile, "coordinator")

    def test_rejects_invalid_traffic_rules(self) -> None:
        for percentage in (None, True, -1, 0, 50, 101, float("nan")):
            with self.subTest(percentage=percentage), self.assertRaises(RuntimeError):
                self.rule.traffic_percentage = percentage
                verify_specialist_endpoints(self.client, self.profile, "coordinator")

    def test_rejects_inactive_or_missing_versions(self) -> None:
        self.client.agents.get_version.return_value = {"status": "creating"}
        with self.assertRaisesRegex(RuntimeError, "not active"):
            verify_specialist_endpoints(self.client, self.profile, "coordinator")
        self.client.agents.get_version.return_value = {"status": "active", "draft": True}
        with self.assertRaisesRegex(RuntimeError, "not active"):
            verify_specialist_endpoints(self.client, self.profile, "coordinator")
        self.rule.agent_version = None
        with self.assertRaisesRegex(RuntimeError, "unversioned"):
            verify_specialist_endpoints(self.client, self.profile, "coordinator")

    def test_checks_all_routed_versions_but_not_unrouted_versions(self) -> None:
        self.rule.traffic_percentage = 60
        self.endpoint.version_selector.version_selection_rules.extend([
            SimpleNamespace(agent_version="2", traffic_percentage=40),
            SimpleNamespace(agent_version="3", traffic_percentage=0),
        ])
        verify_specialist_endpoints(self.client, self.profile, "coordinator")
        self.assertEqual(self.client.agents.get_version.call_count, 2)

    def test_rejects_self_delegation_and_propagates_read_failure(self) -> None:
        with self.assertRaisesRegex(ValueError, "own endpoint"):
            verify_specialist_endpoints(self.client, self.profile, "specialist")
        self.client.agents.get.assert_not_called()
        self.client.agents.get.side_effect = RuntimeError("access denied")
        with self.assertRaisesRegex(RuntimeError, "access denied"):
            verify_specialist_endpoints(self.client, self.profile, "coordinator")


class RecoveryPreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = MagicMock()
        self.client.agents.get_version.return_value = {"status": "active"}
        self.rule = SimpleNamespace(agent_version="1", traffic_percentage=100)
        self.endpoint = SimpleNamespace(
            version_selector=SimpleNamespace(version_selection_rules=[self.rule]),
        )

    def test_checks_only_positive_traffic_versions_once(self):
        self.endpoint.version_selector.version_selection_rules = [
            SimpleNamespace(agent_version="1", traffic_percentage=30),
            SimpleNamespace(agent_version="1", traffic_percentage=30),
            SimpleNamespace(agent_version="2", traffic_percentage=40),
            SimpleNamespace(agent_version="3", traffic_percentage=0),
        ]
        verify_recovery_targets(self.client, "agent", self.endpoint)
        self.assertEqual(
            [call.kwargs["agent_version"] for call in self.client.agents.get_version.call_args_list],
            ["1", "2"],
        )

    def test_rejects_inactive_draft_or_malformed_version_details(self):
        for details in ({"status": "creating"}, {"status": "failed"}, {}, {"status": "active", "draft": True},
                        {"status": "active", "draft": None}, {"status": "active", "draft": "false"}):
            with self.subTest(details=details), self.assertRaisesRegex(RuntimeError, "not an active release"):
                self.client.agents.get_version.return_value = details
                verify_recovery_targets(self.client, "agent", self.endpoint)

    def test_rejects_unsupported_or_incomplete_traffic_rules(self):
        for percentage in (None, True, -1, 0, 50, 101, float("nan"), float("inf")):
            with self.subTest(percentage=percentage), self.assertRaisesRegex(RuntimeError, "Recovery route"):
                self.rule.traffic_percentage = percentage
                verify_recovery_targets(self.client, "agent", self.endpoint)
        self.client.agents.get_version.assert_not_called()

    def test_rejects_symbolic_or_missing_routes_before_version_reads(self):
        for version in ("@latest", None, ""):
            with self.subTest(version=version), self.assertRaisesRegex(RuntimeError, "Pin the existing"):
                self.rule.agent_version = version
                verify_recovery_targets(self.client, "agent", self.endpoint)
        self.client.agents.get_version.assert_not_called()

    def test_version_read_failures_are_not_treated_as_usable_recovery(self):
        self.client.agents.get_version.side_effect = RuntimeError("unavailable")
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            verify_recovery_targets(self.client, "agent", self.endpoint)


class DeploymentRollbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = MagicMock()
        self.client.agents.get_version.return_value = {"status": "active"}
        self.original = self.route("1")
        self.attempted = self.route("2")
        self.client.agents.get.return_value.agent_endpoint = self.attempted
        self.client.agents.update_details.side_effect = self.restore

    def route(self, version):
        return SimpleNamespace(
            version_selector=SimpleNamespace(
                version_selection_rules=[SimpleNamespace(agent_version=version, traffic_percentage=100)]
            ),
            protocol_configuration=SimpleNamespace(responses=SimpleNamespace()),
            authorization_schemes=["original"],
        )

    def restore(self, **kwargs):
        self.client.agents.get.return_value.agent_endpoint = kwargs["agent_endpoint"]

    def test_deletes_only_after_restoration_and_route_read(self) -> None:
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.assertEqual(
            [call[0] for call in self.client.agents.mock_calls],
            ["get", "get_version", "get", "update_details", "get", "get_version", "get", "delete_version"],
        )
        self.assertEqual(self.client.agents.get.return_value.agent_endpoint, self.original)

    def test_failed_restore_retains_candidate(self) -> None:
        self.client.agents.update_details.side_effect = RuntimeError("unavailable")
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.client.agents.delete_version.assert_not_called()

    def test_stale_route_retains_candidate(self) -> None:
        self.original.version_selector.version_selection_rules[0].agent_version = "2"
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.client.agents.delete_version.assert_not_called()

    def test_failed_route_read_retains_candidate(self) -> None:
        self.client.agents.get.side_effect = RuntimeError("unavailable")
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_first_deployment_without_route_retains_candidate(self) -> None:
        self.client.agents.get.return_value.agent_endpoint = self.original
        cleanup_failed_version(self.client, "agent", "2", None, self.attempted)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_failed_build_preserves_existing_route(self) -> None:
        self.client.agents.get.return_value.agent_endpoint = self.original
        cleanup_failed_version(self.client, "agent", "2", self.original, None)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.get_version.assert_called_once_with(agent_name="agent", agent_version="1")
        self.client.agents.delete_version.assert_called_once()

    def test_failed_first_build_without_previous_route_retains_candidate(self):
        self.client.agents.get.return_value.agent_endpoint = self.original
        cleanup_failed_version(self.client, "agent", "2", None, None)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_changed_route_before_promotion_retains_candidate(self):
        self.client.agents.get.return_value.agent_endpoint = self.route("3")
        cleanup_failed_version(self.client, "agent", "2", self.original, None)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_failed_promotion_that_left_original_route_does_not_restore_it(self):
        self.client.agents.get.return_value.agent_endpoint = self.original
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_called_once()

    def test_changed_route_or_endpoint_configuration_is_not_overwritten(self):
        changed_authorization = deepcopy(self.attempted)
        changed_authorization.authorization_schemes = ["different"]
        changed_protocol = deepcopy(self.attempted)
        changed_protocol.protocol_configuration.responses = SimpleNamespace(extra=True)
        for endpoint in (self.route("3"), self.route("@latest"), changed_authorization, changed_protocol):
            with self.subTest(endpoint=endpoint):
                self.client.reset_mock()
                self.client.agents.get.return_value.agent_endpoint = endpoint
                cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
                self.client.agents.update_details.assert_not_called()
                self.client.agents.delete_version.assert_not_called()

    def test_restore_must_read_back_the_exact_original_endpoint(self):
        for endpoint in (self.attempted, self.route("3")):
            with self.subTest(endpoint=endpoint):
                self.client.reset_mock()
                self.client.agents.get.return_value.agent_endpoint = self.attempted
                self.client.agents.update_details.side_effect = (
                    lambda endpoint=endpoint, **kwargs: setattr(
                        self.client.agents.get.return_value, "agent_endpoint", endpoint,
                    )
                )
                cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
                self.client.agents.update_details.assert_called_once()
                self.client.agents.delete_version.assert_not_called()

    def test_unexpected_attempted_route_never_authorizes_restoration(self):
        cleanup_failed_version(self.client, "agent", "2", self.original, self.route("3"))
        self.client.agents.get.assert_not_called()
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_inactive_or_unconfirmed_recovery_never_overwrites_the_candidate(self):
        for details in ({"status": "failed"}, {"status": "active", "draft": True}, {}):
            with self.subTest(details=details):
                self.client.reset_mock()
                self.client.agents.get.return_value.agent_endpoint = self.attempted
                self.client.agents.get_version.return_value = details
                output = io.StringIO()
                with redirect_stdout(output):
                    cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
                self.assertIn("recovery status or cleanup incomplete", output.getvalue())
                self.client.agents.update_details.assert_not_called()
                self.client.agents.delete_version.assert_not_called()

    def test_route_changed_while_checking_recovery_is_not_overwritten(self):
        self.client.agents.get.side_effect = [
            SimpleNamespace(agent_endpoint=self.attempted),
            SimpleNamespace(agent_endpoint=self.route("3")),
        ]
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_route_changed_after_recovery_status_checks_prevents_candidate_deletion(self):
        self.client.agents.get.side_effect = [
            SimpleNamespace(agent_endpoint=self.attempted),
            SimpleNamespace(agent_endpoint=self.attempted),
            SimpleNamespace(agent_endpoint=self.original),
            SimpleNamespace(agent_endpoint=self.attempted),
        ]
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.client.agents.update_details.assert_called_once()
        self.client.agents.delete_version.assert_not_called()

    def test_route_changed_after_unpromoted_cleanup_check_prevents_candidate_deletion(self):
        self.client.agents.get.side_effect = [
            SimpleNamespace(agent_endpoint=self.original),
            SimpleNamespace(agent_endpoint=self.attempted),
        ]
        cleanup_failed_version(self.client, "agent", "2", self.original, None)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_recovery_that_becomes_inactive_after_restore_retains_the_candidate(self):
        self.client.agents.get_version.side_effect = [{"status": "active"}, {"status": "failed"}]
        cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.assertEqual(self.client.agents.get.return_value.agent_endpoint, self.original)
        self.client.agents.update_details.assert_called_once()
        self.client.agents.delete_version.assert_not_called()

    def test_failed_recovery_status_read_retains_candidate_without_exposing_error(self):
        self.client.agents.get_version.side_effect = RuntimeError("private service detail")
        output = io.StringIO()
        with redirect_stdout(output):
            cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
        self.assertIn("recovery status or cleanup incomplete", output.getvalue())
        self.assertNotIn("private service detail", output.getvalue())
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()

    def test_symbolic_routes_never_authorize_candidate_deletion(self):
        for version in ("@latest", "@unknown", None, ""):
            with self.subTest(version=version):
                self.original.version_selector.version_selection_rules[0].agent_version = version
                self.client.agents.delete_version.reset_mock()
                self.assertFalse(concrete_route(self.original))
                cleanup_failed_version(self.client, "agent", "2", self.original, self.attempted)
                self.client.agents.update_details.assert_not_called()
                self.client.agents.delete_version.assert_not_called()


class RouteVerificationTests(unittest.TestCase):
    def test_requires_exact_active_responses_route(self):
        client = MagicMock()
        rule = SimpleNamespace(agent_version="2", traffic_percentage=100)
        endpoint = SimpleNamespace(
            version_selector=SimpleNamespace(version_selection_rules=[rule]),
            protocol_configuration=SimpleNamespace(responses=SimpleNamespace()),
        )
        client.agents.get.return_value.agent_endpoint = endpoint
        client.agents.get_version.return_value = {"status": "active"}
        verify_route(client, "agent", "2")
        for version, percentage in (("@latest", 100), ("1", 100), ("2", 50), ("2", True)):
            with self.subTest(version=version, percentage=percentage), self.assertRaises(RuntimeError):
                rule.agent_version, rule.traffic_percentage = version, percentage
                verify_route(client, "agent", "2")
        rule.agent_version, rule.traffic_percentage = "2", 100
        client.agents.get_version.return_value = {"status": "creating"}
        with self.assertRaisesRegex(RuntimeError, "not active"):
            verify_route(client, "agent", "2")
        client.agents.get_version.return_value = {"status": "active", "draft": True}
        with self.assertRaisesRegex(RuntimeError, "not active"):
            verify_route(client, "agent", "2")


if __name__ == "__main__":
    unittest.main()