import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agent_runtime.demo_tools import create_demo_tools
from agent_runtime.main import demo_policy
from agent_templates import RETIRED_TEMPLATES, TEMPLATES, is_available
from tool_receipts import execution_receipts
from library_preview import (DESIGNER_ID, DESIGNER_INSTRUCTIONS, DESIGNER_TEMPLATE, MAX_TOOL_ROUNDS, PREVIEW_AGENT,
                             StreamTooLargeError, consume_response_stream, model_observation, preview_agent,
                             run_preview, run_tool, summarize_usage, tool_specs, usage_record)
from model_budget import ModelBudgetWait, estimate_input_tokens
from request_guard import ContentFilterBlocked


class Response:
    def __init__(self, output, status="completed", text="", usage=None, model=None, incomplete_details=None, error=None):
        self.output, self.status, self.output_text, self.usage, self.model = output, status, text, usage, model
        self.incomplete_details, self.error = incomplete_details, error

    def model_dump(self, exclude_none=False):
        return {"output": [dict(item) for item in self.output]}


class FakeClient:
    def __init__(self, responses):
        self.calls, self._queue = [], list(responses)
        self.responses = SimpleNamespace(create=self.create)

    async def create(self, **options):
        self.calls.append({**options, "input": [dict(item) for item in options["input"]]})
        return self._queue.pop(0)


def tool_template():
    return next(template_id for template_id, template in TEMPLATES.items() if template["tools"])


def text_template():
    return next(template_id for template_id, template in TEMPLATES.items() if not template["tools"])


