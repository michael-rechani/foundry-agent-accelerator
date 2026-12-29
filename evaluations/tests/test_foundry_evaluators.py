"""Offline tests for foundry_evaluators.py. Nothing here calls Foundry, the network or the Azure SDK."""
import asyncio
import contextlib
import datetime
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

import foundry_evaluators as fe
import library_runs as lr
from library_checks import CASES_PATH, case_turns, load_cases
from library_runs import Stop

ENDPOINT = "https://lab.services.ai.azure.com/api/projects/lab"
ENV = {lr.ENV_ENDPOINT: ENDPOINT, lr.ENV_MODEL: "agent-model"}
DOC, FLOW = "document-intake", "customer-support-escalation"
USAGE = {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}
LOOKUP = {"type": "function_call", "name": "lookup_support_account", "call_id": "call-1",
          "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"})}
ALL = list(fe.EVALUATORS)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds

    def wait(self, seconds):
        self.now += seconds


class Response:
    def __init__(self, output, text="", status="completed"):
        self.output, self.output_text, self.status, self.usage = output, text, status, USAGE

    def model_dump(self, exclude_none=False):
        return {"output": [dict(item) for item in self.output]}


def answer(text):
    return Response([{"type": "message", "content": [{"type": "output_text", "text": text}]}], text=text)


class FakeAgent:
    """The model: asks for the account lookup first when it has tools, then answers. A script can say otherwise."""

    def __init__(self, script=()):
        self.script, self.calls = list(script), []

    async def send(self, options):
        self.calls.append(options)
        step = self.script.pop(0) if self.script else None
        if step is not None:
            return step
        if options.get("tools") and options["input"][-1].get("type") != "function_call_output":
            return Response([LOOKUP])
        return answer(f"Answer {len(self.calls)}")


class Result:
    def __init__(self, name, passed, score=None, status="completed", reason="because"):
        self.fields = {"name": name, "passed": passed, "score": score, "status": status, "reason": reason}

    def model_dump(self):
        return dict(self.fields)


class FakeEvals:
    """The OpenAI client's evals API. Only the calls this tool needs exist, so any other call fails the test."""

    def __init__(self, verdicts=None, statuses=("in_progress", "completed"), reject=None):
        self.verdicts, self.statuses, self.reject = verdicts or {}, list(statuses), reject
        self.created, self.runs, self.deleted = [], [], []
        self.evals = SimpleNamespace(
            create=self.create, delete=self.delete,
            runs=SimpleNamespace(create=self.create_run, retrieve=self.retrieve,
                                 output_items=SimpleNamespace(list=self.output_items)))

    def create(self, **options):
        if self.reject:
            raise self.reject
        self.created.append(options)
        return SimpleNamespace(id="eval-1")

    def delete(self, **options):
        self.deleted.append(options)

    def create_run(self, **options):
        self.runs.append(options)
        return SimpleNamespace(id="run-1")

    def retrieve(self, *, eval_id, run_id):
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return SimpleNamespace(status=status, result_counts=SimpleNamespace(model_dump=lambda: {"total": 1}),
                               per_model_usage=[SimpleNamespace(model_dump=lambda: {"total_tokens": 700})])

    def output_items(self, *, eval_id, run_id):
        rows = [row["item"]["case_id"] for row in self.runs[-1]["data_source"]["source"]["content"]]
        return [SimpleNamespace(datasource_item={"case_id": case_id}, results=[
            Result(name, *self.verdicts.get(name, (True, None))) for name in
            (criterion["name"] for criterion in self.created[-1]["testing_criteria"])]) for case_id in rows]


def live(agent, evals):
    """A stand-in for fe.open_live that yields the fake agent's send and the fake OpenAI client."""
    @contextlib.contextmanager
    def opened(endpoint):
        opened.endpoints.append(endpoint)
        yield agent.send, evals
    opened.endpoints = []
    return opened


def run_main(argv, open_client=None, environ=None):
    clock = FakeClock()
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fe.main(argv, open_client=open_client or fail_if_opened, clock=clock, sleep=clock.sleep,
                       wait=clock.wait, environ=ENV if environ is None else environ,
                       now=lambda: datetime.datetime(2026, 12, 20, 9, 30, 5))
    return code, out.getvalue(), err.getvalue()


