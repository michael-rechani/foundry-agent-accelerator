"""Every free-text JSON field a Lab write route accepts must be excluded from Front Door's managed rule set.

Customer text (apostrophes, dollar amounts, dates, pasted instructions) can match Microsoft_DefaultRuleSet 2.1
attack patterns, and the WAF then answers 403 with an HTML page before the request reaches the Lab. So
`front_door_waf_excluded_json_fields` in workbench/infra/front-door.tf lists those fields by JSON path, with arrays
left out of the path ("turns.question" for {"turns": [{"question": ...}]}).

ROUTES below declares, for each POST, PUT and PATCH route, which body fields are free text and which aren't (ids,
names from a fixed list, numbers, flags). What a route accepts comes from its request model or from the field paths
its validator exports and checks against (for example lab_evaluations.RUN_FIELDS). The tests fail when a route is
added without a declaration, when a route accepts a field nobody classified, when ROUTES names a field the route
doesn't accept, or when the declared free text and the Terraform list drift apart.
"""

import re
import typing
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock

import azure.ai.projects.models  # noqa: F401  Loaded before tests replace `openai` in sys.modules.
from agent_availability import AvailabilityInput
from agent_bundle import BundleInput
from agent_creation import CreateInput, DraftInput
from app import Settings
from benchmark_core import quick_check, suites
from benchmark_drafts import REQUEST_FIELDS as BENCHMARK_DRAFT_FIELDS
from benchmark_suites import PREVIEW_FIELDS, PREVIEW_KEYS, SAVE_FIELDS, BenchmarkSuites
from chat_reviews import AUTO_AGENT_ID, WARM_FIELDS, chat_prompt
from chat_reviews import REQUEST_FIELDS as CHAT_FIELDS
from design_loop import CaseDraftInput, PromptTryInput, RevisionInput, RunInput
from draft_cases import CASE_FIELDS, case_problems
from history import Conversation
from lab_evaluations import COMPARISON_FIELDS, RUN_FIELDS
from pydantic import BaseModel

from .availability_fixture import create_app_with_enabled_builtins as create_app

FRONT_DOOR = Path(__file__).resolve().parents[1] / "infra" / "front-door.tf"
CASE_TEXT = {
    "case.input",
    "case.rubric",
    "case.checks.must_include",
    "case.checks.must_include_any",
}
CASE_OTHER = {
    "case.id",
    "case.category",
    "case.checks.guards",
    "case.checks.expected_tools",
    "case.checks.asks_question",
}


@dataclass(frozen=True)
class Route:
    """A write route's JSON body, split into free text and every other field (ids, choices, numbers, flags).

    What the route accepts comes from its request `model` and from the field paths its validators export
    (`accepts`). `nested` gives the accepted paths inside a dict-typed model field. `unscanned` explains a body
    Front Door's JSON rules never read.
    """

    free_text: frozenset = frozenset()
    other: frozenset = frozenset()
    model: tuple = ()
    nested: tuple = ()
    accepts: tuple = ()
    unscanned: str = ""


def route(free_text=(), other=(), *, model=(), nested=None, accepts=(), unscanned=""):
    return Route(
        frozenset(free_text),
        frozenset(other),
        tuple(model) if isinstance(model, (list, tuple)) else (model,),
        tuple(sorted((nested or {}).items())),
        tuple(accepts),
        unscanned,
    )


def prefixed(prefix, paths):
    return {f"{prefix}.{path}" for path in paths}