class LibraryPreviewTests(unittest.TestCase):
    def test_every_template_has_a_preview_binding(self):
        for template_id, template in TEMPLATES.items():
            agent = preview_agent(f"library-{template_id}")
            if template_id in RETIRED_TEMPLATES:
                self.assertIsNone(agent)
                continue
            self.assertEqual(agent["template_id"], template_id)
            self.assertEqual(agent["agent"], PREVIEW_AGENT)
            self.assertTrue(agent["preview"])
            self.assertEqual(agent["model_profile"], template["model_profile"])
            expected_tools = {tool["name"]: PREVIEW_AGENT for tool in template["tools"]}
            if expected_tools:
                expected_tools["search_policy_guidance"] = PREVIEW_AGENT
            self.assertEqual(agent["tools"], expected_tools)

    def test_agent_designer_is_a_toolless_conversation(self):
        agent = preview_agent(DESIGNER_ID, include_unfinished=False)
        self.assertEqual((agent["template_id"], agent["tools"], agent["preview"]), (DESIGNER_TEMPLATE, {}, True))
        self.assertNotIn(DESIGNER_TEMPLATE, TEMPLATES)
        client = FakeClient([Response([{"type": "message"}], text="Hi! What would you like to build?")])
        status, text, _ = asyncio.run(run_preview(client, template_id=DESIGNER_TEMPLATE, model="gpt-test",
                                                  prompt="Good morning", reasoning=True))
        self.assertEqual((status, text), ("completed", "Hi! What would you like to build?"))
        options = client.calls[0]
        self.assertEqual(options["instructions"], DESIGNER_INSTRUCTIONS)
        self.assertNotIn("tools", options)
        self.assertNotIn("include", options)
        self.assertFalse(options["store"])

    def test_instructions_replace_the_computed_ones_without_changing_the_tools(self):
        custom = demo_policy(text_template()) + "Summarize the notice."
        for template_id, expect_tools in ((text_template(), False), (tool_template(), True), (DESIGNER_TEMPLATE, False)):
            client = FakeClient([Response([{"type": "message"}], text="Done")])
            asyncio.run(run_preview(client, template_id=template_id, model="gpt-test", prompt="Go", reasoning=True,
                                    instructions=custom))
            self.assertEqual(client.calls[0]["instructions"], custom)
            self.assertEqual("tools" in client.calls[0], expect_tools)

    def test_agent_designer_knows_the_real_export_path(self):
        for phrase in ("Under Agents", "Take it to Foundry", "direct import from another Foundry project",
                       ".agent-bundle.zip", ".foundry-agent.json", "hosted-agent package", "README.md"):
            self.assertIn(phrase, DESIGNER_INSTRUCTIONS)
        self.assertNotIn("Under All agents", DESIGNER_INSTRUCTIONS)

    def test_agent_designer_knows_how_to_preserve_the_conversation(self):
        for phrase in ("Export conversation", "Save to history", "Save to shared history", "Saved history",
                       "this designer conversation", "Chats are not saved automatically",
                       "save again after adding replies", "Never tell them to paste into Saved history or Shared history",
                       "not the conversation", "does not create an agent or configure retrieval or tools"):
            self.assertIn(phrase, DESIGNER_INSTRUCTIONS)

    def test_agent_designer_writes_a_spec_naming_only_real_agents(self):
        self.assertIn("agent-spec", DESIGNER_INSTRUCTIONS)
        for key in ("instructions", "human_decision", "closest_template", "tools_needed"):
            self.assertIn(key, DESIGNER_INSTRUCTIONS)
        finished = [identifier for identifier in TEMPLATES if is_available(identifier, False)]
        self.assertTrue(finished)
        for identifier in finished:
            self.assertIn(identifier, DESIGNER_INSTRUCTIONS)
        for identifier in TEMPLATES:
            if identifier not in finished:
                self.assertNotIn(identifier, DESIGNER_INSTRUCTIONS)

    def test_unknown_or_malformed_ids_are_rejected(self):
        for identifier in ("library-", "library-missing-template", "Library-x", f"library-{text_template()}\n",
                           "customer-support-escalation", None, 3):
            self.assertIsNone(preview_agent(identifier))

    def test_tool_specs_are_strict_string_schemas(self):
        functions = create_demo_tools(tool_template(), PREVIEW_AGENT)
        for spec, function in zip(tool_specs(functions), functions, strict=True):
            self.assertEqual(spec["name"], function.__name__)
            self.assertTrue(spec["strict"])
            self.assertTrue(spec["description"])
            self.assertFalse(spec["parameters"]["additionalProperties"])
            self.assertEqual(spec["parameters"]["required"], list(spec["parameters"]["properties"]))
            self.assertTrue(all(value == {"type": "string"} for value in spec["parameters"]["properties"].values()))

    def test_bad_tool_calls_fail_closed(self):
        functions = {function.__name__: function for function in create_demo_tools("customer-support-escalation", PREVIEW_AGENT)}
        name = next(iter(functions))
        for call in ({"name": "missing", "arguments": "{}"}, {"name": name, "arguments": "not json"},
                     {"name": name, "arguments": "[]"}, {"name": name, "arguments": json.dumps({"extra": "x"})},
                     {"name": "lookup_support_account", "arguments": json.dumps({"account_id": "ACCT-999"})}):
            self.assertEqual(json.loads(run_tool(functions, call))["status"], "failed")

    def test_text_template_makes_one_call_without_tools(self):
        template_id = text_template()
        client = FakeClient([Response([{"type": "message"}], text="Draft notes")])
        status, text, output = asyncio.run(run_preview(client, template_id=template_id, model="gpt-test", prompt="Hello"))
        self.assertEqual((status, text, output), ("completed", "Draft notes", [{"type": "message"}]))
        options = client.calls[0]
        self.assertEqual(options["instructions"], demo_policy(template_id) + TEMPLATES[template_id]["instructions"])
        self.assertFalse(options["store"])
        self.assertEqual(options["model"], "gpt-test")
        self.assertNotIn("tools", options)
        self.assertNotIn("include", options)
        self.assertEqual(options["input"], [{"role": "user", "content": "Hello"}])

    def test_tool_calls_return_verifiable_simulated_receipts(self):
        template_id = "customer-support-escalation"
        functions = create_demo_tools(template_id, PREVIEW_AGENT)
        function = next(item for item in functions if item.__name__ == "lookup_support_account")
        arguments = {"account_id": "ACCT-DEMO-4091"}
        call = {"type": "function_call", "call_id": "call-1", "name": function.__name__, "arguments": json.dumps(arguments)}
        client = FakeClient([Response([{"type": "reasoning", "encrypted_content": "x"}, call]),
                             Response([{"type": "message"}], text="Answer")])
        history = [{"role": "user", "content": "Earlier"}, {"role": "assistant", "content": "Reply"},
                   {"role": "user", "content": "Look it up"}]
        status, text, output = asyncio.run(run_preview(client, template_id=template_id, model="gpt-test",
                                                       prompt=history, reasoning=True))
        self.assertEqual((status, text), ("completed", "Answer"))
        self.assertEqual(client.calls[0]["include"], ["reasoning.encrypted_content"])
        self.assertEqual(len(client.calls[0]["tools"]), len(functions))
        second = client.calls[1]["input"]
        self.assertEqual(second[:3], history)
        self.assertEqual(second[4], call)
        receipt = next(item for item in output if item["type"] == "function_call_output")
        self.assertEqual(receipt["call_id"], "call-1")
        parsed = json.loads(receipt["output"])
        self.assertEqual(parsed["status"], "succeeded")
        self.assertEqual(parsed["agent"], PREVIEW_AGENT)
        self.assertTrue(parsed["simulation"])
        self.assertEqual(history[2], {"role": "user", "content": "Look it up"})

    def test_finance_preview_runs_and_verifies_the_same_local_calculator(self):
        data = {
            "lines": [
                {"label": "Advisory", "quantity": "60", "billed_unit_price": "225.00", "printed_amount": "13500.00",
                 "contracted_unit_price": "200.00", "contracted_quantity": "60"},
                {"label": "Workshop", "quantity": "10", "billed_unit_price": "150.00", "printed_amount": "1500.00",
                 "contracted_unit_price": "150.00", "contracted_quantity": "10"},
                {"label": "Surcharge", "quantity": "1", "billed_unit_price": "850.00", "printed_amount": "850.00"},
            ],
            "printed_invoice_total": "16450.00",
        }
        calls = [{"type": "function_call", "call_id": "math", "name": "calculate_control_math",
                  "arguments": json.dumps({"control_data_json": json.dumps(data)})}]
        client = FakeClient([Response(calls), Response([{"type": "message"}], text="Answer")])
        status, _, transcript = asyncio.run(run_preview(
            client, template_id="finance-contract-control", model="gpt-test", prompt="Review sample invoice"))
        self.assertEqual(status, "completed")
        spec = next(tool for tool in client.calls[0]["tools"] if tool["name"] == "calculate_control_math")
        self.assertEqual(spec["parameters"]["required"], ["control_data_json"])
        receipts = execution_receipts(transcript, preview_agent("library-finance-contract-control")["tools"])
        self.assertEqual(len(receipts), 1)
        self.assertTrue(receipts[0]["verified"])
        result = json.loads(receipts[0]["output"].split("\n", 1)[1])
        self.assertEqual(result["line_amount_sum"], "$15,850.00")
        self.assertEqual(result["printed_total_error"], "$600.00")
        self.assertEqual(result["total_variance_vs_printed"], "$2,950.00")

    def test_purchasing_preview_executes_exact_quote_and_reports_invalid_input_explicitly(self):
        good_payload = {
            "lines": [
                {
                    "label": "Ergonomic Office Chair (Pro Mesh)",
                    "quantity": "45",
                    "unit_price": "245.00",
                    "discount_percent": "10",
                    "approved_vendor": True,
                }
            ],
            "shipping_fee": "350.00",
            "department_budget": "8500.00",
            "quotes_received": 1,
            "split_order_requested": True,
        }
        bad_payload = {"lines": []}
        for payload, succeeded in ((good_payload, True), (bad_payload, False)):
            with self.subTest(succeeded=succeeded):
                call = {"type": "function_call", "call_id": "quote", "name": "calculate_order_quote",
                        "arguments": json.dumps({"order_data_json": json.dumps(payload)})}
                client = FakeClient([Response([call]), Response([{"type": "message"}], text="Answer")])
                status, _, transcript = asyncio.run(run_preview(
                    client, template_id="purchasing-order-assistant", model="gpt-test", prompt="Check sample quote"))
                self.assertEqual(status, "completed")
                spec = next(tool for tool in client.calls[0]["tools"] if tool["name"] == "calculate_order_quote")
                self.assertEqual(spec["parameters"]["required"], ["order_data_json"])
                receipts = execution_receipts(transcript, preview_agent("library-purchasing-order-assistant")["tools"])
                self.assertEqual(receipts[0]["verified"], succeeded)
                if succeeded:
                    result = json.loads(receipts[0]["output"].split("\n", 1)[1])
                    self.assertEqual(result["grand_total"], "$10,272.50")
                    self.assertEqual(result["over_budget_by"], "$1,772.50")
                    self.assertIn("split_order_prohibited", result["policy_flags"])
                else:
                    failed = next(item for item in transcript if item["type"] == "function_call_output")
                    self.assertEqual(json.loads(failed["output"])["status"], "failed")
                    self.assertIn("lines", json.loads(failed["output"])["error"])
                    self.assertIsNone(receipts[0]["output"])

    def test_finance_invalid_control_input_fails_explicitly_and_can_be_corrected_in_the_next_round(self):
        bad = {"lines": [{"label": "One", "quantity": "1", "billed_unit_price": "10.00"}]}
        fixed = {"lines": [{"label": "One", "quantity": "1", "billed_unit_price": "10.00", "printed_amount": "10.00"}],
                 "printed_invoice_total": "10.00"}
        calls = [{"type": "function_call", "call_id": name, "name": "calculate_control_math",
                  "arguments": json.dumps({"control_data_json": json.dumps(value)})}
                 for name, value in (("missing", bad), ("copied", fixed))]
        client = FakeClient([Response([calls[0]]), Response([calls[1]]),
                             Response([{"type": "message"}], text="Answer")])
        status, _, transcript = asyncio.run(run_preview(
            client, template_id="finance-contract-control", model="gpt-test", prompt="Check sample invoice"))
        self.assertEqual(status, "completed")
        outputs = [json.loads(item["output"]) for item in transcript if item["type"] == "function_call_output"]
        self.assertEqual(outputs[0]["status"], "failed")
        receipts = execution_receipts(transcript, preview_agent("library-finance-contract-control")["tools"])
        self.assertEqual([receipt["verified"] for receipt in receipts], [False, True])
        self.assertEqual(json.loads(receipts[1]["output"].split("\n", 1)[1])["line_amount_sum"], "$10.00")

    def test_usage_is_summed_across_tool_rounds(self):
        call = {"type": "function_call", "call_id": "call-1", "name": "lookup_support_account",
                "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"})}
        first = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                 "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 8}}
        second = {"input_tokens": 150, "output_tokens": 40, "total_tokens": 190,
                  "input_tokens_details": {"cached_tokens": 64}, "output_tokens_details": {"reasoning_tokens": 12}}
        client = FakeClient([Response([call], usage=first, model="gpt-4.1-2025-04-14"),
                             Response([{"type": "message"}], text="Answer", usage=second,
                                      model="gpt-4.1-mini-2025-04-14")])
        usage = []
        asyncio.run(run_preview(client, template_id="customer-support-escalation", model="model-router", prompt="Check", usage=usage))
        self.assertEqual(summarize_usage(usage), {"input_tokens": 250, "output_tokens": 60, "total_tokens": 310,
                                                  "cached_tokens": 64, "reasoning_tokens": 20})
        self.assertEqual(model_observation("model-router", usage), {
            "deployment": "model-router",
            "calls": [
                {"reported_model": "gpt-4.1-2025-04-14", "model_status": "reported",
                 "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                           "cached_tokens": 0, "reasoning_tokens": 8}},
                {"reported_model": "gpt-4.1-mini-2025-04-14", "model_status": "reported",
                 "usage": {"input_tokens": 150, "output_tokens": 40, "total_tokens": 190,
                           "cached_tokens": 64, "reasoning_tokens": 12}},
            ],
        })
        self.assertEqual([call["model"] for call in client.calls], ["model-router", "model-router"])

    def test_each_routed_preview_round_logs_the_router_choice_but_no_prompt_or_reply_text(self):
        call = {"type": "function_call", "call_id": "call-1", "name": "lookup_support_account",
                "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"})}

        def routed(model):
            return {"model_router_details": {"mode": "balanced", "routing_trace": [
                {"attempts": [{"model": model, "result": {"status": 200}}]}]}}

        first = Response([call], model="gpt-fictional-a")
        first.model_selection_details = routed("gpt-fictional-a")
        second = Response([{"type": "message"}], text="Private reply text", model="gpt-fictional-b")
        second.model_selection_details = routed("gpt-fictional-b")
        client = FakeClient([first, second])
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            asyncio.run(run_preview(client, template_id="customer-support-escalation", model="model-router",
                                    prompt="Private prompt text"))
        lines = [line for line in logs.output if "router_turn" in line]
        self.assertEqual([json.loads(line.split("router_turn ", 1)[1])["attempts"] for line in lines],
                         [["gpt-fictional-a:200"], ["gpt-fictional-b:200"]])
        for text in ("Private prompt text", "Private reply text"):
            self.assertNotIn(text, "\n".join(logs.output))

    def test_content_filtered_preview_stops_immediately_without_continuing_tools(self):
        call = {"type": "function_call", "call_id": "call-1", "name": "lookup_support_account",
                "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"})}
        client = FakeClient([
            Response([call], status="incomplete", incomplete_details={"reason": "content_filter"}),
            Response([{"type": "message"}], text="Should never run"),
        ])
        with self.assertRaises(ContentFilterBlocked):
            asyncio.run(run_preview(client, template_id="customer-support-escalation", model="gpt-test", prompt="Check"))
        self.assertEqual(len(client.calls), 1)

    def test_model_observations_distinguish_missing_and_invalid_metadata(self):
        self.assertIsNone(model_observation("model-router", []))
        for model, expected in ((None, "not_reported"), ("", "not_reported"), ("   ", "not_reported"),
                                ("customer-support-escalation-agent:4", "not_reported"),
                                (True, "invalid"), ("bad\nprivate", "invalid"), ("gpt-4.1\n", "invalid"),
                                ("a" * 129, "invalid"), ("org/model:v1", "reported")):
            with self.subTest(model=model):
                record = usage_record(Response([], model=model, usage={"input_tokens": 10, "output_tokens": False}))
                observed = model_observation("fixed-model", [record])
                self.assertEqual(observed["deployment"], "fixed-model")
                call = observed["calls"][0]
                self.assertEqual(call["model_status"], expected)
                self.assertEqual(call["reported_model"], model if expected == "reported" else None)
                self.assertEqual(call["usage"], {"input_tokens": 10, "output_tokens": None, "total_tokens": None,
                                                 "cached_tokens": None, "reasoning_tokens": None})
                if expected == "invalid" and isinstance(model, str) and model:
                    self.assertNotIn(model, json.dumps(observed))
        missing = model_observation("model-router", [usage_record(Response([]))])["calls"][0]
        self.assertEqual(missing, {"reported_model": None, "model_status": "not_reported", "usage": None})

        # Hosted agent bare name matches agent_name -> not_reported, and metadata/model_extra fallback works.
        bare_agent = usage_record(
            Response([], model="customer-support-escalation-agent"),
            agent_name="customer-support-escalation-agent",
        )
        self.assertEqual((bare_agent["model_status"], bare_agent["reported_model"]), ("not_reported", None))

        fallback_meta = usage_record(
            SimpleNamespace(usage=None, model="", metadata={"served_model": "gpt-4.1-mini"}, model_extra={}),
            agent_name="customer-support-escalation-agent",
        )
        self.assertEqual((fallback_meta["model_status"], fallback_meta["reported_model"]), ("reported", "gpt-4.1-mini"))

        fallback_extra = usage_record(
            SimpleNamespace(usage=None, model="customer-support-escalation-agent:4", metadata={}, model_extra={"model": "gpt-4.1"}),
            agent_name="customer-support-escalation-agent",
        )
        self.assertEqual((fallback_extra["model_status"], fallback_extra["reported_model"]), ("reported", "gpt-4.1"))

    def test_each_preview_model_call_is_admitted_with_its_current_input_history(self):
        template_id = "customer-support-escalation"
        function = create_demo_tools(template_id, PREVIEW_AGENT)[0]
        call = {"type": "function_call", "call_id": "call-1", "name": function.__name__, "arguments": "{}"}
        client = FakeClient([Response([call]), Response([{"type": "message"}], text="Answer")])
        payloads = []

        def admit(payload):
            payloads.append(payload)
            if len(payloads) == 2:
                raise ModelBudgetWait(59)

        with patch("library_preview.run_tool", return_value="sample lookup result " * 100):
            with self.assertRaisesRegex(ModelBudgetWait, "configured limit"):
                asyncio.run(run_preview(client, template_id=template_id, model="gpt-test", prompt="Check",
                                        admit_model_call=admit))
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(payloads), 2)
        self.assertLess(estimate_input_tokens(payloads[0]), estimate_input_tokens(payloads[1]))

    def test_missing_usage_is_not_reported_as_zero(self):
        self.assertIsNone(summarize_usage([]))
        self.assertIsNone(summarize_usage([usage_record(Response([]))]))
        partial = [usage_record(Response([], usage={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12})),
                   usage_record(Response([], usage={"input_tokens": 5, "output_tokens": True, "total_tokens": -1}))]
        self.assertEqual(summarize_usage(partial), {"input_tokens": 15, "output_tokens": None, "total_tokens": None,
                                                    "cached_tokens": None, "reasoning_tokens": None})
        self.assertIsNone(summarize_usage([partial[0], usage_record(Response([]))]))
        dumped = SimpleNamespace(usage=SimpleNamespace(model_dump=lambda: {"input_tokens": 3, "output_tokens": 4,
                                                                            "total_tokens": 7}),
                                 model="gpt-4.1")
        sdk_record = usage_record(dumped)
        self.assertEqual(sdk_record["total_tokens"], 7)
        self.assertEqual((sdk_record["model_status"], sdk_record["reported_model"]), ("reported", "gpt-4.1"))

    def test_tool_calling_profile_omits_reasoning_include(self):
        template_id = tool_template()
        client = FakeClient([Response([{"type": "message"}], text="Answer")])
        asyncio.run(run_preview(client, template_id=template_id, model="gpt-test", prompt="Hi", reasoning=False))
        self.assertIn("tools", client.calls[0])
        self.assertNotIn("include", client.calls[0])

    def test_tool_loop_is_bounded(self):
        template_id = tool_template()
        function = create_demo_tools(template_id, PREVIEW_AGENT)[0]
        call = {"type": "function_call", "call_id": "loop", "name": function.__name__, "arguments": "{}"}
        client = FakeClient([Response([call]) for _ in range(MAX_TOOL_ROUNDS + 1)])
        status, text, _ = asyncio.run(run_preview(client, template_id=template_id, model="gpt-test", prompt="Hi"))
        self.assertEqual((status, text), ("incomplete", ""))
        self.assertEqual(len(client.calls), MAX_TOOL_ROUNDS + 1)

    def test_too_many_parallel_calls_stop(self):
        template_id = tool_template()
        function = create_demo_tools(template_id, PREVIEW_AGENT)[0]
        calls = [{"type": "function_call", "call_id": f"c{index}", "name": function.__name__, "arguments": "{}"}
                 for index in range(9)]
        client = FakeClient([Response(calls)])
        status, _, _ = asyncio.run(run_preview(client, template_id=template_id, model="gpt-test", prompt="Hi"))
        self.assertEqual(status, "incomplete")
        self.assertEqual(len(client.calls), 1)

    def test_non_completed_status_is_returned(self):
        client = FakeClient([Response([], status="incomplete", text="")])
        status, _, _ = asyncio.run(run_preview(client, template_id=text_template(), model="gpt-test", prompt="Hi"))
        self.assertEqual(status, "incomplete")

    def test_streaming_preview_emits_deltas_tool_status_and_reset_between_rounds(self):
        class FakeStream:
            def __init__(self, events):
                self._events = list(events)
                self.closed = False

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                self.closed = True

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._events:
                    raise StopAsyncIteration
                return self._events.pop(0)

        template_id = "customer-support-escalation"
        call = {"type": "function_call", "call_id": "call-1", "name": "lookup_support_account",
                "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"})}
        first_stream = FakeStream([
            SimpleNamespace(type="response.output_text.delta", delta="Checking "),
            SimpleNamespace(type="response.output_item.added", item=call),
            SimpleNamespace(type="response.completed", response=Response([call], text="Checking ")),
        ])
        second_stream = FakeStream([
            SimpleNamespace(type="response.output_text.delta", delta="Ready "),
            SimpleNamespace(type="response.output_text.delta", delta="now."),
            SimpleNamespace(type="response.completed", response=Response([{"type": "message"}], text="Ready now.")),
        ])
        client = FakeClient([first_stream, second_stream])
        seen = []

        async def collect(event):
            seen.append(event)

        status, text, transcript = asyncio.run(run_preview(
            client, template_id=template_id, model="gpt-test", prompt="Check ACCT-DEMO-4091", on_event=collect,
        ))
        self.assertEqual((status, text), ("completed", "Ready now."))
        self.assertTrue(all(call_opts["stream"] for call_opts in client.calls))
        self.assertTrue(first_stream.closed and second_stream.closed)
        self.assertEqual(seen, [
            {"type": "delta", "text": "Checking "},
            {"type": "status", "stage": "tool", "tool": "lookup_support_account"},
            {"type": "reset"},
            {"type": "status", "stage": "tool", "tool": "lookup_support_account"},
            {"type": "delta", "text": "Ready "},
            {"type": "delta", "text": "now."},
        ])
        receipts = execution_receipts(transcript, preview_agent(f"library-{template_id}")["tools"])
        self.assertEqual(len(receipts), 1)
        self.assertTrue(receipts[0]["verified"])

    def test_consume_response_stream_enforces_size_cap_and_maps_content_filter(self):
        async def too_large():
            yield SimpleNamespace(type="response.output_text.delta", delta="abcdef")
            yield SimpleNamespace(type="response.output_text.delta", delta="ghijk")

        async def noop(_event):
            return None

        with self.assertRaises(StreamTooLargeError):
            asyncio.run(consume_response_stream(too_large(), on_event=noop, max_chars=8))

        async def filtered():
            yield SimpleNamespace(type="error", code="content_filter")

        with self.assertRaises(ContentFilterBlocked):
            asyncio.run(consume_response_stream(filtered(), on_event=noop))

    def test_consume_response_stream_suppresses_trailing_full_text_replay_delta(self):
        full = "## Result\nAccount ACCT-DEMO-4091 checked; escalate $750 credit."

        async def replay_stream():
            yield SimpleNamespace(type="response.output_text.delta", item_id="m1", content_index=0, delta=full[:25])
            yield SimpleNamespace(type="response.output_text.delta", item_id="m1", content_index=0, delta=full[25:])
            # Exact trailing full-text replay emitted by unpatched hosted containers on .done
            yield SimpleNamespace(type="response.output_text.delta", item_id="m1", content_index=0, delta=full)
            yield SimpleNamespace(
                type="response.completed",
                response=Response([{"type": "message"}], text=full + full),
            )

        seen = []

        async def collect(event):
            seen.append(event)

        asyncio.run(consume_response_stream(replay_stream(), on_event=collect))
        self.assertEqual("".join(e["text"] for e in seen if e["type"] == "delta"), full)

    def test_usage_record_falls_back_to_metadata_and_model_extra_model(self):
        from_metadata = SimpleNamespace(
            usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            model=None,
            metadata={"model": "gpt-4.1-mini"},
            model_extra={},
        )
        rec = usage_record(from_metadata)
        self.assertEqual((rec["reported_model"], rec["model_status"]), ("gpt-4.1-mini", "reported"))

        from_extra = SimpleNamespace(
            usage=None,
            model=None,
            metadata=None,
            model_extra={"model": "gpt-5.4"},
        )
        rec_extra = usage_record(from_extra)
        self.assertEqual((rec_extra["reported_model"], rec_extra["model_status"]), ("gpt-5.4", "reported"))

        missing = SimpleNamespace(usage=None, model=None, metadata={}, model_extra={})
        rec_missing = usage_record(missing)
        self.assertEqual((rec_missing["reported_model"], rec_missing["model_status"]), (None, "not_reported"))

    def test_agent_designer_guides_plain_english_instructions_without_boilerplate(self):
        self.assertIn("plain-English", DESIGNER_INSTRUCTIONS)
        self.assertIn("zero repetitive legalistic boilerplate", DESIGNER_INSTRUCTIONS)
        self.assertIn("state caveats once clearly", DESIGNER_INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