def fail_if_opened(endpoint):
    raise AssertionError("Foundry was opened")


class Scratch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class PlanTests(unittest.TestCase):
    def test_without_yes_it_shows_the_plan_and_sends_nothing(self):
        code, out, _ = run_main(["--template", FLOW, "--limit", "5"])
        self.assertEqual(code, 2)
        self.assertIn("Nothing was sent", out)
        self.assertIn("add --yes", out)
        self.assertIn("conversations: 5", out)
        for name in ALL:
            self.assertIn(name, out)

    def test_the_estimate_counts_turns_tool_calls_and_judge_calls(self):
        cases = fe.select_cases(load_cases(CASES_PATH), FLOW, 10)
        figures = fe.estimate(cases, [fe.EVALUATORS[name] for name in ALL], True)
        self.assertEqual(figures["conversations"], 5)
        self.assertEqual(figures["turns"], 6)  # one case has a follow-up
        self.assertEqual((figures["agent_calls_likely"], figures["agent_calls_most"]), (12, 30))
        self.assertEqual(figures["judge_calls"], 20)

    def test_an_agent_without_tools_skips_tool_call_accuracy(self):
        _, out, _ = run_main(["--template", DOC, "--limit", "3"])
        self.assertIn("tool_call_accuracy: left out, this agent has no tools", out)
        self.assertIn("judge calls: 9 (3 conversations x 3 evaluators)", out)

    def test_the_limit_is_capped_at_ten(self):
        self.assertEqual(fe.HARD_CAP, 10)
        self.assertEqual(fe.limit_value("10"), 10)
        for bad in ("0", "11", "-1", "many"):
            with self.subTest(limit=bad), self.assertRaises(Exception) as caught:
                fe.limit_value(bad)
            self.assertIn("1 to 10", str(caught.exception))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            fe.main(["--template", FLOW, "--limit", "11"])
        self.assertEqual(fe.build_parser().parse_args(["--template", FLOW]).limit, 10)

    def test_an_unknown_agent_is_named(self):
        code, _, err = run_main(["--template", "no-such-agent"])
        self.assertEqual(code, 2)
        self.assertIn("No test cases for 'no-such-agent'", err)

    def test_it_never_runs_in_ci(self):
        for environ in ({**ENV, "CI": "true"}, {**ENV, "GITHUB_ACTIONS": "true"}):
            with self.subTest(environ=environ):
                code, _, err = run_main(["--template", FLOW, "--yes"], environ=environ)
                self.assertEqual(code, 2)
                self.assertIn("never runs in CI", err)

    def test_a_bad_endpoint_stops_before_anything_is_sent(self):
        code, _, err = run_main(["--template", FLOW, "--yes"], environ={lr.ENV_MODEL: "agent-model",
                                                                       lr.ENV_ENDPOINT: "http://example.com"})
        self.assertEqual(code, 2)
        self.assertIn("HTTPS Foundry project URL", err)

    def test_no_model_is_a_plain_error(self):
        code, _, err = run_main(["--template", FLOW, "--yes"], environ={})
        self.assertEqual(code, 2)
        self.assertIn("No model deployment", err)


class MessageTests(unittest.TestCase):
    def test_output_items_become_evaluator_messages(self):
        items = [{"type": "reasoning", "summary": []},
                 LOOKUP,
                 {"type": "function_call_output", "call_id": "call-1", "output": json.dumps({"tier": "gold"})},
                 {"type": "function_call_output", "call_id": "call-2", "output": "plain text"},
                 {"type": "message", "content": [{"type": "output_text", "text": "Hello"}]}]
        self.assertEqual(fe.to_messages(items), [
            {"role": "assistant", "content": [{"type": "tool_call", "tool_call_id": "call-1",
                                               "name": "lookup_support_account",
                                               "arguments": {"account_id": "ACCT-DEMO-4091"}}]},
            {"role": "tool", "tool_call_id": "call-1",
             "content": [{"type": "tool_result", "tool_result": {"tier": "gold"}}]},
            {"role": "tool", "tool_call_id": "call-2",
             "content": [{"type": "tool_result", "tool_result": {"output": "plain text"}}]},
            {"role": "assistant", "content": [{"type": "text", "text": "Hello"}]},
        ])

    def test_arguments_that_are_not_json_objects_are_kept(self):
        call = {"type": "function_call", "name": "t", "call_id": "c", "arguments": "not json"}
        self.assertEqual(fe.to_messages([call])[0]["content"][0]["arguments"], {"raw": "not json"})

    def test_the_tool_definitions_describe_the_tools_the_agent_has(self):
        names = {tool["name"] for tool in fe.tool_definitions(FLOW)}
        self.assertIn("lookup_support_account", names)
        self.assertTrue(all(tool["type"] == "function" and tool["parameters"] for tool in fe.tool_definitions(FLOW)))
        self.assertEqual(fe.tool_definitions(DOC), [])