ROUTES = {
    ("POST", "/api/reviews"): route(
        {"input", "history.content"},
        {"agent_id", "thread", "model", "history.role"},
        accepts=[CHAT_FIELDS],
    ),
    ("POST", "/api/warm"): route((), {"agent_id", "thread"}, accepts=[WARM_FIELDS]),
    ("PUT", "/api/agent-availability/{agent_id}"): route(
        (), {"enabled", "run_id", "include_in_auto_route"}, model=AvailabilityInput
    ),
    ("POST", "/api/conversations"): route(
        {
            "turns.question",
            "turns.result.text",
            "turns.result.receipts.output",
            "turns.rating.reason",
            "turns.result.routing.target_label",
            "turns.result.routing.target_labels",
            "turns.result.timings.specialists.label",
            "turns.result.sources.title",
            "turns.result.sources.excerpt",
        },
        {
            "agent_id",
            "turns.result.request_id",
            "turns.result.agent",
            "turns.result.receipts.tool",
            "turns.result.receipts.call_id",
            "turns.result.receipts.agent",
            "turns.result.model_observation.deployment",
            "turns.result.model_observation.calls.reported_model",
            "turns.result.routing.target_agent_id",
            "turns.result.routing.target_agent_ids",
            "turns.result.timings.specialists.id",
            "turns.result.sources.source_id",
            "turns.result.sources.domain",
            "turns.result.sources.index_name",
            "turns.result.sources.effective_date",
            "turns.result.sources.url",
            "turns.result.sources.tool",
            "turns.result.sources.agent",
            "turns.rating.value",
            "turns.result.elapsed_ms",
            "turns.result.model_observation.calls.model_status",
            "turns.result.model_observation.calls.usage.cached_tokens",
            "turns.result.model_observation.calls.usage.input_tokens",
            "turns.result.model_observation.calls.usage.output_tokens",
            "turns.result.model_observation.calls.usage.reasoning_tokens",
            "turns.result.model_observation.calls.usage.total_tokens",
            "turns.result.receipts.verified",
            "turns.result.routing.action",
            "turns.result.routing.fallback",
            "turns.result.routing.mode",
            "turns.result.routing.triage_ms",
            "turns.result.sources.classification",
            "turns.result.sources.kind",
            "turns.result.status",
            "turns.result.timings.specialist_ms",
            "turns.result.timings.specialists.elapsed_ms",
            "turns.result.timings.specialists.status",
            "turns.result.timings.total_ms",
            "turns.result.timings.triage_ms",
            "turns.result.usage.cached_tokens",
            "turns.result.usage.input_tokens",
            "turns.result.usage.output_tokens",
            "turns.result.usage.reasoning_tokens",
            "turns.result.usage.total_tokens",
        },
        model=Conversation,
    ),
    ("POST", "/api/agent-drafts"): route({"goal"}, {"template_id"}, model=DraftInput),
    ("POST", "/api/agents"): route(
        {"name", "instructions"},
        {"idempotency_key", "template_id", "confirm_cost"},
        model=CreateInput,
    ),
    ("POST", "/api/agents/{identifier}/resume"): route(unscanned="no body"),
    # ?for=benchmark sends {"agent", "confirmCost", "instructions"} to benchmark_drafts instead of the model.
    ("POST", "/api/agent-test-cases"): route(
        {"instructions"},
        {"template_id", "confirm_cost", "agent", "confirmCost"},
        model=CaseDraftInput,
        accepts=[BENCHMARK_DRAFT_FIELDS],
    ),
    ("POST", "/api/agent-test-runs"): route(
        {"instructions", *CASE_TEXT},
        {"template_id", "confirm_cost", *CASE_OTHER},
        model=RunInput,
        nested={"case": CASE_FIELDS},
    ),
    ("POST", "/api/agent-test-revisions"): route(
        {
            "instructions",
            "failed.text",
            "failed.failures",
            *prefixed("failed", CASE_TEXT),
        },
        {"template_id", "confirm_cost", *prefixed("failed", CASE_OTHER)},
        model=RevisionInput,
        nested={"failed.case": CASE_FIELDS},
    ),
    ("POST", "/api/prompt-agent-tries"): route(
        {"instructions", "prompt"}, {"confirm_cost"}, model=PromptTryInput
    ),
    ("POST", "/api/agent-bundles"): route(
        {"name", "description", "instructions"}, model=BundleInput
    ),
    ("POST", "/api/mcp"): route(
        unscanned="private JSON-RPC tool plane for hosted agents, reached through APIM or the "
        "internal endpoint, not the browser's Front Door address"
    ),
    ("POST", "/api/extract-document"): route(
        unscanned="a multipart file upload, not a JSON body"
    ),
    ("POST", "/api/evaluate/runs"): route(
        {
            "customQuestions",
            "customQuestions.question",
            "customQuestions.expectedPoint",
            "agentSource.name",
            "agentSource.instructions",
        },
        {
            "agent",
            "testSetId",
            "keepText",
            "repeats",
            "benchmark",
            "qualityScores",
            "suite.id",
            "suite.version",
            "suite.fingerprint",
        },
        accepts=[RUN_FIELDS],
    ),
    ("POST", "/api/evaluate/runs/{run_id}/stop"): route(unscanned="no body"),
    # Targets are agent ids and the suite is referenced by id; nothing in this body is typed text.
    ("POST", "/api/evaluate/comparisons"): route(
        (),
        {"targets", "testSetId", "repeats", "baseline", "suite.id", "suite.version", "suite.fingerprint"},
        accepts=[COMPARISON_FIELDS],
    ),
    ("POST", "/api/evaluate/comparisons/{comparison_id}/stop"): route(unscanned="no body"),
    ("POST", "/api/benchmark-suites"): route(
        {"name", "text", "filename", "columns.question", "columns.expected_point"},
        {"format"},
        accepts=[SAVE_FIELDS],
    ),
    ("POST", "/api/benchmark-suites/preview"): route(
        {"text", "filename", "columns.question", "columns.expected_point"},
        {"format"},
        accepts=[PREVIEW_FIELDS],
    ),
}
ROUTES[("PUT", "/api/conversations/{identifier}")] = ROUTES[
    ("POST", "/api/conversations")
]


