"""Checks that the copies of a rule that can't be shared still agree.

The Foundry project endpoint rule and the agent-name pattern are written out in code that ships on
its own (a hosted-agent zip, the offline evaluation tools, the Lab). One module can't serve all of
them, so each copy stays and this file feeds every copy the same examples. Change one copy and a
test here fails until the others match. Run in the workbench job, which installs every dependency.
"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_publisher
import experiments_api
import lab_evaluations
import lab_settings
from agent_runtime import main as runtime
from agent_runtime import mcp_client

ROOT = Path(__file__).resolve().parents[2]


def _sdk_stubs():
    """Lightweight SDK module stubs so rule-copy imports don't load/evict pydantic submodules."""
    af = types.ModuleType("agent_framework")
    af.Agent = object
    foundry = types.ModuleType("agent_framework.foundry")
    foundry.FoundryChatClient = object
    foundry.ResponsesHostServer = object
    return {
        "agent_framework": af,
        "agent_framework.foundry": foundry,
    }


def load(name, path, *search, stubs=None):
    """Import a module that lives outside workbench/, without leaving its imports behind."""
    with patch.dict(sys.modules, stubs or {}), patch.object(
        sys, "path", [*(str(ROOT / folder) for folder in search), *sys.path]
    ):
        spec = importlib.util.spec_from_file_location(name, ROOT / path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


bundle = load("rule_copies_bundle", "hosted-agents/bundle.py", "hosted-agents")
deployment = load("rule_copies_deployment", "hosted-agents/deployment.py", "hosted-agents")
hosted_runtime = load(
    "rule_copies_hosted_runtime", "hosted-agents/hosted_runtime.py", "hosted-agents", stubs=_sdk_stubs()
)
library_runs = load("rule_copies_library_runs", "evaluations/library_runs.py", "evaluations")
run = load("rule_copies_run", "evaluations/run.py", "evaluations")
experiments_stats = load("rule_copies_experiments_stats", "evaluations/experiments_stats.py", "evaluations")

HOST = "lab.services.ai.azure.com"
GOOD_ENDPOINTS = (
    f"https://{HOST}/api/projects/lab",
    f"https://{HOST}:443/api/projects/lab",
    "https://LAB.services.ai.azure.com/api/projects/my_project-1",
)
BAD_ENDPOINTS = {
    "empty": "",
    "no scheme": f"{HOST}/api/projects/lab",
    "http": f"http://{HOST}/api/projects/lab",
    "not a Foundry host": "https://example.test/api/projects/lab",
    "Foundry name on someone else's host": f"https://{HOST}.example.test/api/projects/lab",
    "another Azure service": "https://lab.cognitiveservices.azure.com/api/projects/lab",
    "other port": f"https://{HOST}:8443/api/projects/lab",
    "port that isn't a number": f"https://{HOST}:abc/api/projects/lab",
    "port out of range": f"https://{HOST}:99999/api/projects/lab",
    "user name": f"https://user@{HOST}/api/projects/lab",
    "user name and password": f"https://user:secret@{HOST}/api/projects/lab",
    "password only": f"https://:secret@{HOST}/api/projects/lab",
    "path parameters": f"https://{HOST}/api/projects/lab;x=1",
    "query": f"https://{HOST}/api/projects/lab?key=secret",
    "fragment": f"https://{HOST}/api/projects/lab#top",
    "trailing slash": f"https://{HOST}/api/projects/lab/",
    "no project": f"https://{HOST}/api/projects/",
    "extra path": f"https://{HOST}/api/projects/lab/extra",
    "space in the project": f"https://{HOST}/api/projects/la b",
    "not a project path": f"https://{HOST}/openai/v1",
    "no path": f"https://{HOST}",
}

GOOD_NAMES = ("a", "_", "_x", "customer-support-escalation", "Agent_9", "a" * 64)
BAD_NAMES = {
    "empty": "", "starts with a digit": "1agent", "starts with a hyphen": "-agent", "too long": "a" * 65,
    "space": "an agent", "period": "an.agent", "slash": "../agent", "trailing newline": "agent\n",
    "non-ASCII letter": "agént", "non-ASCII digit": "agent\u0663",
}


def endpoint_copies():
    """Each copy of the endpoint rule, as a function from a URL to whether it is accepted."""
    environment = {"FOUNDRY_MODEL_NAME": "model", "AGENT_NAME": "agent", "AGENT_INSTRUCTIONS": "x" * 20,
                   "DEMO_TEMPLATE_ID": next(iter(runtime.TEMPLATE_IDS))}
    live = ["--run", "--approve-billable-run", "--authorize-content-capture", "--sample", "customer-support-escalation-agent",
            "--agent-name", "candidate", "--agent-version", "1", "--judge-model", "judge",
            "--source-revision", "a" * 40, "--output", "report.jsonl"]

    def accepted(call, rejection):
        def check(url):
            try:
                call(url)
            except rejection:
                return False
            return True
        return check

    def lab(url):
        lab_settings.Settings("private", url, ("testserver",), ("https://testserver",)).validate()

    def stopped(url):
        library_runs.validate_endpoint(url)

    def evaluation(url):
        with patch("sys.stderr"):
            run.parse_args([*live, "--endpoint", url])

    return {
        "workbench/lab_settings.py": accepted(lab, ValueError),
        "workbench/agent_runtime/main.py": accepted(
            lambda url: runtime.read_configuration({**environment, "FOUNDRY_PROJECT_ENDPOINT": url}), ValueError),
        "hosted-agents/bundle.py": bundle.valid_project_endpoint,
        "evaluations/library_runs.py": accepted(stopped, library_runs.Stop),
        "evaluations/run.py": accepted(evaluation, SystemExit),
    }


def name_copies():
    """Each copy of the agent-name pattern, as a function from text to whether it is accepted."""
    return {
        "workbench/lab_settings.py": lambda name: lab_settings.NAME.fullmatch(name) is not None,
        "hosted-agents/bundle.py": lambda name: bundle.NAME.fullmatch(name) is not None,
    }


class EndpointRuleTests(unittest.TestCase):
    def test_every_copy_accepts_the_same_project_endpoints(self):
        for url in GOOD_ENDPOINTS:
            with self.subTest(url=url):
                self.assertEqual({name for name, check in endpoint_copies().items() if not check(url)}, set())

    def test_every_copy_refuses_the_same_endpoints(self):
        for label, url in BAD_ENDPOINTS.items():
            with self.subTest(case=label):
                self.assertEqual({name for name, check in endpoint_copies().items() if check(url)}, set())

    def test_all_five_copies_are_checked(self):
        self.assertEqual(len(endpoint_copies()), 5)


class AgentNamePatternTests(unittest.TestCase):
    def test_every_copy_accepts_the_same_names(self):
        for name in GOOD_NAMES:
            with self.subTest(name=name):
                self.assertEqual({copy for copy, check in name_copies().items() if not check(name)}, set())

    def test_every_copy_refuses_the_same_names(self):
        for label, name in BAD_NAMES.items():
            with self.subTest(case=label):
                self.assertEqual({copy for copy, check in name_copies().items() if check(name)}, set())

    def test_all_copies_are_checked(self):
        self.assertEqual(len(name_copies()), 2)


GOOD_AI_GATEWAY_URLS = (
    "https://apim-demo.azure-api.net/ai-gateway/openai/v1",
    "https://apim-demo.azure-api.net/ai-gateway/openai/v1/",
    "https://apim-demo.azure-api.net:8443/ai-gateway/openai/v1",
)
BAD_AI_GATEWAY_URLS = {
    "empty": "",
    "http": "http://apim-demo.azure-api.net/ai-gateway/openai/v1",
    "missing path": "https://apim-demo.azure-api.net",
    "root path only": "https://apim-demo.azure-api.net/",
    "trailing responses": "https://apim-demo.azure-api.net/ai-gateway/openai/v1/responses",
    "credentials": "https://user:pass@apim-demo.azure-api.net/ai-gateway/openai/v1",
    "query": "https://apim-demo.azure-api.net/ai-gateway/openai/v1?api-version=1",
    "fragment": "https://apim-demo.azure-api.net/ai-gateway/openai/v1#top",
    "params": "https://apim-demo.azure-api.net/ai-gateway/openai/v1;x=1",
    "backslash": "https://apim-demo.azure-api.net/ai-gateway\\openai/v1",
    "dot segment": "https://apim-demo.azure-api.net/ai-gateway/../openai/v1",
    "whitespace": "https://apim-demo.azure-api.net/ai-gateway/openai/v1 ",
    "port out of range": "https://apim-demo.azure-api.net:70000/ai-gateway/openai/v1",
}
GOOD_TOKEN_SCOPES = (
    "https://cognitiveservices.azure.com/.default",
    "api://00000000-0000-0000-0000-000000000001/.default",
    "https://apim-demo.azure-api.net:443/ai-gateway/.default",
)
BAD_TOKEN_SCOPES = {
    "empty": "",
    "http": "http://cognitiveservices.azure.com/.default",
    "missing .default": "https://cognitiveservices.azure.com/user_impersonation",
    "no host": "api:///.default",
    "query": "https://cognitiveservices.azure.com/.default?x=1",
    "whitespace": "https://cognitiveservices.azure.com/.default\n",
    "credentials": "https://user@cognitiveservices.azure.com/.default",
}


class AiGatewayRuleCopiesTests(unittest.TestCase):
    def _accepted(self, fn):
        def check(value):
            try:
                fn(value)
            except ValueError:
                return False
            return True
        return check

    def test_ai_gateway_url_copies_agree(self):
        copies = {
            "workbench/agent_runtime/mcp_client.py": self._accepted(mcp_client.validate_ai_gateway_openai_base_url),
            "hosted-agents/hosted_runtime.py": self._accepted(hosted_runtime.validate_ai_gateway_openai_base_url),
        }
        for url in GOOD_AI_GATEWAY_URLS:
            with self.subTest(url=url):
                self.assertEqual({name for name, check in copies.items() if not check(url)}, set())
        for label, url in BAD_AI_GATEWAY_URLS.items():
            with self.subTest(case=label):
                self.assertEqual({name for name, check in copies.items() if check(url)}, set())

    def test_token_scope_copies_agree(self):
        copies = {
            "workbench/agent_runtime/mcp_client.py": self._accepted(mcp_client.validate_token_scope),
            "hosted-agents/hosted_runtime.py": self._accepted(hosted_runtime.validate_token_scope),
        }
        for scope in GOOD_TOKEN_SCOPES:
            with self.subTest(scope=scope):
                self.assertEqual({name for name, check in copies.items() if not check(scope)}, set())
        for label, scope in BAD_TOKEN_SCOPES.items():
            with self.subTest(case=label):
                self.assertEqual({name for name, check in copies.items() if check(scope)}, set())


class SessionIdleTimeoutCopiesTests(unittest.TestCase):
    def test_lab_publishes_agents_with_the_deployment_script_idle_timeout(self):
        minutes = agent_publisher.SESSION_IDLE_TIMEOUT_MINUTES
        self.assertEqual(minutes, deployment.DEFAULT_IDLE_TIMEOUT_MINUTES)
        self.assertEqual(deployment.check_idle_timeout_minutes(minutes), minutes)

    def test_default_reuse_window_ends_before_the_idle_timeout_of_published_agents(self):
        idle_seconds = agent_publisher.SESSION_IDLE_TIMEOUT_MINUTES * 60
        self.assertLessEqual(lab_settings.DEFAULT_SESSION_REUSE_SECONDS, idle_seconds - 5 * 60)
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(lab_settings.Settings.from_env().session_reuse_seconds,
                             lab_settings.DEFAULT_SESSION_REUSE_SECONDS)


class OnePercentRuleTests(unittest.TestCase):
    """Pass rates round the same way everywhere: these cases are shared with the frontend's formatPercent test."""

    def test_format_percent_matches_the_shared_cases(self):
        import json

        import scoring_contract

        cases = json.loads((Path(__file__).parent / "percent_cases.json").read_text(encoding="utf-8"))
        self.assertGreater(len(cases), 5)
        for fraction, shown in cases:
            self.assertEqual(scoring_contract.format_percent(fraction), shown, fraction)

    def test_verdict_reasons_and_markdown_use_it(self):
        import scoring_contract
        import verdict_rules

        self.assertEqual(verdict_rules._percent(0.875), scoring_contract.format_percent(0.875))
        render = load("rule_copies_experiments_render", "evaluations/experiments_render.py", "evaluations")
        self.assertEqual(render._percent(0.875), "87.5%")


class OneRunLoopTests(unittest.TestCase):
    def test_lab_runs_go_through_the_shared_run_loop(self):
        from benchmark_core import runner

        self.assertIs(lab_evaluations.runner, runner)
        self.assertTrue(issubclass(lab_evaluations.LabRunPolicy, runner.Policy))


class OutcomeCountCopiesTests(unittest.TestCase):
    """A Lab run and an offline experiment that see the same answers report the same counts and pass rate."""

    # Each is (passed, blocked) for one question asked once.
    ANSWERS = ((True, False), (True, False), (False, False), (False, True))

    def lab_result(self):
        outcomes = [lab_evaluations.Outcome(case_id=f"q{index}", category="custom", passed=passed, blocked=blocked,
                                            answered=not blocked, reason="" if passed or blocked else "missing text",
                                            seconds=1.0, cost=0.0)
                    for index, (passed, blocked) in enumerate(self.ANSWERS)]
        run = types.SimpleNamespace(
            outcomes=outcomes, agent={"id": "agent"}, cases=[{"id": o.case_id} for o in outcomes],
            test_set=types.SimpleNamespace(id=lab_evaluations.CUSTOM), stop_reason=None, run_id="golden",
            label="Golden", finished_at="2025-01-01T00:00:00Z", deployment="gpt-5.4", uses_tools=False,
            unknown_cost_questions=0, cost_at_most_usd=None, ceiling_candidates=None)
        return lab_evaluations.build_report(run, {}, "v1")["results"][0]

    def experiment_result(self):
        runs = [experiments_stats.Run(case_id=f"q{index}", category="custom", repeat=1, passed=passed,
                                      blocked=blocked, failures=() if passed else ("missing text",))
                for index, (passed, blocked) in enumerate(self.ANSWERS)]
        return experiments_stats.build_result("cfg", runs)[0]

    def test_the_lab_and_the_experiment_tools_count_and_rate_the_same_answers_the_same_way(self):
        lab, offline = self.lab_result(), self.experiment_result()
        self.assertEqual(lab["outcome_counts"], offline["outcome_counts"])
        self.assertEqual(lab["outcome_counts"]["blocked_content_filter"], 1)
        self.assertEqual(lab["pass_rate"]["mean"], offline["pass_rate"]["mean"])
        self.assertEqual(lab["pass_rate"]["mean"], 0.5)
        self.assertEqual(sorted(case["outcome"] for case in lab["failed_cases"]),
                         sorted(case["outcome"] for case in offline["failed_cases"]))


class SharedEngineGoldenTests(unittest.TestCase):
    """#899: the Lab and the experiment CLI build their result with one engine core, so the same measured
    answers give the identical result, field for field."""

    # (case_id, category, passed, outcome, seconds, input, output, cost, reason)
    ANSWERS = (
        ("a", "refunds", True, "passed", 1.2, 900, 120, 0.0021, ""),
        ("b", "refunds", False, "failed_check", 2.4, 1100, 180, 0.0029, "missing text: 30 days"),
        ("c", "orders", True, "passed", 0.8, 700, 90, 0.0016, ""),
        ("d", "orders", False, "blocked_content_filter", None, None, None, None, ""),
        ("e", "orders", False, "unanswered", 0.5, 600, 0, 0.0009, "The agent returned an empty answer."),
        ("f", "orders", False, "error_timeout", None, None, None, None, "The agent did not answer in time."),
    )

    def lab_result(self):
        outcomes = [lab_evaluations.Outcome(
            case_id=case_id, category=category, passed=passed, blocked=kind == "blocked_content_filter",
            answered=kind in ("passed", "failed_check", "unanswered"), reason=reason, seconds=seconds,
            input_tokens=tokens_in, output_tokens=tokens_out, cost=cost,
            error=kind if kind.startswith("error_") or kind == "unanswered" else "")
            for case_id, category, passed, kind, seconds, tokens_in, tokens_out, cost, reason in self.ANSWERS]
        run = types.SimpleNamespace(
            outcomes=outcomes, agent={"id": "agent"}, cases=[{"id": o.case_id} for o in outcomes],
            test_set=types.SimpleNamespace(id=lab_evaluations.CUSTOM), stop_reason=None, run_id="golden",
            label="Golden", finished_at="2025-01-01T00:00:00Z", deployment="gpt-5.4", uses_tools=False,
            unknown_cost_questions=0, cost_at_most_usd=None, ceiling_candidates=None)
        return lab_evaluations.build_report(run, {}, "v1")["results"][0]

    def experiment_result(self):
        runs = [experiments_stats.Run(
            case_id=case_id, category=category, repeat=1, passed=passed,
            failures=(experiments_stats.BLOCKED_REASON,) if kind == "blocked_content_filter"
            else (() if passed or not reason else (reason,)),
            seconds=seconds, input_tokens=tokens_in, output_tokens=tokens_out, cost_usd=cost,
            blocked=kind == "blocked_content_filter", outcome=kind)
            for case_id, category, passed, kind, seconds, tokens_in, tokens_out, cost, reason in self.ANSWERS]
        return experiments_stats.build_result("cfg", runs)[0]

    def test_the_lab_and_the_cli_build_the_identical_result_for_the_same_answers(self):
        lab, offline = self.lab_result(), self.experiment_result()
        # The Lab report is the served form; serve the CLI rows the same way before comparing.
        offline["case_measurements"] = experiments_api._case_measurements(
            offline["case_measurements"], "result.case_measurements", offline["repeats"], offline["case_count"])
        self.maxDiff = None
        self.assertEqual({k: v for k, v in lab.items() if k != "config_id"},
                         {k: v for k, v in offline.items() if k != "config_id"})
        # Errors are left out of the pass rate; an empty answer counts against it.
        self.assertEqual(lab["pass_rate"]["mean"], 0.4)
        self.assertEqual(lab["outcome_counts"]["error_timeout"], 1)


if __name__ == "__main__":
    unittest.main()