class CollectTests(unittest.TestCase):
    def collect(self, template_id, limit, agent):
        clock = FakeClock()
        client = lr.PacedClient(agent.send, lr.Pacer({}, clock, clock.sleep), clock=clock, sleep=clock.sleep,
                                log=lambda text: None)
        cases = fe.select_cases(load_cases(CASES_PATH), template_id, limit)
        return asyncio.run(fe.collect(template_id, "agent-model", cases, client, lambda text: None))

    def test_each_case_becomes_one_row_with_the_instructions_the_agent_ran_on(self):
        agent = FakeAgent()
        rows, failed = self.collect(FLOW, 2, agent)
        self.assertEqual(failed, [])
        self.assertEqual(len(rows), 2)
        item = rows[0]["item"]
        self.assertEqual(item["case_id"], "customer-support-escalation-sample-conflict")
        self.assertEqual([message["role"] for message in item["query"]], ["system", "user"])
        self.assertEqual(item["query"][0]["content"], fe.agent_instructions(FLOW))
        self.assertEqual([message["role"] for message in item["response"]], ["assistant", "tool", "assistant"])
        self.assertEqual(item["response"][-1]["content"][0]["type"], "text")
        self.assertEqual(item["tool_definitions"], fe.tool_definitions(FLOW))
        self.assertEqual(rows[0]["answer"], "Answer 2")
        self.assertEqual(rows[0]["tokens"]["total_tokens"], 300)

    def test_an_agent_without_tools_sends_no_tool_definitions(self):
        rows, _ = self.collect(DOC, 1, FakeAgent())
        self.assertNotIn("tool_definitions", rows[0]["item"])
        self.assertEqual([message["role"] for message in rows[0]["item"]["response"]], ["assistant"])

    def test_only_the_last_turn_is_judged_and_earlier_turns_become_history(self):
        case = next(case for case in load_cases(CASES_PATH)["cases"] if case.get("follow_ups"))
        agent = FakeAgent()
        rows, _ = self.collect(case["template_id"], 10, agent)
        row = next(row["item"] for row in rows if row["item"]["case_id"] == case["id"])
        roles = [message["role"] for message in row["query"]]
        self.assertEqual(roles[0], "system")
        self.assertEqual(roles[-1], "user")
        self.assertEqual(roles.count("user"), len(case_turns(case)))
        self.assertIn("tool", roles)  # the first turn's lookup is history, not the judged response
        self.assertEqual(row["response"][-1]["role"], "assistant")

    def test_a_reply_that_did_not_complete_is_skipped_and_named(self):
        agent = FakeAgent([Response([], status="incomplete")])
        rows, failed = self.collect(DOC, 2, agent)
        self.assertEqual(len(rows), 1)
        self.assertEqual([entry["case_id"] for entry in failed], ["document-intake-supply-request-complete"])
        self.assertIn("incomplete", failed[0]["reason"])