def write_routes():
    settings = Settings(
        "private",
        "https://example.services.ai.azure.com/api/projects/test",
        ("testserver",),
        ("https://testserver",),
    )
    found = {}

    def walk(routes):
        for item in routes:
            if hasattr(item, "original_router"):
                yield from walk(item.original_router.routes)
            else:
                yield item

    for item in walk(create_app(settings, AsyncMock()).routes):
        for method in sorted(
            set(getattr(item, "methods", None) or ()) & {"POST", "PUT", "PATCH"}
        ):
            found[(method, item.path)] = item.endpoint
    return found


def excluded_selectors():
    text = FRONT_DOOR.read_text(encoding="utf-8")
    block = re.search(
        r"front_door_waf_excluded_json_fields = \{(.*?)\n  \}", text, re.S
    )
    if block is None:
        raise AssertionError(
            "front_door_waf_excluded_json_fields not found in front-door.tf"
        )
    return re.findall(r'^\s*\w+\s*=\s*"([^"]+)"', block.group(1), re.M)


def model_paths(model, prefix=""):
    """(field paths, dict-typed paths) of a request model, recursing into nested models; arrays add no segment."""
    paths, dicts = set(), set()
    for name, info in model.model_fields.items():
        path = f"{prefix}{info.alias or name}"
        pending, leaf = [info.annotation], False
        while pending:
            kind = pending.pop()
            origin = typing.get_origin(kind)
            if origin is dict or kind is dict:
                dicts.add(path)
            elif origin is typing.Literal:
                leaf = True
            elif origin is not None:
                pending.extend(typing.get_args(kind))
            elif isinstance(kind, type) and issubclass(kind, BaseModel):
                inner_paths, inner_dicts = model_paths(kind, f"{path}.")
                paths |= inner_paths
                dicts |= inner_dicts
            elif kind is not type(None):
                leaf = True
        if leaf:
            paths.add(path)
    return paths, dicts


