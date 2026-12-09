import asyncio
import inspect
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zipfile import ZipFile

from agent_package import runtime_package
from agent_runtime.demo_tools import TEMPLATE_IDS, create_demo_tools
from agent_runtime.main import DEMO_POLICY, build_agent, demo_policy, read_configuration
from agent_templates import TEMPLATES

SAMPLE_LOOKUPS = {
    "customer-support-escalation": [
        ("lookup_support_account", "ACCT-DEMO-4091"), ("lookup_escalation_policy", "POL-DEMO-ESCALATION"),
    ],
    "finance-contract-control": [
        ("lookup_vendor_contract", "MSA-DEMO-310"), ("lookup_approval_matrix", "FIN-DEMO-CTRL"),
    ],
    "field-ops-copilot": [
        ("lookup_field_asset", "ASSET-DEMO-410"), ("lookup_safety_checklist", "PROC-DEMO-LOTO-04"),
    ],
}
NATURAL_SAMPLE_LOOKUPS = {
    "customer-support-escalation": [
        ("lookup_support_account", "Northwind Logistics", "ACCT-DEMO-4091"),
        ("lookup_escalation_policy", "default", "POL-DEMO-ESCALATION"),
    ],
    "finance-contract-control": [
        ("lookup_vendor_contract", "Meridian Cloud Advisory", "MSA-DEMO-310"),
        ("lookup_approval_matrix", "default", "FIN-DEMO-CTRL"),
    ],
    "field-ops-copilot": [
        ("lookup_field_asset", "Chilled-Water Pump #4", "ASSET-DEMO-410"),
        ("lookup_safety_checklist", "default", "PROC-DEMO-LOTO-04"),
    ],
}
CALCULATOR_JOBS = {
    "customer-support-escalation": "calculate_sla_elapsed",
    "finance-contract-control": "calculate_control_math",
    "field-ops-copilot": "calculate_inspection_window",
}


def environment(template="document-intake"):
    return {
        "FOUNDRY_PROJECT_ENDPOINT": "https://fictional.services.ai.azure.com/api/projects/demo",
        "FOUNDRY_MODEL_NAME": "fictional-model", "AGENT_NAME": "lab-demo-fictional",
        "AGENT_INSTRUCTIONS": "Summarize only the supplied fictional text.",
        "DEMO_TEMPLATE_ID": template, "AGENT_STORE_RESPONSES": "false",
    }