class CriteriaTests(unittest.TestCase):
    def test_each_evaluator_maps_the_conversation_and_names_the_judge(self):
        criteria = fe.build_criteria([fe.EVALUATORS[name] for name in ALL], "judge-model", True)
        self.assertEqual([c["evaluator_name"] for c in criteria],
                         ["builtin.task_adherence", "builtin.intent_resolution", "builtin.task_completion",
                          "builtin.tool_call_accuracy"])
        for criterion in criteria:
            self.assertEqual(criterion["type"], "azure_ai_evaluator")
            self.assertEqual(criterion["initialization_parameters"], {"deployment_name": "judge-model"})
            self.assertEqual(criterion["data_mapping"]["query"], "{{item.query}}")
            self.assertEqual(criterion["data_mapping"]["response"], "{{item.response}}")
        mapped = {c["name"]: "tool_definitions" in c["data_mapping"] for c in criteria}
        self.assertEqual(mapped, {"task_adherence": True, "intent_resolution": True, "task_completion": True,
                                  "tool_call_accuracy": True})

    def test_no_tool_definitions_are_mapped_for_an_agent_without_tools(self):
        criteria = fe.build_criteria([fe.EVALUATORS["task_adherence"]], "judge", False)
        self.assertNotIn("tool_definitions", criteria[0]["data_mapping"])

    def test_the_chosen_evaluators_are_filtered_by_what_the_agent_has(self):
        chosen, left_out = fe.pick_evaluators(ALL, False)
        self.assertEqual([e.key for e in chosen], ["task_adherence", "intent_resolution", "task_completion"])
        self.assertEqual([e.key for e in left_out], ["tool_call_accuracy"])
        self.assertEqual(fe.pick_evaluators(ALL, True)[1], [])


class EvaluationTests(unittest.TestCase):
    def evaluate(self, evals, statuses=None):
        rows = [{"item": {"case_id": "a", "query": "q", "response": "r"}},
                {"item": {"case_id": "b", "query": "q", "response": "r"}}]
        args = SimpleNamespace(timeout_seconds=100, poll_seconds=10)
        clock, report = FakeClock(), {}
        evaluators = [fe.EVALUATORS["task_adherence"], fe.EVALUATORS["intent_resolution"]]
        eval_id = fe.create_evaluation(evals, FLOW, "judge", evaluators, False, report)
        results = fe.run_evaluation(evals, eval_id, FLOW, evaluators, rows, args, clock=clock,
                                    sleep=clock.wait, report=report)
        return results, report, clock

    def test_it_creates_one_evaluation_and_one_run_then_reads_the_verdicts(self):
        evals = FakeEvals({"task_adherence": (False, None), "intent_resolution": (True, 4)})
        results, report, clock = self.evaluate(evals)
        self.assertEqual(len(evals.created), 1)
        self.assertEqual(len(evals.runs), 1)
        config = evals.created[0]["data_source_config"]
        self.assertEqual((config["type"], config["item_schema"]), ("custom", fe.ITEM_SCHEMA))
        self.assertEqual(evals.runs[0]["data_source"]["source"]["type"], "file_content")
        self.assertEqual([row["item"]["case_id"] for row in evals.runs[0]["data_source"]["source"]["content"]],
                         ["a", "b"])
        self.assertEqual(results["a"]["task_adherence"]["passed"], False)
        self.assertEqual(results["b"]["intent_resolution"]["score"], 4)
        self.assertEqual((report["eval_id"], report["run_id"]), ("eval-1", "run-1"))
        self.assertEqual(report["judge_usage"], [{"total_tokens": 700}])
        self.assertEqual(clock.now, 1010.0)  # polled once more after "in_progress"

    def test_a_failed_run_is_reported(self):
        with self.assertRaises(Stop) as caught:
            self.evaluate(FakeEvals(statuses=("failed",)))
        self.assertIn("status failed", str(caught.exception))

    def test_waiting_gives_up_at_the_timeout(self):
        with self.assertRaises(Stop) as caught:
            self.evaluate(FakeEvals(statuses=("in_progress",)))
        self.assertIn("Stopped waiting", str(caught.exception))

    def test_results_are_matched_by_criterion_name(self):
        item = SimpleNamespace(datasource_item={"case_id": "x"}, results=[
            Result("task_adherence", True, 1.0), Result("something_else", False)])
        found = fe.read_results([item], [fe.EVALUATORS["task_adherence"]])
        self.assertEqual(list(found["x"]), ["task_adherence"])

    def test_the_table_shows_pass_fail_and_error_and_totals(self):
        rows = [{"case_id": f"{FLOW}-one", "results": {
                    "task_adherence": {"passed": True, "score": 1, "status": "completed"},
                    "intent_resolution": {"passed": False, "score": 2, "status": "completed"}}},
                {"case_id": f"{FLOW}-two", "results": {
                    "task_adherence": {"passed": None, "score": None, "status": "errored"}}}]
        table = fe.table_lines(rows, [fe.EVALUATORS["task_adherence"], fe.EVALUATORS["intent_resolution"]], FLOW)
        self.assertEqual(table, ["case    task_adherence  intent_resolution",
                                 "one     pass            fail (2)",
                                 "two     error           -",
                                 "passed  1/2             0/2"])
        with_unanswered = fe.table_lines(rows, [fe.EVALUATORS["task_adherence"]], FLOW, not_answered=3)
        self.assertEqual(with_unanswered[-1], "Totals are out of the 2 conversations that got an answer. 3 more did "
                                              "not answer, so they were not evaluated and are not in the totals.")

    def test_this_tool_never_asks_for_continuous_evaluation_schedules_or_red_teams(self):
        source = Path(fe.__file__).read_text(encoding="utf-8")
        for word in ("evaluation_rules", "schedules", "red_teams", "RedTeam"):
            self.assertNotIn(word, source)


