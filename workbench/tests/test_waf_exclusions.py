"""Every free-text JSON field a Lab write route accepts must be excluded from Front Door's managed rule set.

Customer text (apostrophes, dollar amounts, dates, pasted instructions) can match Microsoft_DefaultRuleSet 2.1
attack patterns, and the WAF then answers 403 with an HTML page before the request reaches the Lab. So
`front_door_waf_excluded_json_fields` in workbench/infra/front-door.tf lists those fields by JSON path, with arrays
left out of the path ("turns.question" for {"turns": [{"question": ...}]}).

ROUTES below declares, for each POST, PUT and PATCH route, which body fields are free text and which aren't (ids,
names from a fixed list, flags). The tests fail when a route is added without a declaration, when a request model
gains a text field nobody classified, or when the declared free text and the Terraform list drift apart.
"""

import re
import sys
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
from design_loop import CaseDraftInput, PromptTryInput, RevisionInput, RunInput
from history import Conversation
from pydantic import BaseModel

from .availability_fixture import create_app_with_enabled_builtins as create_app

FRONT_DOOR = Path(__file__).resolve().parents[1] / "infra" / "front-door.tf"
SUITES = Path(__file__).resolve().parents[1] / "benchmark_core" / "suites.py"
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
}


@dataclass(frozen=True)
class Route:
    """A write route's JSON body. `model` is its request model, when it has one; `opaque` names dict-typed model
    fields whose keys are declared here instead. `unscanned` explains a body Front Door's JSON rules never read."""

    free_text: frozenset = frozenset()
    other: frozenset = frozenset()
    model: tuple = ()
    opaque: frozenset = frozenset()
    unscanned: str = ""
    read_by: tuple = ()


def route(free_text=(), other=(), *, model=(), opaque=(), unscanned="", read_by=()):
    return Route(
        frozenset(free_text),
        frozenset(other),
        tuple(model) if isinstance(model, (list, tuple)) else (model,),
        frozenset(opaque),
        unscanned,
        tuple(read_by),
    )


def prefixed(prefix, paths):
    return {f"{prefix}.{path}" for path in paths}


ROUTES = {
    ("POST", "/api/reviews"): route(
        {"input", "history.content"}, {"agent_id", "thread", "model", "history.role"}
    ),
    ("POST", "/api/warm"): route((), {"agent_id", "thread"}),
    ("PUT", "/api/agent-availability/{agent_id}"): route(model=AvailabilityInput),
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
        },
        model=Conversation,
    ),
    ("POST", "/api/agent-drafts"): route({"goal"}, {"template_id"}, model=DraftInput),
    ("POST", "/api/agents"): route(
        {"name", "instructions"}, {"idempotency_key", "template_id"}, model=CreateInput
    ),
    ("POST", "/api/agents/{identifier}/resume"): route(unscanned="no body"),
    # ?for=benchmark sends {"agent", "confirmCost", "instructions"} to benchmark_drafts instead of the model.
    ("POST", "/api/agent-test-cases"): route(
        {"instructions"}, {"template_id", "agent"}, model=CaseDraftInput
    ),
    ("POST", "/api/agent-test-runs"): route(
        {"instructions", *CASE_TEXT},
        {"template_id", *CASE_OTHER},
        model=RunInput,
        opaque={"case"},
    ),
    ("POST", "/api/agent-test-revisions"): route(
        {
            "instructions",
            "failed.text",
            "failed.failures",
            *prefixed("failed", CASE_TEXT),
        },
        {"template_id", *prefixed("failed", CASE_OTHER)},
        model=RevisionInput,
        opaque={"failed.case"},
    ),
    ("POST", "/api/prompt-agent-tries"): route(
        {"instructions", "prompt"}, model=PromptTryInput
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
            "suite.id",
            "suite.version",
            "suite.fingerprint",
        },
    ),
    ("POST", "/api/evaluate/runs/{run_id}/stop"): route(unscanned="no body"),
    ("POST", "/api/benchmark-suites"): route(
        {"name", "text", "filename", "columns.question", "columns.expected_point"},
        {"format"},
        read_by=[SUITES],
    ),
    ("POST", "/api/benchmark-suites/preview"): route(
        {"text", "filename", "columns.question", "columns.expected_point"},
        {"format"},
        read_by=[SUITES],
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


def text_paths(model, prefix=""):
    """(free-form text paths, dict-typed paths) of a request model. Literal values and numbers aren't text."""
    texts, opaque = set(), set()
    for name, info in model.model_fields.items():
        path = f"{prefix}{info.alias or name}"
        pending = [info.annotation]
        while pending:
            kind = pending.pop()
            origin = typing.get_origin(kind)
            if origin is typing.Literal:
                continue
            if origin is not None:
                if origin is dict:
                    opaque.add(path)
                else:
                    pending.extend(typing.get_args(kind))
            elif kind is str:
                texts.add(path)
            elif kind is dict:
                opaque.add(path)
            elif isinstance(kind, type) and issubclass(kind, BaseModel):
                inner_texts, inner_opaque = text_paths(kind, f"{path}.")
                texts |= inner_texts
                opaque |= inner_opaque
    return texts, opaque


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

    def test_every_text_field_of_a_request_model_is_classified(self):
        for key, entry in ROUTES.items():
            for model in entry.model:
                with self.subTest(route=key, model=model.__name__):
                    texts, opaque = text_paths(model)
                    self.assertEqual(
                        sorted(texts - entry.free_text - entry.other),
                        [],
                        "Classify each new text field as free text (and exclude it) or not",
                    )
                    self.assertEqual(
                        sorted(opaque - entry.opaque),
                        [],
                        "Declare the keys of a dict-typed field and mark it opaque",
                    )
                    declared = entry.free_text | entry.other
                    roots = {
                        path
                        for path in declared
                        if not any(path.startswith(f"{o}.") for o in entry.opaque)
                    }
                    raw_only = (
                        roots - texts - {"agent"}
                    )  # ?for=benchmark drafting reads `agent` itself.
                    self.assertEqual(
                        sorted(raw_only),
                        [],
                        "ROUTES names fields the request model doesn't have",
                    )

    def test_a_route_without_a_model_names_fields_its_handler_reads(self):
        endpoints = write_routes()
        for key, entry in ROUTES.items():
            if entry.model or entry.unscanned:
                continue
            with self.subTest(route=key):
                files = [
                    Path(sys.modules[endpoints[key].__module__].__file__),
                    *entry.read_by,
                ]
                source = "\n".join(path.read_text(encoding="utf-8") for path in files)
                for path in sorted(entry.free_text | entry.other):
                    self.assertIn(
                        f'"{path.rsplit(".", 1)[-1]}"',
                        source,
                        f"{path} isn't read by {key[1]}",
                    )

    def test_unscanned_routes_say_why(self):
        for key, entry in ROUTES.items():
            if entry.unscanned:
                self.assertFalse(entry.free_text or entry.other or entry.model, key)


if __name__ == "__main__":
    unittest.main()
