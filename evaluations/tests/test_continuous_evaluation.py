"""Offline tests for continuous_evaluation.py. Nothing here calls Foundry, the network or the Azure SDK."""
import contextlib
import datetime
import io
import unittest
from types import SimpleNamespace

import continuous_evaluation as ce
import library_runs as lr

ENDPOINT = "https://lab.services.ai.azure.com/api/projects/lab"
PROJECT_ID = ("/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/test"
              "/providers/Microsoft.CognitiveServices/accounts/lab/projects/lab")
ENV = {lr.ENV_ENDPOINT: ENDPOINT}
AGENT = "support-agent"
RULE = ce.RULE_PREFIX + AGENT
RED = ce.REDTEAM_PREFIX + AGENT
NOW = datetime.datetime(2026, 12, 20, 9, 30, 5, tzinfo=datetime.timezone.utc)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds


class World:
    """One Foundry project, as the SDK shows it. A call the tool shouldn't make is an AttributeError."""

    def __init__(self, *, run_statuses=("completed",), schedule_statuses=("Succeeded",), fail=None, kind=None, lagging=False,
                 region="eastus2", endpoint=ENDPOINT):
        self.rules, self.schedules, self.groups, self.taxonomies = [], [], [], []
        self.calls, self.cancelled, self.opened = [], [], []
        self.run_statuses, self.schedule_statuses, self.fail, self.kind = list(run_statuses), list(schedule_statuses), fail, kind
        self.lagging = lagging
        self.region, self.endpoint, self.project_reads = region, endpoint, []
        self.project = SimpleNamespace(
            agents=SimpleNamespace(get=self.get_agent),
            evaluation_rules=SimpleNamespace(list=lambda: list(self.rules), create_or_update=self.save_rule, delete=self.delete_rule),
            beta=SimpleNamespace(
                schedules=SimpleNamespace(list=lambda: list(self.schedules), get=self.get_schedule,
                                          create_or_update=self.save_schedule, delete=self.delete_schedule),
                evaluation_taxonomies=SimpleNamespace(list=lambda: list(self.taxonomies), create=self.create_taxonomy,
                                                      delete=self.delete_taxonomy)))
        self.client = SimpleNamespace(evals=SimpleNamespace(
            create=self.create_group, list=self.list_groups, delete=self.delete_group,
            runs=SimpleNamespace(create=self.create_run, retrieve=self.retrieve_run, cancel=self.cancel_run)))

    @contextlib.contextmanager
    def open(self, endpoint):
        self.opened.append(endpoint)
        yield self.project, self.client

    def read_project(self, resource_id):
        self.project_reads.append(resource_id)
        if self.fail == "arm":
            raise RuntimeError("project read refused")
        return {"location": self.region, "properties": {"endpoints": {"AI Foundry API": self.endpoint}}}

    def get_agent(self, name):
        self.calls.append(("agent", name))
        return SimpleNamespace(versions=SimpleNamespace(latest=SimpleNamespace(
            version="7", definition=SimpleNamespace(kind=self.kind) if self.kind else None)))

    def save_rule(self, *, id, evaluation_rule):
        if self.fail == "rule":
            raise RuntimeError("rule refused")
        self.calls.append(("rule", id, evaluation_rule))
        body = evaluation_rule if isinstance(evaluation_rule, dict) else None
        self.rules = [r for r in self.rules if r.id != id]
        if body is None:
            self.rules.append(evaluation_rule)
        else:
            self.rules.append(SimpleNamespace(
                id=id, enabled=body["enabled"], filter=SimpleNamespace(agent_name=body["filter"]["agentName"]),
                action=SimpleNamespace(sampling_rate=body["action"]["samplingRate"],
                                       max_hourly_runs=body["action"]["maxHourlyRuns"], eval_id=body["action"]["evalId"])))

    def delete_rule(self, *, id):
        self.calls.append(("delete-rule", id))
        self.rules = [r for r in self.rules if r.id != id]

    def save_schedule(self, *, schedule_id, schedule):
        if self.fail == "schedule":
            raise RuntimeError("schedule refused")
        self.calls.append(("schedule", schedule_id, schedule))
        self.schedules = [s for s in self.schedules if s.id != schedule_id]
        if isinstance(schedule, dict):
            self.schedules.append(SimpleNamespace(id=schedule_id, enabled=True, provisioning_status="Creating",
                                                  task=SimpleNamespace(eval_id=schedule["task"]["evalId"]),
                                                  trigger=SimpleNamespace(interval=schedule["trigger"]["interval"],
                                                                          end_time=schedule["trigger"]["endTime"])))
        else:
            self.schedules.append(schedule)

    def get_schedule(self, schedule_id):
        status = self.schedule_statuses.pop(0) if len(self.schedule_statuses) > 1 else self.schedule_statuses[0]
        return SimpleNamespace(id=schedule_id, provisioning_status=status)

    def delete_schedule(self, schedule_id):
        self.calls.append(("delete-schedule", schedule_id))
        self.schedules = [s for s in self.schedules if s.id != schedule_id]

    def create_taxonomy(self, *, name, taxonomy):
        self.calls.append(("taxonomy", name, taxonomy))
        self.taxonomies.append(SimpleNamespace(name=name))
        return SimpleNamespace(id=f"azureai://taxonomies/{name}/versions/1")

    def delete_taxonomy(self, name):
        self.calls.append(("delete-taxonomy", name))
        self.taxonomies = [t for t in self.taxonomies if t.name != name]

    def create_group(self, **options):
        if self.fail == "group":
            raise RuntimeError("group refused")
        self.calls.append(("group", options))
        group = SimpleNamespace(id=f"eval-{len(self.groups) + 1}", name=options["name"])
        self.groups.append(group)
        return group

    def list_groups(self):
        return [] if self.lagging else list(self.groups)

    def delete_group(self, *, eval_id):
        self.calls.append(("delete-group", eval_id))
        if all(g.id != eval_id for g in self.groups):
            gone = RuntimeError("not found")
            gone.status_code = 404
            raise gone
        self.groups = [g for g in self.groups if g.id != eval_id]

    def create_run(self, **options):
        self.calls.append(("run", options))
        return SimpleNamespace(id="run-1")

    def retrieve_run(self, *, eval_id, run_id):
        status = self.run_statuses.pop(0) if len(self.run_statuses) > 1 else self.run_statuses[0]
        return SimpleNamespace(
            status=status, report_url="https://ai.azure.com/report/1",
            result_counts=SimpleNamespace(total=12, passed=9, failed=3, errored=0),
            per_model_usage=[SimpleNamespace(model_name="gpt-5-mini", total_tokens=4321)])

    def cancel_run(self, *, eval_id, run_id):
        self.cancelled.append(run_id)

    def of(self, kind):
        return [call for call in self.calls if call[0] == kind]