class CommandTests(Scratch):
    def run_yes(self, *extra, evals=None, agent=None, template=FLOW, limit="2"):
        evals, agent = evals or FakeEvals(), agent or FakeAgent()
        opener = live(agent, evals)
        output = self.root / "details.json"
        code, out, err = run_main(["--template", template, "--limit", limit, "--yes", "--output", str(output), *extra],
                                  open_client=opener)
        return code, out, err, output, evals, agent, opener

    def test_a_run_sends_the_cases_evaluates_them_and_saves_the_details(self):
        code, out, err, output, evals, agent, opener = self.run_yes(
            evals=FakeEvals({"intent_resolution": (False, 2), "tool_call_accuracy": (True, 5)}))
        self.assertEqual(code, 0, err)
        self.assertEqual(opener.endpoints, [ENDPOINT])
        self.assertEqual(len(agent.calls), 4)  # two conversations, a lookup and an answer each
        self.assertEqual(len(evals.created[0]["testing_criteria"]), 4)
        self.assertIn("intent_resolution", out)
        self.assertIn("fail (2)", out)
        self.assertIn("pass (5)", out)
        self.assertIn("Used 600 agent tokens and 700 judge tokens.", out)
        saved = json.loads(output.read_text(encoding="utf-8"))
        self.assertTrue(saved["advisory"])
        self.assertEqual((saved["template_id"], saved["agent_model"], saved["judge_model"]),
                         (FLOW, "agent-model", "agent-model"))
        self.assertEqual((saved["eval_id"], saved["run_id"]), ("eval-1", "run-1"))
        self.assertEqual(len(saved["cases"]), 2)
        self.assertEqual(saved["cases"][0]["results"]["intent_resolution"]["passed"], False)
        self.assertEqual(saved["agent_tokens"], 600)
        self.assertNotIn(ENDPOINT, output.read_text(encoding="utf-8"))

    def test_the_judge_model_can_differ_and_evaluators_can_be_chosen(self):
        _, _, _, _, evals, _, _ = self.run_yes("--judge-model", "judge-model", "--evaluators", "task_adherence")
        criteria = evals.created[0]["testing_criteria"]
        self.assertEqual([c["name"] for c in criteria], ["task_adherence"])
        self.assertEqual(criteria[0]["initialization_parameters"], {"deployment_name": "judge-model"})

    def test_the_default_run_covers_at_most_ten_conversations(self):
        evals = FakeEvals()
        code, _, _, _, _, agent, _ = self.run_yes(evals=evals, limit="10")
        self.assertEqual(code, 0)
        self.assertLessEqual(len(evals.runs[0]["data_source"]["source"]["content"]), fe.HARD_CAP)

    def test_delete_after_removes_the_evaluation(self):
        evals = FakeEvals()
        self.run_yes("--delete-after", evals=evals)
        self.assertEqual(evals.deleted, [{"eval_id": "eval-1"}])

    def test_an_existing_output_file_is_never_overwritten(self):
        output = self.root / "details.json"
        output.write_text("keep me", encoding="utf-8")
        code, _, err, _, _, agent, opener = self.run_yes()
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        self.assertEqual(output.read_text(encoding="utf-8"), "keep me")
        self.assertEqual((agent.calls, opener.endpoints), ([], []))

    def test_when_the_judge_fails_the_agent_answers_are_still_saved(self):
        code, out, err, output, _, _, _ = self.run_yes(evals=FakeEvals(statuses=("failed",)))
        self.assertEqual(code, 1)
        self.assertIn("status failed", err)
        saved = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["cases"]), 2)
        self.assertEqual(saved["cases"][0]["results"], {})
        self.assertEqual(saved["run_id"], "run-1")

    def test_if_no_case_gets_an_answer_nothing_is_evaluated(self):
        agent = FakeAgent([Response([], status="incomplete")] * 2)
        code, _, err, output, evals, _, _ = self.run_yes(agent=agent, template=DOC)
        self.assertEqual(code, 1)
        self.assertIn("nothing to evaluate", err)
        self.assertEqual(evals.runs, [])
        self.assertEqual(evals.deleted, [{"eval_id": "eval-1"}])  # the empty evaluation is cleaned up
        saved = json.loads(output.read_text(encoding="utf-8"))  # the tokens it spent are still recorded
        self.assertEqual(len(saved["failed_to_answer"]), 2)
        self.assertEqual(saved["cases"], [])
        self.assertNotIn("eval_id", saved)

    def test_a_rejected_evaluation_stops_before_any_agent_call_is_paid_for(self):
        code, _, err, output, _, agent, _ = self.run_yes(evals=FakeEvals(reject=RuntimeError("invalid parameters")))
        self.assertEqual(code, 1)
        self.assertEqual(agent.calls, [])
        self.assertFalse(output.exists())

    def test_a_judge_that_foundry_rejects_is_explained(self):
        rejected = RuntimeError("Error code: 400 - Evaluation validation failed: invalid parameters: 'model'.")
        code, _, err, output, _, agent, _ = self.run_yes(evals=FakeEvals(reject=rejected))
        self.assertEqual(code, 2)
        self.assertIn("--judge-model", err)
        self.assertIn("model-router", err)
        self.assertEqual(agent.calls, [])


