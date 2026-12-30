"""The library cases and the list prices, one copy each, and the case model the Lab and the experiment runner share."""
from __future__ import annotations

import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().with_name("data")
CASES_PATH = DATA_DIR / "library-cases.json"
# Lab-only Standard cases: they have no recorded answers or sign-offs, so the scorecards leave them out.
STANDARD_EXTRA_PATH = DATA_DIR / "lab-standard-extra-cases.json"
# Lab-only Safety checks: adversarial cases, kept apart from the Standard checks and the scorecards.
SAFETY_PATH = DATA_DIR / "lab-safety-cases.json"
PRICES_PATH = DATA_DIR / "model-prices-2026-12.json"


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_cases(path=CASES_PATH):
    return load_json(path)


def load_standard_cases(path=CASES_PATH, extra_path=STANDARD_EXTRA_PATH):
    """The Lab's Standard checks: the library cases plus the Lab's extra cases, under one version naming both.

    The extra cases have no recorded answers, so the library scorecards keep reading library-cases.json alone."""
    library, extra = load_json(path), load_json(extra_path)
    return {"schema_version": 1, "dataset_version": f"{library['dataset_version']}+{extra['dataset_version']}",
            "description": f"{library['description']} {extra['description']}",
            "cases": [*library["cases"], *extra["cases"]]}


def load_safety_cases(path=SAFETY_PATH):
    return load_json(path)


def case_input(case):
    """What is sent for one turn of a case: its own input, or its template's sample input."""
    if case.get("use_sample_input"):
        from agent_templates import TEMPLATES

        return TEMPLATES[case["template_id"]]["sample_input"]
    return case["input"]


def case_turns(case):
    """The case's first turn and each follow-up, every turn with the case's template."""
    return [case, *[{"template_id": case["template_id"], **turn} for turn in case.get("follow_ups", [])]]


def single_turn_cases(cases_file, template_id):
    """The template's cases that need no conversation, each with its `prompt`."""
    return tuple({**case, "prompt": case_input(case)} for case in cases_file["cases"]
                 if case["template_id"] == template_id and not case.get("follow_ups"))