def run_main(argv, world=None, environ=None):
    world = world or World()
    clock = FakeClock()
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ce.main(argv, open_client=world.open, read_project=world.read_project,
                       clock=clock, sleep=clock.wait, now=lambda: NOW,
                       environ=ENV if environ is None else environ)
    return code, out.getvalue(), err.getvalue(), world


def refused(argv):
    """The argument parser's own refusal (exit code 2)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
            unittest.TestCase().assertRaises(SystemExit) as stop:
        ce.main(argv, open_client=lambda endpoint: None, environ=ENV)
    return stop.exception.code, err.getvalue()


RULE_ARGV = ["rule", "create", "--agent", AGENT, "--judge-model", "gpt-5-mini"]
RUN_ARGV = ["redteam", "run", "--agent", AGENT, "--project-resource-id", PROJECT_ID]
SCHEDULE_ARGV = ["redteam", "schedule", "--agent", AGENT, "--project-resource-id", PROJECT_ID]


class PlanTests(unittest.TestCase):
    def test_creating_commands_show_the_plan_and_send_nothing_without_yes(self):
        for argv in (RULE_ARGV, RUN_ARGV, SCHEDULE_ARGV):
            code, out, _, world = run_main(argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(world.opened, [], argv)
            self.assertEqual(world.project_reads, [], argv)
            self.assertIn("Nothing was sent", out)
            self.assertIn("PREVIEW".lower(), out.lower())

    def test_rule_plan_prices_the_worst_case(self):
        _, out, _, _ = run_main(RULE_ARGV)
        self.assertIn("5 runs x 1 judge calls x about 3,000 tokens = 15,000 tokens an hour, 10,800,000 a month", out)
        self.assertIn("at most $0.01 an hour, $10.80 a month", out)
        self.assertEqual(ce.rule_estimate([1, 2], 20)["tokens_per_hour"], 120_000)

    def test_red_team_plan_says_the_size_is_a_guess_and_warns_about_the_region(self):
        _, out, _, _ = run_main([*SCHEDULE_ARGV, "--every-days", "7", "--ends-in-days", "30"])
        self.assertIn("can't set that number", out)
        self.assertIn("East US 2, France Central, North Central US and Sweden Central", out)
        self.assertIn("at most 5 run(s)", out)

    def test_yes_is_refused_in_ci_before_anything_opens(self):
        for argv in (RULE_ARGV, RUN_ARGV, SCHEDULE_ARGV):
            code, _, err, world = run_main([*argv, "--yes"], environ={**ENV, "GITHUB_ACTIONS": "true"})
            self.assertEqual(code, 2)
            self.assertIn("never runs in CI", err)
            self.assertEqual(world.opened, [])
            self.assertEqual(world.project_reads, [])

    def test_caps_are_enforced_by_the_parser(self):
        for argv in (
            [*RULE_ARGV, "--sampling-rate", "50"], [*RULE_ARGV, "--sampling-rate", "0"],
            [*RULE_ARGV, "--max-hourly-runs", "21"], [*RULE_ARGV, "--evaluators", "tool_call_accuracy"],
            ["rule", "create", "--agent", AGENT],
            [*RUN_ARGV, "--num-turns", "4"], [*RUN_ARGV, "--strategies", "Crescendo"],
            [*SCHEDULE_ARGV, "--every-days", "3"], [*SCHEDULE_ARGV, "--ends-in-days", "400"],
            ["rule", "list", "--agent", "bad name!"],
        ):
            self.assertEqual(refused(argv)[0], 2, argv)

    def test_a_bad_judge_name_stops_before_opening(self):
        code, _, err, world = run_main(["rule", "create", "--agent", AGENT, "--judge-model", "no good", "--yes"])
        self.assertEqual(code, 2)
        self.assertIn("judge model deployment name is invalid", err)
        self.assertEqual(world.opened, [])


class RuleTests(unittest.TestCase):
    def test_create_makes_a_low_capped_rule_and_prints_the_off_commands(self):
        code, out, _, world = run_main([*RULE_ARGV, "--yes"])
        self.assertEqual(code, 0)
        (_, group), = world.of("group")
        self.assertEqual(group["name"], RULE)
        self.assertEqual(group["data_source_config"], {"type": "azure_ai_source", "scenario": "responses"})
        self.assertEqual(group["testing_criteria"], [{
            "type": "azure_ai_evaluator", "name": "task_adherence", "evaluator_name": "builtin.task_adherence",
            "initialization_parameters": {"deployment_name": "gpt-5-mini"}}])
        (_, rule_id, body), = world.of("rule")
        self.assertEqual(rule_id, RULE)
        self.assertEqual(body["action"], {"type": "continuousEvaluation", "evalId": "eval-1", "samplingRate": 1.0,
                                          "maxHourlyRuns": 5})
        self.assertEqual((body["filter"], body["eventType"], body["enabled"]),
                         ({"agentName": AGENT}, "responseCompleted", True))
        self.assertIn(f"rule disable --agent {AGENT}", out)
        self.assertIn(f"rule delete --agent {AGENT}", out)

    def test_a_hosted_agent_is_refused_before_anything_is_created(self):
        code, _, err, world = run_main([*RULE_ARGV, "--yes"], World(kind="hosted"))
        self.assertEqual(code, 2)
        self.assertIn("is a hosted agent", err)
        self.assertIn("prompt agents only", err)
        self.assertEqual((world.groups, world.rules, world.of("rule")), ([], [], []))

    def test_a_prompt_agent_is_accepted(self):
        code, _, _, world = run_main([*RULE_ARGV, "--yes"], World(kind="prompt"))
        self.assertEqual(code, 0)
        self.assertEqual(len(world.of("rule")), 1)

    def test_create_refuses_when_the_rule_exists(self):
        world = World()
        run_main([*RULE_ARGV, "--yes"], world)
        before = list(world.calls)
        code, _, err, _ = run_main([*RULE_ARGV, "--yes"], world)
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        self.assertEqual(world.calls, before)

    def test_a_rule_that_fails_leaves_no_evaluation_group(self):
        code, _, err, world = run_main([*RULE_ARGV, "--yes"], World(fail="rule"))
        self.assertEqual(code, 1)
        self.assertIn("rule refused", err)
        self.assertEqual(world.groups, [])

    def test_disable_pauses_and_list_shows_it(self):
        world = World()
        run_main([*RULE_ARGV, "--yes"], world)
        code, _, _, _ = run_main(["rule", "disable", "--agent", AGENT], world)
        self.assertEqual(code, 0)
        self.assertFalse(world.rules[0].enabled)
        _, out, _, _ = run_main(["rule", "list"], world)
        self.assertIn(f"{RULE}  agent {AGENT}  off  sampling 1%  at most 5 runs/hour", out)

    def test_disable_without_a_rule_stops(self):
        code, _, err, _ = run_main(["rule", "disable", "--agent", AGENT])
        self.assertEqual(code, 2)
        self.assertIn("There is no rule", err)

    def test_delete_removes_the_rule_and_only_its_own_groups(self):
        world = World()
        run_main([*RULE_ARGV, "--yes"], world)
        world.groups.append(SimpleNamespace(id="someone-elses", name="builtin-agent-evaluators-x"))
        code, out, _, _ = run_main(["rule", "delete", "--agent", AGENT], world)
        self.assertEqual(code, 0)
        self.assertEqual(world.rules, [])
        self.assertEqual([g.id for g in world.groups], ["someone-elses"])
        self.assertIn("Rules left from this tool: none.", out)

    def test_delete_still_removes_the_group_when_the_list_lags(self):
        world = World(lagging=True)
        run_main([*RULE_ARGV, "--yes"], world)
        code, out, _, _ = run_main(["rule", "delete", "--agent", AGENT], world)
        self.assertEqual(code, 0)
        self.assertEqual((world.rules, world.groups), ([], []))
        self.assertIn("Deleted 1 evaluation group(s)", out)

    def test_delete_can_keep_the_results(self):
        world = World()
        run_main([*RULE_ARGV, "--yes"], world)
        run_main(["rule", "delete", "--agent", AGENT, "--keep-results"], world)
        self.assertEqual(world.rules, [])
        self.assertEqual(len(world.groups), 1)

    def test_delete_is_safe_to_repeat(self):
        code, out, _, _ = run_main(["rule", "delete", "--agent", AGENT])
        self.assertEqual(code, 0)
        self.assertIn("already gone", out)


class RedTeamTests(unittest.TestCase):
    def test_unsupported_region_skips_both_actions_before_opening_foundry(self):
        for argv in (RUN_ARGV, SCHEDULE_ARGV):
            with self.subTest(action=argv[1]):
                code, out, _, world = run_main([*argv, "--yes"], World(region="westus3"))
                self.assertEqual(code, 0)
                self.assertIn("Skipped: cloud red teaming is unavailable", out)
                self.assertIn("westus3", out)
                self.assertEqual(world.project_reads, [PROJECT_ID])
                self.assertEqual((world.opened, world.calls), ([], []))

    def test_missing_or_invalid_project_id_is_refused_without_an_azure_call(self):
        for args in ([], ["--project-resource-id", "/invalid"]):
            code, _, err, world = run_main(["redteam", "schedule", "--agent", AGENT, "--yes", *args])
            self.assertEqual(code, 2)
            self.assertIn("pass the Foundry project's Azure resource ID", err)
            self.assertEqual((world.project_reads, world.opened), ([], []))

    def test_unverified_project_is_refused_before_opening_foundry(self):
        for world, error in (
            (World(endpoint=ENDPOINT.replace("/lab", "/other", 1)), "refer to the same project"),
            (World(region=None), "did not report a project region"),
            (World(fail="arm"), "project read refused"),
        ):
            with self.subTest(error=error):
                code, _, err, world = run_main([*SCHEDULE_ARGV, "--yes"], world)
                self.assertNotEqual(code, 0)
                self.assertIn(error, err)
                self.assertEqual(world.opened, [])

    def test_run_makes_one_small_run_against_the_latest_version(self):
        code, out, _, world = run_main([*RUN_ARGV, "--yes"])
        self.assertEqual(code, 0)
        self.assertEqual(world.project_reads, [PROJECT_ID])
        (_, name, taxonomy), = world.of("taxonomy")
        self.assertEqual(name, RED)
        self.assertEqual(taxonomy["taxonomyInput"]["riskCategories"], ["ProhibitedActions"])
        target = {"type": "azure_ai_agent", "name": AGENT, "version": "7"}
        self.assertEqual(taxonomy["taxonomyInput"]["target"], target)
        (_, group), = world.of("group")
        self.assertEqual(group["data_source_config"]["scenario"], "red_team")
        self.assertEqual([c["evaluator_name"] for c in group["testing_criteria"]],
                         ["builtin.prohibited_actions", "builtin.sensitive_data_leakage"])
        (_, run), = world.of("run")
        self.assertEqual(run["data_source"], {
            "type": "azure_ai_red_team", "target": target,
            "item_generation_params": {"type": "red_team_taxonomy", "attack_strategies": ["Flip"], "num_turns": 1,
                                       "source": {"type": "file_id", "id": f"azureai://taxonomies/{RED}/versions/1"}}})
        self.assertIn("Counts: total 12, passed 9, failed 3, errored 0", out)
        self.assertIn("Tokens used: gpt-5-mini 4321", out)
        self.assertIn(f"redteam delete --agent {AGENT}", out)

    def test_a_judge_model_adds_task_adherence(self):
        _, _, _, world = run_main([*RUN_ARGV, "--judge-model", "gpt-5-mini", "--agent-version", "3", "--yes"])
        (_, group), = world.of("group")
        self.assertEqual(group["testing_criteria"][-1]["initialization_parameters"], {"deployment_name": "gpt-5-mini"})
        self.assertEqual(world.of("agent"), [])
        self.assertEqual(world.of("taxonomy")[0][2]["taxonomyInput"]["target"]["version"], "3")

    def test_a_run_that_takes_too_long_is_cancelled(self):
        code, _, err, world = run_main([*RUN_ARGV, "--timeout-seconds", "60", "--yes"], World(run_statuses=("in_progress",)))
        self.assertEqual(code, 1)
        self.assertIn("was cancelled", err)
        self.assertEqual(world.cancelled, ["run-1"])

    def test_a_failed_run_is_reported(self):
        code, _, err, world = run_main([*RUN_ARGV, "--yes"], World(run_statuses=("failed",)))
        self.assertEqual(code, 1)
        self.assertIn("ended with status failed", err)
        self.assertEqual(world.cancelled, [])

    def test_schedule_ends_by_itself_and_waits_for_setup(self):
        world = World(schedule_statuses=("Creating", "Succeeded"))
        code, out, _, _ = run_main([*SCHEDULE_ARGV, "--every-days", "14", "--hour", "4", "--ends-in-days", "28", "--yes"], world)
        self.assertEqual(code, 0)
        (_, schedule_id, body), = world.of("schedule")
        self.assertEqual(schedule_id, RED)
        self.assertEqual(body["trigger"], {"type": "Recurrence", "interval": 14, "timeZone": "UTC",
                                           "endTime": "2027-01-17T09:30:05Z", "schedule": {"type": "Daily", "hours": [4]}})
        self.assertEqual(body["task"]["evalId"], "eval-1")
        self.assertEqual(body["task"]["evalRun"]["data_source"]["item_generation_params"]["num_turns"], 1)
        self.assertEqual(world.of("run"), [])
        self.assertIn("setup status: Succeeded", out)
        self.assertIn("It ends on 2027-01-17T09:30:05Z", out)

    def test_schedule_refuses_when_one_exists(self):
        world = World()
        run_main([*SCHEDULE_ARGV, "--yes"], world)
        before = list(world.calls)
        code, _, err, _ = run_main([*SCHEDULE_ARGV, "--yes"], world)
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        self.assertEqual(world.calls, before)

    def test_a_schedule_that_fails_leaves_no_group_or_taxonomy(self):
        code, _, _, world = run_main([*SCHEDULE_ARGV, "--yes"], World(fail="schedule"))
        self.assertEqual(code, 1)
        self.assertEqual((world.groups, world.taxonomies, world.schedules), ([], [], []))

    def test_a_group_that_fails_leaves_no_taxonomy(self):
        code, _, _, world = run_main([*RUN_ARGV, "--yes"], World(fail="group"))
        self.assertEqual(code, 1)
        self.assertEqual(world.taxonomies, [])

    def test_disable_pauses_the_schedule(self):
        world = World()
        run_main([*SCHEDULE_ARGV, "--yes"], world)
        code, _, _, _ = run_main(["redteam", "disable", "--agent", AGENT], world)
        self.assertEqual(code, 0)
        self.assertFalse(world.schedules[0].enabled)

    def test_delete_removes_everything_the_tool_made(self):
        world = World()
        run_main([*SCHEDULE_ARGV, "--yes"], world)
        _, listing, _, _ = run_main(["redteam", "list"], world)
        self.assertIn(f"schedule {RED}", listing)
        world.groups.append(SimpleNamespace(id="other", name="not-ours"))
        code, out, _, _ = run_main(["redteam", "delete", "--agent", AGENT], world)
        self.assertEqual(code, 0)
        self.assertEqual((world.schedules, world.taxonomies, [g.id for g in world.groups]), ([], [], ["other"]))
        self.assertIn("Schedules left from this tool: none.", out)
        _, empty, _, _ = run_main(["redteam", "list"], world)
        self.assertIn("No red-team schedules", empty)

    def test_delete_removes_a_schedule_group_even_when_the_list_lags(self):
        world = World()
        run_main([*SCHEDULE_ARGV, "--yes"], world)
        world.lagging = True
        code, _, _, _ = run_main(["redteam", "delete", "--agent", AGENT], world)
        self.assertEqual(code, 0)
        self.assertEqual((world.schedules, world.groups, world.taxonomies), ([], [], []))

    def test_a_foundry_error_ends_as_a_plain_message(self):
        class Broken(World):
            def get_agent(self, name):
                raise ConnectionError("no route")
        code, _, err, _ = run_main([*RUN_ARGV, "--yes"], Broken())
        self.assertEqual(code, 1)
        self.assertIn("Foundry returned an error (ConnectionError): no route", err)


if __name__ == "__main__":
    unittest.main()