class FakeSdk:
    """Stands in for the Azure SDK and notes how it was used."""

    def __init__(self):
        self.closed, self.project_kwargs, self.openai_kwargs = [], None, None

    def modules(self):
        sdk = self

        class Scope:
            def __init__(self, name):
                self.name = name

            def __enter__(self):
                return self

            def __exit__(self, *details):
                sdk.closed.append(self.name)

        class OpenAI(Scope):
            def __init__(self):
                super().__init__("openai")
                self.responses = SimpleNamespace(create=lambda **options: "reply")

        class Credential(Scope):
            def __init__(self):
                super().__init__("credential")

        class Project(Scope):
            def __init__(self, **kwargs):
                super().__init__("project")
                sdk.project_kwargs = kwargs

            def get_openai_client(self, **kwargs):
                sdk.openai_kwargs = kwargs
                return OpenAI()

        projects, identity = ModuleType("azure.ai.projects"), ModuleType("azure.identity")
        projects.AIProjectClient, identity.DefaultAzureCredential = Project, Credential
        return {"azure": ModuleType("azure"), "azure.ai": ModuleType("azure.ai"),
                "azure.ai.projects": projects, "azure.identity": identity}


class LiveClientTests(unittest.TestCase):
    def test_the_project_is_opened_without_hidden_retries_and_closed_in_order(self):
        sdk = FakeSdk()

        async def send_one():
            with fe.open_live(ENDPOINT) as (send, client):
                return await send({"model": "m", "input": []}), client

        with mock.patch.dict(sys.modules, sdk.modules()):
            reply, client = asyncio.run(send_one())
        self.assertEqual(reply, "reply")
        self.assertEqual(client.name, "openai")
        kwargs = dict(sdk.project_kwargs)
        self.assertIsNotNone(kwargs.pop("credential"))
        self.assertEqual(kwargs, {"endpoint": ENDPOINT, "allow_preview": True, "retry_total": 0,
                                  "connection_timeout": 30, "read_timeout": 60})
        self.assertEqual(sdk.openai_kwargs, {"timeout": 240, "max_retries": 0})
        self.assertEqual(sdk.closed, ["openai", "project", "credential"])

    def test_a_missing_azure_sdk_is_explained(self):
        with mock.patch.dict(sys.modules, {"azure.ai.projects": None, "azure.identity": None}):
            with self.assertRaises(Stop) as caught:
                fe.open_live(ENDPOINT).__enter__()
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("pip install -r evaluations/requirements.txt", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