class RuntimeTests(unittest.TestCase):
    def test_text_jobs_have_no_tools_and_sample_tools_are_read_only(self):
        for identifier in TEMPLATE_IDS:
            with self.subTest(identifier=identifier):
                tools = create_demo_tools(identifier, "lab-demo-fictional")
                expected = (3 if identifier in CALCULATOR_JOBS
                            else 2 if identifier in SAMPLE_LOOKUPS else 0)
                self.assertEqual(len(tools), expected)
                self.assertTrue(all("read-only" in tool.__doc__.lower() for tool in tools))
                self.assertTrue(all("sample data" not in tool.__doc__.lower() for tool in tools))

    def test_every_identifier_in_each_sample_resolves_to_a_simulated_receipt(self):
        for template, calls in SAMPLE_LOOKUPS.items():
            tools = {tool.__name__: tool for tool in create_demo_tools(template, "lab-demo-fictional")}
            expected = {call[0] for call in calls}
            if template in CALCULATOR_JOBS:
                expected.add(CALCULATOR_JOBS[template])
            self.assertEqual(set(tools), expected)
            for name, *arguments in calls:
                with self.subTest(template=template, tool=name, arguments=arguments):
                    result = json.loads(tools[name](*arguments))
                    self.assertEqual((result["status"], result["agent"], result["simulation"]),
                                     ("succeeded", "lab-demo-fictional", True))
                    self.assertTrue(result["output"].startswith("Read-only lookup."))
                    self.assertIn(arguments[-1], result["output"])
                    self.assertNotIn("Example only", result["output"])
                    self.assertEqual(tools[name](*[f"  {item.lower()} " for item in arguments]), tools[name](*arguments))
            sample_text = TEMPLATES[template]["sample_input"]
            for name, query, expected_id in NATURAL_SAMPLE_LOOKUPS[template]:
                with self.subTest(template=template, tool=name, natural_query=query):
                    if query != "default":
                        self.assertIn(query, sample_text)
                    self.assertEqual(tools[name](query), tools[name](expected_id))

    def test_simulated_results_have_receipts_bound_to_actual_runtime_name(self):
        account, policy, _calc = create_demo_tools("customer-support-escalation", "lab-demo-fictional")
        for tool, identifier in ((account, "ACCT-DEMO-4091"), (policy, "POL-DEMO-ESCALATION")):
            result = json.loads(tool(identifier))
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["agent"], "lab-demo-fictional")
            self.assertTrue(result["simulation"])
            self.assertTrue(result["output"].startswith("Read-only lookup."))
            self.assertIn("No external system was contacted or changed", result["output"])
            self.assertIn(identifier, result["output"])
        self.assertIn("Northwind Logistics", json.loads(account("ACCT-DEMO-4091"))["output"])

    def test_unknown_ids_and_unsupported_templates_do_not_fake_success(self):
        for template, name in (("unknown", "demo-agent"), ("document-intake", ""), ("customer-support-escalation", "bad/name")):
            with self.subTest(template=template, name=name), self.assertRaises(ValueError):
                create_demo_tools(template, name)
        for template in SAMPLE_LOOKUPS:
            for tool in create_demo_tools(template, "demo-agent"):
                width = len(inspect.signature(tool).parameters)
                for identifier in ("unknown", "", "../secret", None):
                    with self.subTest(tool=tool.__name__, identifier=identifier), self.assertRaises(ValueError):
                        tool(*[identifier] * width)

    def test_lookup_results_are_read_only_and_deterministic(self):
        tools = create_demo_tools("customer-support-escalation", "demo-agent")
        first = tools[0]("ACCT-DEMO-4091")
        result = json.loads(first)
        result["output"] = "Changed outside the tool"
        self.assertEqual(tools[0]("ACCT-DEMO-4091"), first)

    def test_configuration_is_required_bounded_and_never_stores_responses(self):
        config = environment()
        self.assertEqual(read_configuration(config)["DEMO_TEMPLATE_ID"], "document-intake")
        for key in ("FOUNDRY_PROJECT_ENDPOINT", "FOUNDRY_MODEL_NAME", "AGENT_NAME", "AGENT_INSTRUCTIONS", "DEMO_TEMPLATE_ID"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                read_configuration({**config, key: ""})
        for values in (
            {"DEMO_TEMPLATE_ID": "unknown"}, {"AGENT_INSTRUCTIONS": "x" * 6001},
            {"AGENT_STORE_RESPONSES": "true"}, {"FOUNDRY_PROJECT_ENDPOINT": "http://untrusted.test"},
            {"FOUNDRY_PROJECT_ENDPOINT": "https://fictional.services.ai.azure.com/api/projects/demo?token=invalid"},
            {"AGENT_INCLUDE_ENCRYPTED_REASONING": "TRUE"}, {"AGENT_INCLUDE_ENCRYPTED_REASONING": ""},
            {"AGENT_INCLUDE_ENCRYPTED_REASONING": True}, {"AGENT_INCLUDE_ENCRYPTED_REASONING": None},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                read_configuration({**config, **values})
        self.assertIn("SAMPLE DATA", DEMO_POLICY)
        self.assertIn("not an executed action", DEMO_POLICY)
        self.assertIs(read_configuration(config)["AGENT_INCLUDE_ENCRYPTED_REASONING"], False)
        self.assertIs(read_configuration({
            **config, "AGENT_INCLUDE_ENCRYPTED_REASONING": "true",
        })["AGENT_INCLUDE_ENCRYPTED_REASONING"], True)

    def test_real_sdk_agent_uses_fixed_policy_and_template_tool_set(self):
        from agent_framework import Agent
        from agent_framework.foundry import FoundryChatClient

        credential = MagicMock()
        for identifier in ("document-intake", "customer-support-escalation", "finance-contract-control", "field-ops-copilot"):
            with self.subTest(identifier=identifier), patch(
                "agent_framework.foundry.FoundryChatClient", wraps=FoundryChatClient,
            ) as client, patch("agent_framework.Agent", wraps=Agent) as constructor:
                agent = build_agent(credential, environment(identifier))
                self.assertIsInstance(agent, Agent)
                self.assertEqual(client.call_args.kwargs["model"], "fictional-model")
                self.assertEqual(client.call_args.kwargs["credential"], credential)
                options = constructor.call_args.kwargs
                self.assertTrue(options["instructions"].startswith(demo_policy(identifier)))
                self.assertIn(environment()["AGENT_INSTRUCTIONS"], options["instructions"])
                self.assertEqual(options["default_options"], {"store": False})
                self.assertEqual(len(options["tools"]), 0 if identifier == "document-intake" else 3)
        credential.get_token.assert_not_called()

    def test_encrypted_reasoning_is_only_added_to_tool_enabled_agents(self):
        from agent_framework import Agent

        credential = MagicMock()
        for template, flag, expected in (
            ("prompt-only", "true", {"store": False}),
            ("document-intake", "true", {"store": False}),
            ("customer-support-escalation", "false", {"store": False}),
            ("customer-support-escalation", "true", {"store": False, "include": ["reasoning.encrypted_content"]}),
        ):
            with self.subTest(template=template, flag=flag), patch("agent_framework.Agent", wraps=Agent) as constructor:
                build_agent(credential, {**environment(template), "AGENT_INCLUDE_ENCRYPTED_REASONING": flag})
                self.assertEqual(constructor.call_args.kwargs["default_options"], expected)

    def test_prompt_only_runtime_uses_exact_reviewed_text_without_tools(self):
        reviewed = "\n Summarize only the fictional notice.\n"
        credential = MagicMock()
        with patch("agent_framework.Agent") as constructor:
            build_agent(credential, {**environment("prompt-only"), "AGENT_INSTRUCTIONS": reviewed})
        options = constructor.call_args.kwargs
        self.assertEqual(options["tools"], [])
        self.assertEqual(options["instructions"], demo_policy("prompt-only") + reviewed)
        self.assertIn("Give the answer once; do not repeat the same content within a response.",
                      options["instructions"][:-len(reviewed)])
        credential.get_token.assert_not_called()

    def test_real_sdk_hosted_requests_respect_encrypted_reasoning_opt_in(self):
        from agent_framework import Message

        async def exercise():
            credential = MagicMock()
            config = {**environment("customer-support-escalation"), "FOUNDRY_MODEL_NAME": "model-router"}
            agent = build_agent(credential, config)
            response = MagicMock(
                id="response_1", model="fixture", created_at=1000000000, metadata={}, output_parsed=None,
                output=[], usage=None, finish_reason=None, conversation=None, status="completed",
            )
            raw_response = MagicMock(headers={})
            raw_response.parse.return_value = response
            try:
                target = agent.client.client.responses.with_raw_response
                with patch.object(target, "create", new_callable=AsyncMock, return_value=raw_response) as create:
                    await agent.run("Summarize the sample request.")
                    request = create.await_args.kwargs
                    self.assertEqual(request["model"], "model-router")
                    self.assertIs(request["store"], False)
                    self.assertTrue(request["tools"])
                    self.assertNotIn("reasoning.encrypted_content", request.get("include") or [])

                    await agent.client.get_response(
                        [Message("user", ["Summarize the sample request."])],
                        options={"store": False, "include": ["reasoning.encrypted_content"]},
                    )
                    self.assertIn("reasoning.encrypted_content", create.await_args.kwargs["include"])
                    self.assertEqual(create.await_count, 2)
            finally:
                await agent.client.close()
            credential.get_token.assert_not_called()

        asyncio.run(exercise())

    def test_encrypted_reasoning_is_replayed_through_a_stateless_tool_loop(self):
        from openai.types.responses import ResponseFunctionToolCall, ResponseReasoningItem

        async def exercise():
            credential = MagicMock()
            agent = build_agent(credential, {
                **environment("customer-support-escalation"), "AGENT_INCLUDE_ENCRYPTED_REASONING": "true",
            })
            reason = ResponseReasoningItem(id="rs_1", type="reasoning", summary=[],
                                           encrypted_content="opaque-synthetic")
            call = ResponseFunctionToolCall(type="function_call", id="fc_1", call_id="call_1",
                                            name="lookup_support_account", arguments='{"account_id":"ACCT-DEMO-4091"}',
                                            status="completed")

            def raw(identifier, output):
                response = MagicMock(id=identifier, model="fixture", created_at=1000000000, metadata={},
                                     output_parsed=None, output=output, usage=None, finish_reason=None,
                                     conversation=None, status="completed")
                result = MagicMock(headers={})
                result.parse.return_value = response
                return result

            try:
                target = agent.client.client.responses.with_raw_response
                with patch.object(target, "create", new_callable=AsyncMock,
                                  side_effect=[raw("response_1", [reason, call]), raw("response_2", [])]) as create:
                    await agent.run("Review ACCT-DEMO-4091.")
                    self.assertEqual(create.await_count, 2)
                    for request in create.await_args_list:
                        self.assertIs(request.kwargs["store"], False)
                        self.assertEqual(request.kwargs["include"], ["reasoning.encrypted_content"])
                    replay = create.await_args_list[1].kwargs["input"]
                    self.assertTrue(any(item.get("type") == "reasoning"
                                        and item.get("encrypted_content") == "opaque-synthetic" for item in replay))
                    self.assertTrue(any(item.get("type") == "function_call_output"
                                        and item.get("call_id") == "call_1" for item in replay))
            finally:
                await agent.client.close()
            credential.get_token.assert_not_called()

        asyncio.run(exercise())

    def test_calculator_policy_does_not_change_other_agents(self):
        for identifier in CALCULATOR_JOBS:
            with self.subTest(identifier=identifier):
                policy = demo_policy(identifier)
                self.assertIn("local read-only lookup and arithmetic tools", policy)
                self.assertIn("do not lecture the user about sample data", policy)
                # Keep per-template policy concise without duplicating multi-sentence task instructions.
                self.assertLess(len(policy) - len(DEMO_POLICY), 400)
        support_policy = demo_policy("customer-support-escalation")
        self.assertIn("calculate_sla_elapsed", support_policy)
        self.assertIn("conflicts", support_policy)
        self.assertIn("UNSENT DRAFT", support_policy)
        finance_policy = demo_policy("finance-contract-control")
        self.assertIn("calculate_control_math", finance_policy)
        self.assertIn("legal advice", finance_policy)
        self.assertIn("UNSENT DRAFT", finance_policy)
        field_policy = demo_policy("field-ops-copilot")
        self.assertIn("calculate_inspection_window", field_policy)
        self.assertIn("power shutoff", field_policy)
        self.assertIn("protective gear", field_policy)
        self.assertNotIn("LOTO", field_policy)
        self.assertNotIn("PPE", field_policy)
        self.assertIn("date_conflict", field_policy)
        self.assertIn("UNSENT DRAFT", field_policy)
        for identifier in TEMPLATE_IDS - set(CALCULATOR_JOBS):
            self.assertEqual(demo_policy(identifier), DEMO_POLICY)

    def test_stateless_reasoning_compaction_recovers_multi_turn_tool_loop_without_encrypted_content(self):
        from agent_framework import Message
        from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
        from openai.types.responses.response_reasoning_item import ResponseReasoningItem, Summary

        env = {
            **environment("customer-support-escalation"),
            "FOUNDRY_MODEL_NAME": "model-router",
            "AGENT_STORE_RESPONSES": "false",
            "AGENT_INCLUDE_ENCRYPTED_REASONING": "false",
        }
        # Round 1 mimics model-router choosing a reasoning model without encrypted_content + function_call.
        reason = ResponseReasoningItem(
            id="rs_unencrypted_1",
            type="reasoning",
            summary=[Summary(type="summary_text", text="Look up ACCT-DEMO-4091 first")],
        )
        call = ResponseFunctionToolCall(
            id="fc_1",
            call_id="call_1",
            name="lookup_support_account",
            arguments='{"account_id":"ACCT-DEMO-4091"}',
            type="function_call",
            status="completed",
        )
        reply_msg = ResponseOutputMessage(
            id="msg_turn2_2",
            role="assistant",
            status="completed",
            type="message",
            content=[ResponseOutputText(
                type="output_text",
                text="Northwind Logistics is Enterprise Premier; VP Customer Success decides credits over $500.",
                annotations=[],
            )],
        )

        def raw(identifier, output):
            response = MagicMock(
                id=identifier, model="o4-mini", created_at=1000000000, metadata={},
                output_parsed=None, output=output, usage=None, finish_reason=None,
                conversation=None, status="completed",
            )
            result = MagicMock(headers={})
            result.parse.return_value = response
            return result

        async def exercise():
            credential = MagicMock()
            agent = build_agent(credential, env)
            try:
                target = agent.client.client.responses.with_raw_response
                with patch.object(
                    target, "create", new_callable=AsyncMock,
                    side_effect=[raw("resp_turn2_1", [reason, call]), raw("resp_turn2_2", [reply_msg])],
                ) as create:
                    history = [
                        Message("user", ["Hi, checking on Northwind Logistics ACCT-DEMO-4091."]),
                        Message("assistant", ["Sure — what question do you have on Northwind Logistics?"]),
                        Message("user", ["Can we approve a $750 credit today?"]),
                    ]
                    reply = await agent.run(history)
                    self.assertIn("VP Customer Success", str(reply))
                    self.assertEqual(create.await_count, 2)
                    self.assertIs(create.await_args_list[0].kwargs["store"], False)
                    self.assertIs(create.await_args_list[1].kwargs["store"], False)
                    replay = create.await_args_list[1].kwargs["input"]
                    self.assertFalse(any(isinstance(item, dict) and item.get("type") == "reasoning" for item in replay))
                    self.assertFalse(any(isinstance(item, dict) and item.get("type") == "function_call" for item in replay))
                    self.assertTrue(any(
                        "Northwind Logistics" in json.dumps(item) and "lookup_support_account" in json.dumps(item)
                        for item in replay
                    ))
            finally:
                await agent.client.close()
            credential.get_token.assert_not_called()

        asyncio.run(exercise())

    def test_packaged_tools_calculate_without_access_to_the_workbench(self):
        demo_tools_path = Path(__file__).resolve().parents[1] / "agent_runtime" / "demo_tools.py"
        self.assertLessEqual(len(demo_tools_path.read_bytes()), 65536)
        package, _ = runtime_package()
        with tempfile.TemporaryDirectory() as directory:
            with ZipFile(io.BytesIO(package)) as archive:
                archive.extractall(directory)
            script = (
                "import json, sys; sys.path.insert(0, sys.argv[1]); "
                "from demo_tools import create_demo_tools; "
                "sla = next(t for t in create_demo_tools('customer-support-escalation', 'demo-agent') "
                "if t.__name__ == 'calculate_sla_elapsed'); "
                "receipt = json.loads(sla('2027-05-14 02:00 UTC', '2027-05-14 09:30 UTC')); "
                "result = json.loads(receipt['output'].split('\\n', 1)[1]); "
                "assert result['elapsed_minutes'] == 450 and result['hours_and_minutes'] == '7h 30m'; "
                "ctrl = next(t for t in create_demo_tools('finance-contract-control', 'demo-agent') "
                "if t.__name__ == 'calculate_control_math'); "
                "receipt = json.loads(ctrl(json.dumps({'lines': [{'label': 'L1', 'quantity': '2', "
                "'billed_unit_price': '$10.00', 'printed_amount': '$20.00', 'contracted_unit_price': '$8.00', "
                "'contracted_quantity': '2'}], 'printed_invoice_total': '$20.00'}))); "
                "result = json.loads(receipt['output'].split('\\n', 1)[1]); "
                "assert result['total_variance_vs_printed'] == '$4.00'; "
                "field = next(t for t in create_demo_tools('field-ops-copilot', 'demo-agent') "
                "if t.__name__ == 'calculate_inspection_window'); "
                "receipt = json.loads(field('2027-02-01', '2027-05-14', '90')); "
                "result = json.loads(receipt['output'].split('\\n', 1)[1]); "
                "assert result['days_since_service'] == 102 and result['overdue_days'] == 12 "
                "and result['status'] == 'overdue'"
            )
            result = subprocess.run([sys.executable, "-I", "-c", script, directory],
                                    cwd=directory, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_support_escalation_lookups_and_sla_elapsed_calculator(self):
        tools = {tool.__name__: tool for tool in create_demo_tools("customer-support-escalation", "demo-agent")}
        for account_id, expected_name in (("ACCT-DEMO-4091", "Northwind Logistics"),
                                          ("ACCT-DEMO-4092", "Harborview Supply")):
            receipt = json.loads(tools["lookup_support_account"](account_id))
            record = json.loads(receipt["output"].split("\n", 1)[1])
            self.assertEqual(record["account_name"], expected_name)
        policy = json.loads(json.loads(tools["lookup_escalation_policy"]("POL-DEMO-ESCALATION"))["output"].split("\n", 1)[1])
        self.assertEqual(policy["policy_id"], "POL-DEMO-ESCALATION")
        self.assertEqual(len(policy["credit_approval_authority"]), 3)

        calc = tools["calculate_sla_elapsed"]
        for opened, checked, minutes, hours, hm, conflict in (
            ("2027-05-14 02:00", "2027-05-14 09:30", 450, "7.50", "7h 30m", False),
            ("2027-05-14 02:00 UTC", "2027-05-14 09:30 UTC", 450, "7.50", "7h 30m", False),
            ("2027-05-14T03:30Z", "2027-05-14T09:30Z", 360, "6.00", "6h 00m", False),
            ("2027-05-14T03:30:00Z", "2027-05-14T09:30:00Z", 360, "6.00", "6h 00m", False),
            ("2027-05-14 09:30", "2027-05-14 08:00", -90, "-1.50", "-1h 30m", True),
            ("2027-05-14T09:30Z", "2027-05-14T09:30Z", 0, "0.00", "0h 00m", False),
        ):
            with self.subTest(opened=opened, checked=checked):
                receipt = json.loads(calc(opened, checked))
                self.assertEqual((receipt["status"], receipt["agent"], receipt["simulation"]),
                                 ("succeeded", "demo-agent", True))
                result = json.loads(receipt["output"].split("\n", 1)[1])
                self.assertEqual(
                    (result["opened_at"], result["checked_at"], result["elapsed_minutes"],
                     result["elapsed_hours"], result["hours_and_minutes"], result["timestamp_conflict"]),
                    (opened, checked, minutes, hours, hm, conflict),
                )
        for invalid in ("2027-05-14", "2027-02-29 10:00", "2027-05-14 25:00", "2027-05-14 10:60",
                        "2027-05-14T10:00:00+02:00", " 2027-05-14 02:00", "", None, 123, True):
            for arguments in ((invalid, "2027-05-14 09:30"), ("2027-05-14 02:00", invalid)):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    calc(*arguments)

    def test_finance_contract_control_lookups_and_control_math_calculator(self):
        tools = {tool.__name__: tool for tool in create_demo_tools("finance-contract-control", "demo-agent")}
        for contract_id, expected_vendor in (("MSA-DEMO-310", "Meridian Cloud Advisory"),
                                             ("MSA-DEMO-312", "Redwood Analytics Partners")):
            receipt = json.loads(tools["lookup_vendor_contract"](contract_id))
            record = json.loads(receipt["output"].split("\n", 1)[1])
            self.assertEqual(record["vendor"], expected_vendor)
        matrix = json.loads(json.loads(tools["lookup_approval_matrix"]("FIN-DEMO-CTRL"))["output"].split("\n", 1)[1])
        self.assertEqual(matrix["policy_id"], "FIN-DEMO-CTRL")

        calc = tools["calculate_control_math"]
        inv_9042 = {
            "lines": [
                {
                    "label": "Line 1: Senior advisory services",
                    "quantity": "60",
                    "billed_unit_price": "$225.00",
                    "printed_amount": "$13,500.00",
                    "contracted_unit_price": "$200.00",
                    "contracted_quantity": "60",
                },
                {
                    "label": "Line 2: Team enablement workshop",
                    "quantity": "10",
                    "billed_unit_price": "$150.00",
                    "printed_amount": "$1,500.00",
                    "contracted_unit_price": "$150.00",
                    "contracted_quantity": "10",
                },
                {
                    "label": "Line 3: Priority onboarding surcharge",
                    "quantity": "1",
                    "billed_unit_price": "$850.00",
                    "printed_amount": "$850.00",
                    "contracted_unit_price": None,
                    "contracted_quantity": None,
                },
            ],
            "printed_invoice_total": "$16,450.00",
        }
        receipt = json.loads(calc(json.dumps(inv_9042)))
        self.assertEqual((receipt["status"], receipt["agent"], receipt["simulation"]),
                         ("succeeded", "demo-agent", True))
        res = json.loads(receipt["output"].split("\n", 1)[1])
        self.assertEqual(res["line_amount_sum"], "$15,850.00")
        self.assertEqual(res["printed_total_error"], "$600.00")
        self.assertEqual(res["contract_supported_total"], "$13,500.00")
        self.assertEqual(res["total_variance_vs_printed"], "$2,950.00")
        self.assertEqual(res["variance_percent_of_contract"], "21.85%")
        self.assertEqual(res["variance_breakdown"], {
            "printed_total_error": "$600.00",
            "printed_line_errors_sum": "$0.00",
            "rate_variance_sum": "$1,500.00",
            "quantity_variance_sum": "$0.00",
            "uncontracted_fee_sum": "$850.00",
            "component_sum": "$2,950.00",
            "reconciliation_remainder": "$0.00",
        })

        # Combined rate + quantity + printed line error + uncontracted fee must reconcile with $0.00 remainder.
        combined = {
            "lines": [
                {
                    "label": "Over-cap advisory",
                    "quantity": "70",
                    "billed_unit_price": "$225.00",
                    "printed_amount": "$15,800.00",
                    "contracted_unit_price": "$200.00",
                    "contracted_quantity": "60",
                },
                {
                    "label": "Uncontracted fee",
                    "quantity": "1.5",
                    "billed_unit_price": "$10.01",
                    "printed_amount": "$15.02",
                    "contracted_unit_price": None,
                },
            ],
            "printed_invoice_total": "$15,900.00",
        }
        res_combined = json.loads(json.loads(calc(json.dumps(combined)))["output"].split("\n", 1)[1])
        self.assertEqual(res_combined["variance_breakdown"]["reconciliation_remainder"], "$0.00")
        self.assertEqual(res_combined["variance_breakdown"]["rate_variance_sum"], "$1,750.00")
        self.assertEqual(res_combined["variance_breakdown"]["quantity_variance_sum"], "$2,000.00")
        self.assertTrue(any("fractional cent" in warning for warning in res_combined["warnings"]))

        # Missing printed_invoice_total emits a warning and keeps total-dependent fields null.
        no_total = {**inv_9042, "printed_invoice_total": None}
        res_missing = json.loads(json.loads(calc(json.dumps(no_total)))["output"].split("\n", 1)[1])
        self.assertIsNone(res_missing["printed_total_error"])
        self.assertIsNone(res_missing["total_variance_vs_printed"])
        self.assertIsNone(res_missing["variance_percent_of_contract"])
        self.assertIn("printed_invoice_total was not provided", res_missing["warnings"])

        # Reject duplicate keys, NaN/Infinity, oversized inputs, non-string money, bad quantities.
        bad_payloads = [
            '{"lines": [], "lines": []}',
            '{"lines": [{"label": "A", "quantity": "1", "billed_unit_price": "$10", "printed_amount": "$10"}], "printed_invoice_total": NaN}',
            '{"lines": [{"label": "A", "quantity": "1", "billed_unit_price": "$10", "printed_amount": "$10"}], "printed_invoice_total": Infinity}',
            "{" + " " * 20_005 + "}",
            json.dumps({"lines": [{"label": "A", "quantity": "1", "billed_unit_price": 10.0, "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [{"label": "A", "quantity": "sixty", "billed_unit_price": "$10.00", "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [{"label": "A", "quantity": True, "billed_unit_price": "$10.00", "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [{"label": "A", "quantity": "-1", "billed_unit_price": "$10.00", "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [], "printed_invoice_total": "$0.00"}),
        ]
        for bad in bad_payloads:
            with self.subTest(bad=bad[:60]), self.assertRaises(ValueError):
                calc(bad)

    def test_field_ops_copilot_lookups_and_inspection_window_calculator(self):
        tools = {tool.__name__: tool for tool in create_demo_tools("field-ops-copilot", "demo-agent")}
        for asset_id, expected_name, expected_lead in (
            ("ASSET-DEMO-410", "Chilled-Water Pump #4", "Marcus Vance"),
            ("ASSET-DEMO-411", "Backup Transfer Switch #2", "Elena Cho"),
        ):
            receipt = json.loads(tools["lookup_field_asset"](asset_id))
            record = json.loads(receipt["output"].split("\n", 1)[1])
            self.assertEqual(record["asset_name"], expected_name)
            self.assertEqual(record["site_lead"], expected_lead)
        asset_410 = json.loads(json.loads(tools["lookup_field_asset"]("ASSET-DEMO-410"))["output"].split("\n", 1)[1])
        self.assertEqual(asset_410["lockout_point"], "LOTO-B4-480V")
        self.assertEqual(asset_410["max_bearing_temp_f"], 165)
        self.assertEqual(asset_410["pm_interval_days"], 90)

        checklist = json.loads(
            json.loads(tools["lookup_safety_checklist"]("PROC-DEMO-LOTO-04"))["output"].split("\n", 1)[1]
        )
        self.assertEqual(checklist["procedure_id"], "PROC-DEMO-LOTO-04")
        self.assertTrue(checklist["mandatory_gates"])
        self.assertTrue(checklist["human_authority_rules"])

        with self.assertRaisesRegex(ValueError, "available_ids: ASSET-DEMO-410, ASSET-DEMO-411"):
            tools["lookup_field_asset"]("ASSET-UNKNOWN")
        with self.assertRaisesRegex(ValueError, "available_ids: PROC-DEMO-LOTO-04"):
            tools["lookup_safety_checklist"]("PROC-UNKNOWN")

        calc = tools["calculate_inspection_window"]
        for last_service, inspection, interval, elapsed, overdue, remaining, status, conflict in (
            ("2027-02-01", "2027-05-14", "90", 102, 12, 0, "overdue", False),
            ("2027-04-20", "2027-05-14", "90", 24, 0, 66, "within_interval", False),
            ("2027-02-13", "2027-05-14", "90", 90, 0, 0, "within_interval", False),
            ("2027-05-14", "2027-05-14", "90", 0, 0, 90, "within_interval", False),
            ("2028-02-28", "2028-03-01", "30", 2, 0, 28, "within_interval", False),
            ("2027-05-20", "2027-05-14", "90", -6, None, None, "date_conflict", True),
        ):
            with self.subTest(last_service=last_service, inspection=inspection, interval=interval):
                receipt = json.loads(calc(last_service, inspection, interval))
                self.assertEqual((receipt["status"], receipt["agent"], receipt["simulation"]),
                                 ("succeeded", "demo-agent", True))
                result = json.loads(receipt["output"].split("\n", 1)[1])
                self.assertEqual(
                    (result["last_service_date"], result["inspection_date"], result["interval_days"],
                     result["days_since_service"], result["overdue_days"], result["days_remaining"],
                     result["status"], result["date_conflict"]),
                    (last_service, inspection, int(interval), elapsed, overdue, remaining, status, conflict),
                )
                self.assertIn("never clears an asset for operation", result["note"])

        for bad_date in ("20270514", "2027-5-14", "2027-02-29", "2027-04-31", "2027-05-14T00:00:00",
                         " 2027-05-14", "", None, 20270514, True):
            for arguments in ((bad_date, "2027-05-14", "90"), ("2027-02-01", bad_date, "90")):
                with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, "date"):
                    calc(*arguments)
        for bad_interval in ("0", "-10", "090", "90.5", "ninety", "100000", "", None, 90, True):
            with self.subTest(interval=bad_interval), self.assertRaisesRegex(ValueError, "interval_days"):
                calc("2027-02-01", "2027-05-14", bad_interval)

    def test_stream_replace_middleware_prevents_doubled_hosted_output(self):
        from agent_framework import ChatResponseUpdate, Content, ResponseStream
        from agent_framework_foundry_hosting._responses import ResponseEventStream, _OutputItemTracker
        from agent_runtime.main import _dedupe_stream_replace_middleware

        async def collect_text(stream_iter, response_id):
            event_stream = ResponseEventStream(response_id=response_id)
            event_stream.emit_created()
            event_stream.emit_in_progress()
            tracker = _OutputItemTracker(event_stream)
            emitted_deltas = []
            async for update in stream_iter:
                for content in update.contents:
                    async for event in tracker.handle(content, update.message_id):
                        if event.get("type") == "response.output_text.delta":
                            emitted_deltas.append(event["delta"])
            for _ in tracker.close():
                pass
            completed = event_stream.emit_completed()
            output_texts = [
                part["text"]
                for item in completed["response"]["output"]
                if item.get("type") == "message"
                for part in item.get("content", [])
                if part.get("type") == "output_text"
            ]
            return "".join(emitted_deltas), "".join(output_texts)

        async def exercise():
            middleware = _dedupe_stream_replace_middleware()
            full_text = "## Result\nAccount ACCT-DEMO-4091 needs VP Customer Success sign-off."

            def raw_stream():
                async def _gen():
                    yield ChatResponseUpdate(
                        contents=[Content.from_text(full_text[:28], merge_mode="append")],
                        role="assistant",
                        message_id="msg_1",
                    )
                    yield ChatResponseUpdate(
                        contents=[Content.from_text(full_text[28:], merge_mode="append")],
                        role="assistant",
                        message_id="msg_1",
                    )
                    # Mirrors RawOpenAIChatClient._parse_chunk_from_openai on response.output_text.done
                    yield ChatResponseUpdate(
                        contents=[Content.from_text(full_text, merge_mode="replace")],
                        role="assistant",
                        message_id="msg_1",
                    )

                return ResponseStream(_gen())

            # Reproduce the upstream bug without middleware: _OutputItemTracker doubles the reply.
            bug_deltas, bug_output = await collect_text(raw_stream(), "resp_bug")
            self.assertEqual(bug_deltas, full_text + full_text)
            self.assertEqual(bug_output, full_text + full_text)

            async def call_next():
                return None

            context = MagicMock(stream=True, result=raw_stream())
            await middleware.process(context, call_next)
            fixed_deltas, fixed_output = await collect_text(context.result, "resp_1")
            self.assertEqual(fixed_deltas, full_text)
            self.assertEqual(fixed_output, full_text)

            # A standalone merge_mode="replace" chunk with no preceding append deltas is preserved.
            async def replace_only_stream():
                yield ChatResponseUpdate(
                    contents=[Content.from_text("Single non-streamed text.", merge_mode="replace")],
                    role="assistant",
                    message_id="msg_2",
                )

            context2 = MagicMock(stream=True, result=ResponseStream(replace_only_stream()))
            await middleware.process(context2, call_next)
            only_deltas, only_output = await collect_text(context2.result, "resp_2")
            self.assertEqual(only_deltas, "Single non-streamed text.")
            self.assertEqual(only_output, "Single non-streamed text.")

            # Separate consecutive assistant message_ids (multi-round tool calls) with a blank line.
            async def multi_round_stream():
                yield ChatResponseUpdate(
                    contents=[Content.from_text("Checking Northwind Logistics right now.", merge_mode="append")],
                    role="assistant",
                    message_id="msg_round_1",
                )
                yield ChatResponseUpdate(
                    contents=[Content.from_text("Here is what I found.", merge_mode="append")],
                    role="assistant",
                    message_id="msg_round_2",
                )

            context3 = MagicMock(stream=True, result=ResponseStream(multi_round_stream()))
            await middleware.process(context3, call_next)
            multi_deltas, multi_output = await collect_text(context3.result, "resp_3")
            self.assertEqual(multi_deltas, "Checking Northwind Logistics right now.\n\nHere is what I found.")
            self.assertEqual(multi_output, "Checking Northwind Logistics right now.\n\nHere is what I found.")

        asyncio.run(exercise())

    def test_stateless_reasoning_compaction_keeps_active_group_and_items_fallback(self):
        from types import SimpleNamespace
        from agent_framework import Content, Message
        from agent_runtime.main import _compact_unreplayable_stateless_reasoning

        reasoning = Content(type="text_reasoning", text="thinking", protected_data=None)
        reasoning.additional_properties = {"_openai_reasoning_group_id": "grp-1"}
        call = Content.from_function_call(call_id="c1", name="lookup_support_account", arguments={"account_id": "Northwind Logistics"})
        call.additional_properties = {"_openai_reasoning_group_id": "grp-1"}
        tool_result = Content(type="function_result", call_id="c1", result=None, items=[SimpleNamespace(text='{"tier":"Enterprise Premier"}')])

        messages = [
            Message("user", ["Check Northwind Logistics"]),
            Message("assistant", [reasoning, call]),
            Message("tool", [tool_result]),
        ]
        compacted = _compact_unreplayable_stateless_reasoning(messages)
        self.assertEqual(len(compacted), 2)
        self.assertEqual(compacted[1].role, "user")
        self.assertIn("lookup_support_account", compacted[1].text)
        self.assertIn("Enterprise Premier", compacted[1].text)


if __name__ == "__main__":
    unittest.main()
