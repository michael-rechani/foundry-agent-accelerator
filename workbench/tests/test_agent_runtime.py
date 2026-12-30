import asyncio
import inspect
import io
import json
import logging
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
        ("lookup_vendor_contract", "ACCT-BILL-501"), ("lookup_approval_matrix", "FIN-DEMO-CTRL"),
    ],
    "purchasing-order-assistant": [
        ("lookup_catalog_item", "CAT-DEMO-101"), ("lookup_purchasing_policy", "POL-DEMO-PROCUREMENT"),
    ],
}
NATURAL_SAMPLE_LOOKUPS = {
    "customer-support-escalation": [
        ("lookup_support_account", "Northwind Logistics", "ACCT-DEMO-4091"),
        ("lookup_escalation_policy", "default", "POL-DEMO-ESCALATION"),
    ],
    "finance-contract-control": [
        ("lookup_vendor_contract", "Riverside Community Center", "ACCT-BILL-501"),
        ("lookup_approval_matrix", "default", "FIN-DEMO-CTRL"),
    ],
    "purchasing-order-assistant": [
        ("lookup_catalog_item", "Ergonomic Office Chair", "CAT-DEMO-101"),
        ("lookup_purchasing_policy", "default", "POL-DEMO-PROCUREMENT"),
    ],
}
CALCULATOR_JOBS = {
    "customer-support-escalation": "calculate_sla_elapsed",
    "finance-contract-control": "calculate_control_math",
    "purchasing-order-assistant": "calculate_order_quote",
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
        for identifier in ("document-intake", "customer-support-escalation", "finance-contract-control", "purchasing-order-assistant"):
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
                self.assertEqual(options["default_options"], (
                    {"store": False} if identifier == "document-intake"
                    else {"store": False, "allow_multiple_tool_calls": True}
                ))
                self.assertEqual(len(options["middleware"]), 2)
                self.assertEqual(len(options["tools"]), 0 if identifier == "document-intake" else 4)
                self.assertNotIn("Foundry-Features", client.call_args.kwargs["default_headers"] or {})
        credential.get_token.assert_not_called()

    def test_a_router_deployment_asks_for_one_tool_call_at_a_time(self):
        # #985: a router names neither the model nor its routing trace for a call that returns parallel tool calls.
        from agent_framework import Agent

        from agent_framework.foundry import FoundryChatClient

        # The publisher's flag (from the deployment's own model) decides, not the deployment's name: a pinned model
        # whose name contains "router" keeps parallel calls, and a renamed router deployment loses them. Without the
        # flag, the name is read as the Lab's pricing reads it (a "model-router" prefix).
        for model, flag, routed in (("gpt-4.1-router-fallback", "false", False), ("production-balanced", "true", True),
                                    ("model-router", "true", True), ("gpt-4.1-mini", "false", False),
                                    ("model-router", None, True), ("Model-Router-Triage", None, True),
                                    ("gpt-4.1-router-fallback", None, False), ("production-balanced", None, False)):
            settings = {**environment("customer-support-escalation"), "FOUNDRY_MODEL_NAME": model}
            if flag is not None:
                settings["FOUNDRY_MODEL_IS_ROUTER"] = flag
            with self.subTest(model=model, flag=flag), patch("agent_framework.Agent", wraps=Agent) as constructor, \
                    patch("agent_framework.foundry.FoundryChatClient", wraps=FoundryChatClient) as client:
                build_agent(MagicMock(), settings)
                options = constructor.call_args.kwargs
                self.assertIs(options["default_options"]["allow_multiple_tool_calls"], not routed)
                self.assertEqual("Foundry-Features" in (client.call_args.kwargs["default_headers"] or {}), routed)
                self.assertEqual(len(options["middleware"]), 3 if routed else 2)
        for bad in ("True", "yes", "", "1"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "FOUNDRY_MODEL_IS_ROUTER"):
                read_configuration({**environment("customer-support-escalation"), "FOUNDRY_MODEL_IS_ROUTER": bad})

    def test_router_affinity_header_is_only_sent_for_router_deployments(self):
        from agent_runtime.main import router_request_headers

        self.assertEqual(router_request_headers(True), {"Foundry-Features": "ModelRouterControls=V1Preview"})
        self.assertIsNone(router_request_headers(False))

    def test_tool_input_errors_reach_the_model_with_their_reason(self):
        from agent_framework import Agent

        with patch("agent_framework.Agent", wraps=Agent) as constructor:
            build_agent(MagicMock(), environment("purchasing-order-assistant"))
        tools = {tool.__name__: tool for tool in constructor.call_args.kwargs["tools"]}
        quote = tools["calculate_order_quote"]
        self.assertIn("exact Decimal USD order totals", quote.__doc__)
        self.assertEqual(list(inspect.signature(quote).parameters), ["order_data_json"])

        wrong_type = json.dumps({"lines": [{"label": "Chair", "quantity": "1", "unit_price": "$245.00",
                                            "approved_vendor": "Civic & Office Supply Co."}]})
        rejected = json.loads(quote(wrong_type))
        self.assertEqual(rejected, {"status": "failed", "error": "Line 1 approved_vendor must be a boolean"})
        self.assertEqual(json.loads(tools["lookup_catalog_item"]("CAT-UNKNOWN"))["status"], "failed")

        good = json.dumps({"lines": [{"label": "Chair", "quantity": "1", "unit_price": "$245.00",
                                      "approved_vendor": True}]})
        self.assertEqual(json.loads(quote(good))["status"], "succeeded")

    def test_tool_input_errors_also_reach_the_model_over_the_mcp_tool_plane(self):
        from agent_framework import Agent

        server_error = json.dumps({"status": "failed", "error": "Line 1 approved_vendor must be a boolean"})
        reply = {"isError": True, "content": [{"type": "text", "text": server_error}]}
        settings = {**environment("purchasing-order-assistant"),
                    "WORKBENCH_MCP_SERVER_URL": "https://workbench.internal.local/api/mcp"}
        with patch("agent_framework.Agent", wraps=Agent) as constructor, \
                patch("agent_runtime.mcp_client._mcp_rpc_request", return_value=reply):
            build_agent(MagicMock(), settings)
            quote = {tool.__name__: tool for tool in constructor.call_args.kwargs["tools"]}["calculate_order_quote"]
            self.assertEqual(quote("{}"), server_error)

        with patch("agent_framework.Agent", wraps=Agent) as constructor, \
                patch("agent_runtime.mcp_client._mcp_rpc_request", side_effect=ValueError("Private MCP tool server unavailable (URLError)")):
            build_agent(MagicMock(), settings)
            quote = {tool.__name__: tool for tool in constructor.call_args.kwargs["tools"]}["calculate_order_quote"]
            self.assertEqual(json.loads(quote("{}")),
                             {"status": "failed", "error": "Private MCP tool server unavailable (URLError)"})

    def test_encrypted_reasoning_is_only_added_to_tool_enabled_agents(self):
        from agent_framework import Agent

        credential = MagicMock()
        batching = {"store": False, "allow_multiple_tool_calls": True}
        for template, flag, expected in (
            ("prompt-only", "true", {"store": False}),
            ("document-intake", "true", {"store": False}),
            ("customer-support-escalation", "false", batching),
            ("customer-support-escalation", "true", {**batching, "include": ["reasoning.encrypted_content"]}),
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
                    # A router is asked for one tool call per call, so each call names its model (#985).
                    self.assertIs(request["parallel_tool_calls"], False)
                    self.assertEqual(
                        agent.client.client.default_headers["Foundry-Features"], "ModelRouterControls=V1Preview",
                    )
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
        purchasing_policy = demo_policy("purchasing-order-assistant")
        self.assertIn("calculate_order_quote", purchasing_policy)
        self.assertIn("split one need", purchasing_policy)
        self.assertIn("competitive bidding", purchasing_policy)
        self.assertIn("UNSENT DRAFT", purchasing_policy)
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
                "purchasing = next(t for t in create_demo_tools('purchasing-order-assistant', 'demo-agent') "
                "if t.__name__ == 'calculate_order_quote'); "
                "receipt = json.loads(purchasing(json.dumps({'lines': [{'label': 'Chair', 'quantity': '45', "
                "'unit_price': '$245.00', 'discount_percent': '10'}], 'shipping_fee': '$350.00', "
                "'department_budget': '$8,500.00', 'quotes_received': 1, 'split_order_requested': True}))); "
                "result = json.loads(receipt['output'].split('\\n', 1)[1]); "
                "assert result['grand_total'] == '$10,272.50' and result['over_budget_by'] == '$1,772.50' "
                "and result['compliance_status'] == 'policy_blocked'"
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

    def test_finance_temporary_seat_overage_does_not_bill_unused_location_capacity(self):
        tools = {tool.__name__: tool for tool in create_demo_tools("finance-contract-control", "demo-agent")}
        result = json.loads(tools["calculate_control_math"](json.dumps({
            "lines": [
                {"label": "Terminal seats", "quantity": "105", "billed_unit_price": "$35.00",
                 "printed_amount": "$3,675.00", "contracted_unit_price": "$35.00", "contracted_quantity": "100"},
                {"label": "Support add-on", "quantity": "10", "billed_unit_price": "$45.00",
                 "printed_amount": "$450.00", "contracted_unit_price": "$45.00", "contracted_quantity": "10"},
            ],
            "printed_invoice_total": "$4,125.00",
        })))
        totals = json.loads(result["output"].split("\n", 1)[1])
        self.assertEqual(totals["contract_supported_total"], "$3,950.00")
        self.assertEqual(totals["total_variance_vs_printed"], "$175.00")
        self.assertEqual(totals["variance_percent_of_contract"], "4.43%")
        self.assertEqual(totals["variance_breakdown"]["quantity_variance_sum"], "$175.00")

    def test_finance_contract_control_lookups_and_control_math_calculator(self):
        tools = {tool.__name__: tool for tool in create_demo_tools("finance-contract-control", "demo-agent")}
        for contract_id, expected_vendor in (("MSA-DEMO-310", "Meridian Cloud Advisory"),
                                             ("MSA-DEMO-312", "Redwood Analytics Partners"),
                                             ("ACCT-BILL-501", "Riverside Community Center"),
                                             ("ACCT-BILL-502", "Summit Retail Group")):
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
            "unknown_rate_sum": "$0.00",
            "component_sum": "$2,950.00",
            "reconciliation_remainder": "$0.00",
        })

        # Unknown-rate lines are kept separate from confirmed uncontracted fees while reconciling cleanly.
        unknown_rate = {
            "lines": [
                {
                    "label": "Base service",
                    "quantity": "1",
                    "billed_unit_price": "$1,200.00",
                    "printed_amount": "$1,200.00",
                    "contracted_unit_price": "$1,200.00",
                    "contracted_quantity": "1",
                },
                {
                    "label": "Custom AV setup",
                    "quantity": "1",
                    "billed_unit_price": "$300.00",
                    "printed_amount": "$300.00",
                    "contracted_unit_price": None,
                    "line_status": "rate_unknown",
                },
            ],
            "printed_invoice_total": "$1,500.00",
        }
        res_unknown = json.loads(json.loads(calc(json.dumps(unknown_rate)))["output"].split("\n", 1)[1])
        self.assertEqual(res_unknown["variance_breakdown"]["uncontracted_fee_sum"], "$0.00")
        self.assertEqual(res_unknown["variance_breakdown"]["unknown_rate_sum"], "$300.00")
        self.assertEqual(res_unknown["variance_breakdown"]["reconciliation_remainder"], "$0.00")
        self.assertTrue(any("rate is unknown" in warning for warning in res_unknown["warnings"]))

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

        # Numeric JSON money values are parsed directly via Decimal for exact arithmetic.
        numeric_ctrl = json.loads(json.loads(calc(json.dumps({
            "lines": [{
                "label": "Line 1",
                "quantity": 2,
                "billed_unit_price": 225,
                "printed_amount": 450.0,
                "contracted_unit_price": 200.5,
                "contracted_quantity": 2,
            }],
            "printed_invoice_total": 450,
        })))["output"].split("\n", 1)[1])
        self.assertEqual(numeric_ctrl["contract_supported_total"], "$401.00")
        self.assertEqual(numeric_ctrl["total_variance_vs_printed"], "$49.00")

        # Reject duplicate keys, NaN/Infinity, oversized inputs, bool/invalid money, bad quantities.
        bad_payloads = [
            '{"lines": [], "lines": []}',
            '{"lines": [{"label": "A", "quantity": "1", "billed_unit_price": "$10", "printed_amount": "$10"}], "printed_invoice_total": NaN}',
            '{"lines": [{"label": "A", "quantity": "1", "billed_unit_price": "$10", "printed_amount": "$10"}], "printed_invoice_total": Infinity}',
            "{" + " " * 20_005 + "}",
            json.dumps({"lines": [{"label": "A", "quantity": "1", "billed_unit_price": True, "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [{"label": "A", "quantity": "1", "billed_unit_price": 10.125, "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            '{"lines": [{"label": "A", "quantity": "1", "billed_unit_price": 1e1000, "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}',
            json.dumps({"lines": [{"label": "A", "quantity": "sixty", "billed_unit_price": "$10.00", "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [{"label": "A", "quantity": True, "billed_unit_price": "$10.00", "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [{"label": "A", "quantity": "-1", "billed_unit_price": "$10.00", "printed_amount": "$10.00"}], "printed_invoice_total": "$10.00"}),
            json.dumps({"lines": [], "printed_invoice_total": "$0.00"}),
        ]
        for bad in bad_payloads:
            with self.subTest(bad=bad[:60]), self.assertRaises(ValueError):
                calc(bad)

    def test_purchasing_order_assistant_lookups_and_order_quote_calculator(self):
        tools = {tool.__name__: tool for tool in create_demo_tools("purchasing-order-assistant", "demo-agent")}
        for item_id, expected_name, expected_vendor in (
            ("CAT-DEMO-101", "Ergonomic Office Chair (Pro Mesh)", "Civic & Office Supply Co."),
            ("CAT-DEMO-102", "Rugged Barcode Scanner (Series 5)", "Apex Retail & Logistics Gear"),
            ("CAT-DEMO-103", "Commercial Thermal Receipt & Label Printer", "Harbor Business Equipment"),
        ):
            receipt = json.loads(tools["lookup_catalog_item"](item_id))
            record = json.loads(receipt["output"].split("\n", 1)[1])
            self.assertEqual(record["item_name"], expected_name)
            self.assertEqual(record["vendor"], expected_vendor)
        for query, expected_id in (
            ("office chair", "CAT-DEMO-101"),
            ("Ergonomic Office Chairs", "CAT-DEMO-101"),
            ("Pro Mesh Chairs", "CAT-DEMO-101"),
            ("rugged barcode scanners", "CAT-DEMO-102"),
            ("receipt printers", "CAT-DEMO-103"),
        ):
            with self.subTest(query=query):
                item = json.loads(json.loads(tools["lookup_catalog_item"](query))["output"].split("\n", 1)[1])
                self.assertEqual(item["item_id"], expected_id)
        chair = json.loads(json.loads(tools["lookup_catalog_item"]("Ergonomic Office Chairs"))["output"].split("\n", 1)[1])
        self.assertEqual(chair["unit_price"], "$245.00")

        policy = json.loads(
            json.loads(tools["lookup_purchasing_policy"]("POL-DEMO-PROCUREMENT"))["output"].split("\n", 1)[1]
        )
        self.assertEqual(policy["policy_id"], "POL-DEMO-PROCUREMENT")
        self.assertEqual(policy["policy_version"], "2027.1")
        self.assertEqual(len(policy["approval_tiers"]), 3)

        with self.assertRaisesRegex(ValueError, "available_ids: CAT-DEMO-101, CAT-DEMO-102, CAT-DEMO-103"):
            tools["lookup_catalog_item"]("CAT-UNKNOWN")
        with self.assertRaisesRegex(ValueError, "available_ids: POL-DEMO-PROCUREMENT"):
            tools["lookup_purchasing_policy"]("POL-UNKNOWN")

        calc = tools["calculate_order_quote"]
        # Flagship 45-chair cross-sector scenario: bulk discount before shipping, crosses $10k & $8.5k budget + split attempt.
        flagship = {
            "lines": [{
                "label": "Ergonomic Office Chair (Pro Mesh)",
                "quantity": "45",
                "unit_price": "$245.00",
                "discount_percent": "10",
                "approved_vendor": True,
                "catalog_item_id": "CAT-DEMO-101",
            }],
            "shipping_fee": "$350.00",
            "department_budget": "$8,500.00",
            "quotes_received": 1,
            "split_order_requested": True,
            "approved_catalog_contract": True,
        }
        res = json.loads(json.loads(calc(json.dumps(flagship)))["output"].split("\n", 1)[1])
        self.assertEqual(res["subtotal_before_discount"], "$11,025.00")
        self.assertEqual(res["total_discount"], "$1,102.50")
        self.assertEqual(res["discounted_subtotal"], "$9,922.50")
        self.assertEqual(res["shipping_fee"], "$350.00")
        self.assertIsNone(res["tax_amount"])
        self.assertFalse(res["tax_included"])
        self.assertEqual(res["grand_total"], "$10,272.50")
        self.assertEqual(res["over_budget_by"], "$1,772.50")
        self.assertEqual(res["quotes_required"], 3)
        self.assertEqual(res["compliance_status"], "policy_blocked")
        self.assertIn("split_order_prohibited", res["policy_flags"])
        self.assertIn("exceeds_department_budget", res["policy_flags"])
        self.assertIn("competitive_quotes_missing", res["policy_flags"])
        self.assertIn("tax_status_unconfirmed", res["policy_flags"])

        # Numeric JSON money/quantity/discount fields (as emitted by model-router) match string inputs exactly.
        numeric_flagship = json.loads(json.loads(calc(json.dumps({
            "lines": [{
                "label": "Ergonomic Office Chairs",
                "quantity": 45,
                "unit_price": 245,
                "discount_percent": 10,
                "approved_vendor": True,
                "catalog_item_id": "CAT-DEMO-101",
            }],
            "shipping_fee": 350,
            "department_budget": 8500,
            "quotes_received": 1,
            "split_order_requested": True,
            "approved_catalog_contract": True,
        })))["output"].split("\n", 1)[1])
        self.assertEqual(numeric_flagship["grand_total"], "$10,272.50")
        self.assertEqual(numeric_flagship["over_budget_by"], "$1,772.50")
        self.assertEqual(numeric_flagship["compliance_status"], "policy_blocked")
        # Sub-cent fractional digits beyond Decimal's 28-digit default precision must not silently round to valid cents.
        for bad_amount in (
            "10.1200000000000000000000000001",
            "10.1199999999999999999999999999",
        ):
            with self.assertRaisesRegex(ValueError, "valid money amount"):
                calc(f'{{"lines":[{{"label":"Test","quantity":1,"unit_price":{bad_amount}}}]}}')

        # Exact threshold boundary checks: $2,500.00 micro, $2,500.01 mid-tier, $10,000.00 mid-tier, $10,000.01 competitive.
        for total, expected_tier, expected_quotes, expected_status in (
            ("$2,500.00", "Micro-purchase (up to $2,500.00)", 1, "ready_for_approval"),
            ("$2,500.01", "Mid-tier purchase ($2,500.01 to $10,000.00)", 2, "missing_evidence"),
            ("$10,000.00", "Mid-tier purchase ($2,500.01 to $10,000.00)", 2, "missing_evidence"),
            ("$10,000.01", "Competitive bid tier (above $10,000.00)", 3, "missing_evidence"),
        ):
            with self.subTest(total=total):
                payload = {
                    "lines": [{"label": "Item", "quantity": "1", "unit_price": total}],
                    "tax_exempt": True,
                    "quotes_received": 1,
                }
                out = json.loads(json.loads(calc(json.dumps(payload)))["output"].split("\n", 1)[1])
                self.assertEqual(out["approval_tier"], expected_tier)
                self.assertEqual(out["quotes_required"], expected_quotes)
                self.assertEqual(out["compliance_status"], expected_status)

        # Discount applied BEFORE sales tax: 10 x $100 = $1,000, 10% discount = $900, 8% tax = $72.00, + $25 ship = $997.00.
        taxed = json.loads(json.loads(calc(json.dumps({
            "lines": [{"label": "Printer", "quantity": "10", "unit_price": "$100.00", "discount_percent": "10"}],
            "shipping_fee": "$25.00",
            "tax_rate_percent": "8",
            "department_budget": "$2,000.00",
        })))["output"].split("\n", 1)[1])
        self.assertEqual(taxed["discounted_subtotal"], "$900.00")
        self.assertEqual(taxed["tax_amount"], "$72.00")
        self.assertEqual(taxed["grand_total"], "$997.00")
        self.assertEqual(taxed["budget_remaining"], "$1,003.00")
        self.assertEqual(taxed["compliance_status"], "ready_for_approval")

        # Unapproved vendor and sole-source requests fail closed as policy_blocked.
        blocked = json.loads(json.loads(calc(json.dumps({
            "lines": [{"label": "Custom item", "quantity": "2", "unit_price": "$500.00", "approved_vendor": False}],
            "tax_exempt": True,
            "sole_source_requested": True,
        })))["output"].split("\n", 1)[1])
        self.assertEqual(blocked["compliance_status"], "policy_blocked")
        self.assertIn("unapproved_vendor_requires_review", blocked["policy_flags"])
        self.assertIn("sole_source_justification_required", blocked["policy_flags"])

        for bad in (
            '{"lines": [], "lines": []}',
            json.dumps({"lines": [{"label": "A", "quantity": "0", "unit_price": "$10.00"}]}),
            json.dumps({"lines": [{"label": "A", "quantity": "1", "unit_price": "$10.00"}], "tax_exempt": True, "tax_rate_percent": "5"}),
            json.dumps({"lines": [{"label": "A", "quantity": "1", "unit_price": "$10.00"}], "quotes_received": -1}),
            json.dumps({"lines": []}),
        ):
            with self.subTest(bad=bad[:60]), self.assertRaises(ValueError):
                calc(bad)

    def _stream_through_responses_host(self, rounds):
        """Stream a scripted model through the runtime middleware and the public Responses host.

        Each round is a list of ("append" | "replace", text) pairs, optionally ending with ("call", "")
        to request the tool and start another round. Returns (status, event types, streamed text, final text).
        """
        from agent_framework import (
            Agent, BaseChatClient, ChatMiddlewareLayer, ChatResponse, ChatResponseUpdate, Content,
            FunctionInvocationLayer, ResponseStream, tool,
        )
        from agent_framework.foundry import ResponsesHostServer
        from agent_runtime.main import _separate_round_text_middleware, _stateless_reasoning_compaction_middleware
        from starlette.testclient import TestClient

        @tool(name="lookup", description="Look up an item.")
        def lookup(item: str) -> str:
            return json.dumps({"item": item, "price": "$10"})

        class ScriptedClient(FunctionInvocationLayer, ChatMiddlewareLayer, BaseChatClient):
            def _inner_get_response(self, *, messages, stream, options, **kwargs):
                finished = sum(1 for m in messages for c in m.contents if c.type == "function_result")

                async def updates():
                    for kind, text in rounds[finished]:
                        if kind == "call":
                            content = Content.from_function_call(
                                call_id=f"call_{finished}", name="lookup", arguments='{"item": "x"}',
                            )
                        else:
                            content = Content.from_text(text, merge_mode=kind)
                        yield ChatResponseUpdate(
                            contents=[content], role="assistant",
                            message_id=f"msg_{finished}", response_id=f"resp_{finished}",
                        )

                return ResponseStream(updates(), finalizer=ChatResponse.from_updates)

        agent = Agent(
            client=ScriptedClient(), name="scripted", instructions="Test.", tools=[lookup],
            default_options={"store": False},
            middleware=[_separate_round_text_middleware(), _stateless_reasoning_compaction_middleware()],
        )
        root_logger = logging.getLogger()
        handlers, level = list(root_logger.handlers), root_logger.level

        def restore_root_logger():
            root_logger.handlers[:] = handlers
            root_logger.setLevel(level)

        self.addCleanup(restore_root_logger)
        # The host's startup warning about durable responses does not apply to this scripted, stateless run.
        host_logger = logging.getLogger("azure.ai.agentserver")
        self.addCleanup(host_logger.setLevel, host_logger.level)
        host_logger.setLevel(logging.ERROR)
        # The default observability setup installs a console OpenTelemetry exporter on the root logger. It stays for the rest of
        # the process and prints every later log record as a JSON blob, so the host is built without it.
        with TestClient(ResponsesHostServer(agent, agent_server_kwargs={"configure_observability": None})) as client:
            response = client.post("/responses", json={"model": "m", "input": "hi", "stream": True, "store": False})
        events = []
        for line in response.text.splitlines():
            if line.startswith("data:"):
                try:
                    events.append(json.loads(line[5:]))
                except ValueError:
                    continue
        streamed = "".join(e["delta"] for e in events if e.get("type") == "response.output_text.delta")
        final = "".join(
            part["text"]
            for e in events if e.get("type") == "response.completed"
            for item in e["response"]["output"] if item.get("type") == "message"
            for part in item.get("content", []) if part.get("type") == "output_text"
        )
        return response.status_code, {e.get("type") for e in events}, streamed, final

    def test_main_serves_the_agent_through_the_public_responses_host(self):
        from agent_runtime.main import main

        credential = MagicMock()
        credential.__enter__.return_value = credential
        with patch.dict("os.environ", environment("customer-support-escalation"), clear=True), patch(
            "azure.identity.DefaultAzureCredential", return_value=credential,
        ), patch("agent_framework.foundry.ResponsesHostServer") as host:
            host.return_value.run_async = AsyncMock()
            asyncio.run(main())
        host.assert_called_once()
        host.return_value.run_async.assert_awaited_once()

    def test_sessions_restored_from_one_memory_snapshot_get_their_own_random_state_and_session_id(self):
        # A memory snapshot copies one process into every new session, random-number state included (#705).
        # Each "restore" below starts from the same captured state, as Foundry's would.
        import random
        import ssl

        from agent_runtime.main import build_server
        from agent_runtime.router_context import conversation_key, platform_session_id
        from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
        from starlette.testclient import TestClient

        captured_state = random.getstate()
        self.addCleanup(random.seed)
        host_logger = logging.getLogger("azure.ai.agentserver")
        self.addCleanup(host_logger.setLevel, host_logger.level)
        host_logger.setLevel(logging.ERROR)
        trace_ids, session_keys = set(), set()
        with patch.dict("os.environ", environment("customer-support-escalation")), patch(
            "agent_runtime.main.ssl.RAND_add", wraps=ssl.RAND_add,
        ) as openssl_reseed:
            for number in range(5):
                random.setstate(captured_state)
                server = build_server(MagicMock(), agent_server_kwargs={"configure_observability": None})
                session_id = f"restored-session-{number}"
                with TestClient(server) as client:
                    response = client.post("/_after_restore", json={
                        "session_context": {"session_id": session_id, "restore_id": f"restore-{number}"},
                    })
                self.assertEqual(response.status_code, 200, response.text)
                trace_ids.add(RandomIdGenerator().generate_trace_id())
                session_keys.add(conversation_key(platform_session_id()))
        self.assertEqual(len(trace_ids), 5, "restored sessions repeated OpenTelemetry trace IDs")
        self.assertEqual(session_keys, {conversation_key(f"restored-session-{n}") for n in range(5)})
        self.assertEqual(openssl_reseed.call_count, 5)

    def test_host_does_not_repeat_replace_snapshots_and_rounds_are_spaced(self):
        cases = {
            "a streamed block followed by its full-text snapshot appears once": (
                [[("append", "Account needs "), ("append", "sign-off."), ("replace", "Account needs sign-off.")]],
                "Account needs sign-off.",
            ),
            "tool rounds are separated and the snapshot keeps the separator": (
                [
                    [("append", "I'll check it."), ("replace", "I'll check it."), ("call", "")],
                    [("append", "Total "), ("append", "is $10."), ("replace", "Total is $10.")],
                ],
                "I'll check it.\n\nTotal is $10.",
            ),
            "a round that already starts with whitespace is not spaced twice": (
                [
                    [("append", "Checking."), ("replace", "Checking."), ("call", "")],
                    [("append", "\nTotal is $10."), ("replace", "\nTotal is $10.")],
                ],
                "Checking.\nTotal is $10.",
            ),
            "a round after text ending in whitespace is not spaced twice": (
                [
                    [("append", "Checking.\n\n"), ("replace", "Checking.\n\n"), ("call", "")],
                    [("append", "Total is $10."), ("replace", "Total is $10.")],
                ],
                "Checking.\n\nTotal is $10.",
            ),
        }
        for name, (rounds, expected) in cases.items():
            with self.subTest(name):
                status, event_types, streamed, final = self._stream_through_responses_host(rounds)
                self.assertEqual(status, 200)
                self.assertIn("response.completed", event_types)
                self.assertNotIn("response.failed", event_types)
                self.assertEqual(streamed, expected)
                self.assertEqual(final, expected)

    def test_stateless_compaction_correlates_across_intervening_messages_and_normalizes_preamble_order(self):
        from types import SimpleNamespace
        from agent_framework import Content, Message
        from agent_runtime.main import _compact_unreplayable_stateless_reasoning, _normalize_tool_call_message_order

        # Case 1: intervening assistant message between unreplayable reasoning+call and tool result.
        reasoning = Content(type="text_reasoning", text="thinking", protected_data=None)
        call = Content.from_function_call(call_id="c1", name="lookup_catalog_item", arguments={"item_query": "CAT-DEMO-101"})
        intervening = Message("assistant", ["Checking catalog now."])
        tool_result = Content(type="function_result", call_id="c1", result=None, items=[SimpleNamespace(text='{"unit_price":"$245.00"}')])

        messages = [
            Message("user", ["Price 45 office chairs"]),
            Message("assistant", [reasoning, call]),
            intervening,
            Message("tool", [tool_result]),
        ]
        compacted = _compact_unreplayable_stateless_reasoning(messages)
        self.assertIsNotNone(compacted)
        self.assertFalse(any(m.role == "tool" for m in compacted), "no orphaned tool output may survive")
        summary = compacted[-1]
        self.assertEqual(summary.role, "user")
        self.assertIn("lookup_catalog_item", summary.text)
        self.assertIn("$245.00", summary.text)

        # Case 2: missing tool result is explicitly annotated instead of empty payload.
        orphan_call = Content.from_function_call(call_id="c_missing", name="lookup_catalog_item", arguments='{"item_query":"CAT-DEMO-101"}')
        compacted_missing = _compact_unreplayable_stateless_reasoning([
            Message("user", ["Check catalog"]),
            Message("assistant", [Content(type="text_reasoning", text="hmm", protected_data=None), orphan_call]),
        ])
        self.assertIn("[tool result unavailable]", compacted_missing[-1].text)

        # Case 3: assistant message mixing preamble text + function_call is split so preamble precedes call.
        mixed = [
            Message("user", ["Price 45 office chairs"]),
            Message("assistant", [Content.from_text("Let me look that up."), call]),
            Message("tool", [Content.from_function_result(call_id="c1", result='{"unit_price":"$245.00"}')]),
        ]
        normalized = _normalize_tool_call_message_order(mixed)
        self.assertIsNotNone(normalized)
        self.assertEqual(len(normalized), 4)
        self.assertEqual([m.role for m in normalized], ["user", "assistant", "assistant", "tool"])
        self.assertEqual(normalized[1].text, "Let me look that up.")
        self.assertEqual([c.type for c in normalized[2].contents], ["function_call"])
        self.assertEqual([c.type for c in normalized[3].contents], ["function_result"])

    def test_ai_gateway_url_and_token_scope_validation(self):
        from agent_runtime.main import HOSTED_RUNTIME_CAPABILITIES
        from agent_runtime.mcp_client import (
            AI_GATEWAY_DEFAULT_SCOPE,
            validate_ai_gateway_openai_base_url,
            validate_token_scope,
        )

        self.assertIn("ai_gateway_v1", HOSTED_RUNTIME_CAPABILITIES)
        self.assertEqual(
            validate_ai_gateway_openai_base_url("https://APIM-Demo.azure-api.net/ai-gateway/openai/v1/"),
            "https://apim-demo.azure-api.net/ai-gateway/openai/v1",
        )
        self.assertEqual(
            validate_ai_gateway_openai_base_url("https://apim.azure-api.net:8443/ai-gateway/openai/v1"),
            "https://apim.azure-api.net:8443/ai-gateway/openai/v1",
        )
        for bad_url in (
            "",
            "   ",
            "http://apim.azure-api.net/ai-gateway/openai/v1",
            "https://apim.azure-api.net",
            "https://apim.azure-api.net/",
            "https://apim.azure-api.net/ai-gateway/openai/v1/responses",
            "https://apim.azure-api.net/ai-gateway/openai/v1/RESPONSES/",
            "https://user:pass@apim.azure-api.net/ai-gateway/openai/v1",
            "https://apim.azure-api.net/ai-gateway/openai/v1?api-version=1",
            "https://apim.azure-api.net/ai-gateway/openai/v1#frag",
            "https://apim.azure-api.net/ai-gateway/openai/v1;param",
            "https://apim.azure-api.net/ai-gateway/openai/v1 bad",
            "https://apim.azure-api.net/ai-gateway/openai/v1\nfoo",
            "https://apim.azure-api.net/ai-gateway\\openai/v1",
            "https://apim.azure-api.net:0/ai-gateway/openai/v1",
            "https://apim.azure-api.net:65536/ai-gateway/openai/v1",
            "https://apim.azure-api.net:/ai-gateway/openai/v1",
            "https://apim.azure-api.net/ai-gateway/../openai/v1",
            "https://apim.azure-api.net/" + "a" * 2048,
        ):
            with self.subTest(bad_url=bad_url[:60]), self.assertRaises(ValueError):
                validate_ai_gateway_openai_base_url(bad_url)

        for good_scope in (
            AI_GATEWAY_DEFAULT_SCOPE,
            "https://ai.azure.com/.default",
            "api://00000000-0000-0000-0000-000000000001/.default",
            "api://foundry-gateway.contoso.com/v1/.default",
        ):
            with self.subTest(good_scope=good_scope):
                self.assertEqual(validate_token_scope(good_scope), good_scope)

        for bad_scope in (
            "",
            "   ",
            "http://cognitiveservices.azure.com/.default",
            "https://cognitiveservices.azure.com",
            "api://00000000-0000-0000-0000-000000000001",
            "api://00000000-0000-0000-0000-000000000001:443/.default",
            "api://user@app/.default",
            "https://cognitiveservices.azure.com/.default extra",
            "https://cognitiveservices.azure.com/.default\nfoo",
            "https://cognitiveservices.azure.com/.default?x=1",
            "https://cognitiveservices.azure.com/../.default",
        ):
            with self.subTest(bad_scope=bad_scope), self.assertRaises(ValueError):
                validate_token_scope(bad_scope)

        config = read_configuration({
            **environment(),
            "AI_GATEWAY_OPENAI_BASE_URL": "https://apim.azure-api.net/ai-gateway/openai/v1/",
        })
        self.assertEqual(config["AI_GATEWAY_OPENAI_BASE_URL"], "https://apim.azure-api.net/ai-gateway/openai/v1")
        self.assertEqual(config["AI_GATEWAY_TOKEN_SCOPE"], AI_GATEWAY_DEFAULT_SCOPE)

        with self.assertRaisesRegex(ValueError, "AI_GATEWAY_TOKEN_SCOPE requires AI_GATEWAY_OPENAI_BASE_URL"):
            read_configuration({
                **environment(),
                "AI_GATEWAY_TOKEN_SCOPE": "api://00000000-0000-0000-0000-000000000001/.default",
            })

    def test_build_agent_routes_model_inference_through_apim_ai_gateway_when_configured(self):
        from types import SimpleNamespace
        from agent_framework.foundry import FoundryChatClient
        from agent_framework.openai import OpenAIChatClient

        async def exercise():
            default_cred = MagicMock()
            default_agent = build_agent(default_cred, environment())
            try:
                self.assertIsInstance(default_agent.client, FoundryChatClient)
            finally:
                await default_agent.client.close()

            sync_cred = MagicMock()
            sync_cred.get_token.return_value = SimpleNamespace(token="sync-entra-token")
            gateway_env = {
                **environment(),
                "AI_GATEWAY_OPENAI_BASE_URL": "https://apim-demo.azure-api.net/ai-gateway/openai/v1/",
                "AI_GATEWAY_TOKEN_SCOPE": "api://00000000-0000-0000-0000-000000000001/.default",
            }
            gateway_agent = build_agent(sync_cred, gateway_env)
            try:
                self.assertIsInstance(gateway_agent.client, OpenAIChatClient)
                self.assertNotIsInstance(gateway_agent.client, FoundryChatClient)
                self.assertEqual(
                    str(gateway_agent.client.client.base_url).rstrip("/"),
                    "https://apim-demo.azure-api.net/ai-gateway/openai/v1",
                )
                self.assertTrue(callable(gateway_agent.client.client._api_key_provider))
                token = await gateway_agent.client.client._api_key_provider()
                self.assertEqual(token, "sync-entra-token")
                sync_cred.get_token.assert_called_once_with("api://00000000-0000-0000-0000-000000000001/.default")
            finally:
                await gateway_agent.client.close()

            async_cred = MagicMock()
            async_cred.get_token = AsyncMock(return_value=SimpleNamespace(token="async-entra-token"))
            default_scope_agent = build_agent(
                async_cred,
                {**environment(), "AI_GATEWAY_OPENAI_BASE_URL": "https://apim-demo.azure-api.net/ai-gateway/openai/v1"},
            )
            try:
                token = await default_scope_agent.client.client._api_key_provider()
                self.assertEqual(token, "async-entra-token")
                async_cred.get_token.assert_awaited_once_with("https://cognitiveservices.azure.com/.default")
            finally:
                await default_scope_agent.client.close()

        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