def accepted_paths(entry):
    """(every JSON field path the route accepts, its dict-typed model paths)."""
    paths, dicts = set(), set()
    for model in entry.model:
        model_found, model_dicts = model_paths(model)
        paths |= model_found
        dicts |= model_dicts
    for path, inner in entry.nested:
        paths |= prefixed(path, inner)
    for fields in entry.accepts:
        paths |= set(fields)
    return paths, dicts


class WafExclusionTests(unittest.TestCase):
    def test_every_write_route_is_declared(self):
        found = set(write_routes())
        self.assertEqual(
            sorted(found - set(ROUTES)),
            [],
            "Declare the new route's free-text JSON fields in ROUTES and front-door.tf",
        )
        self.assertEqual(
            sorted(set(ROUTES) - found),
            [],
            "ROUTES lists a route the Lab no longer has",
        )

    def test_declared_free_text_matches_the_front_door_exclusions(self):
        selectors = excluded_selectors()
        self.assertEqual(
            len(selectors), len(set(selectors)), "front-door.tf excludes a field twice"
        )
        declared = set().union(*(entry.free_text for entry in ROUTES.values()))
        self.assertEqual(
            sorted(declared - set(selectors)),
            [],
            "Add these free-text fields to front_door_waf_excluded_json_fields",
        )
        self.assertEqual(
            sorted(set(selectors) - declared),
            [],
            "front-door.tf excludes fields no route declares as free text",
        )

    def test_declared_fields_are_exactly_the_fields_each_route_accepts(self):
        for key, entry in ROUTES.items():
            if entry.unscanned:
                continue
            with self.subTest(route=key):
                self.assertTrue(
                    entry.model or entry.accepts,
                    "Name the request model, or the field paths the route's validator exports",
                )
                accepted, dicts = accepted_paths(entry)
                declared = entry.free_text | entry.other
                self.assertEqual(
                    sorted(dicts - {path for path, _ in entry.nested}),
                    [],
                    "Give the accepted paths inside each dict-typed field in `nested`",
                )
                self.assertEqual(
                    sorted(accepted - declared),
                    [],
                    "Classify each accepted field as free text (and exclude it) or not",
                )
                self.assertEqual(
                    sorted(declared - accepted),
                    [],
                    "ROUTES names fields the route doesn't accept",
                )
                self.assertEqual(sorted(entry.free_text & entry.other), [])

    def test_validators_reject_fields_outside_the_paths_they_export(self):
        # The exported paths are what the guard compares, so each validator must refuse anything else.
        self.assertEqual(
            quick_check.clean_questions(
                [{key: "Is it ready?" for key in quick_check.QUESTION_KEYS}]
            ),
            [{"question": "Is it ready?", "expectedPoint": "Is it ready?"}],
        )
        with self.assertRaises(ValueError):
            quick_check.clean_questions([{"question": "Is it ready?", "context": "x"}])
        with self.assertRaises(suites.SuiteError):
            BenchmarkSuites.parse_request(
                {"text": "question\nhi\n", "notes": "x"}, PREVIEW_KEYS
            )
        self.assertEqual(
            chat_prompt({"agent_id": AUTO_AGENT_ID, "input": "hi"}, {}), "hi"
        )
        self.assertIsNone(
            chat_prompt({"agent_id": AUTO_AGENT_ID, "input": "hi", "notes": "x"}, {})
        )
        case = {
            "id": "a-case",
            "category": "grounded",
            "input": "A long enough input.",
            "rubric": "Good.",
            "checks": {"must_include": ["x"]},
        }
        self.assertEqual(case_problems(case), [])
        self.assertTrue(case_problems({**case, "notes": "x"}))
        self.assertTrue(
            case_problems({**case, "checks": {"must_include": ["x"], "notes": "x"}})
        )

    def test_unscanned_routes_say_why(self):
        for key, entry in ROUTES.items():
            if entry.unscanned:
                self.assertFalse(
                    entry.free_text
                    or entry.other
                    or entry.model
                    or entry.accepts
                    or entry.nested,
                    key,
                )


if __name__ == "__main__":
    unittest.main()
