from copy import deepcopy

from ._loader import AGENTS_DIRECTORY, load_agents

MODEL_PROFILES = {
    "reasoning": {
        "label": "Reasoning",
        "reason": "Steps through messy comparisons carefully so missing details and conflicts stand out.",
    },
    "extraction": {
        "label": "Fast extraction",
        "reason": "Pulls stated fields into clean tables or JSON quickly and affordably.",
    },
    "tool_calling": {
        "label": "Tool calling",
        "reason": "Calls lookup and calculation tools in order and sticks to what they return.",
    },
}

# These are also the Create page's group headings, so the Create page and the library filter agree.
# The Create page lists its groups in the order the jobs first appear in LIBRARY_ORDER; SECTORS keeps
# that same order (a test checks it).
SECTORS = (
    {"id": "cross-sector", "label": "Works in any sector"},
    {"id": "private", "label": "Private sector"},
    {"id": "public", "label": "Healthcare and public sector"},
)
INDUSTRIES = (
    {"id": "general-operations", "label": "General operations"},
    {"id": "health-administration", "label": "Health administration"},
    {"id": "government-services", "label": "Government services"},
    {"id": "procurement", "label": "Procurement"},
    {"id": "finance", "label": "Finance"},
    {"id": "customer-operations", "label": "Customer operations"},
    {"id": "field-operations", "label": "Field operations"},
    {"id": "legal-operations", "label": "Legal operations"},
    {"id": "sales", "label": "Sales"},
    {"id": "it-operations", "label": "IT operations"},
    {"id": "retail", "label": "Retail and e-commerce"},
)
TASKS = (
    {"id": "review", "label": "Review"},
    {"id": "extract", "label": "Extract"},
    {"id": "summarize", "label": "Summarize"},
    {"id": "plan", "label": "Plan"},
    {"id": "draft", "label": "Draft"},
    {"id": "triage", "label": "Triage"},
)
# An agent is "reviewed" only after a person signs off its recorded test answers.
# evaluations/test_scorecards.py checks the marking against the recorded sign-offs.
READINESS_LEVELS = (
    {"id": "reviewed", "label": "Reviewed", "description": "A reviewer has signed off on every recorded test answer, and all automated checks passed."},
    {"id": "sample", "label": "Not yet reviewed", "description": "Not yet signed off by a reviewer. Try it here first, then check it against your own policies before production use."},
)
# Where the Lab is putting its depth. Focus agents get the full build-out; every other agent stays listed
# as a preview and still works. An agent file that leaves `availability` out is a preview.
AVAILABILITY_LEVELS = (
    {"id": "focus", "label": "Featured agent", "description": "Flagship template with worked examples, tools, and full coverage."},
    {"id": "preview", "label": "Preview", "description": "Early template with lighter coverage than featured agents."},
)
TOOL_MODES = (
    {"id": "none", "label": "Text only", "description": "Works purely from the text you paste in—no external lookups."},
    {"id": "simulated", "label": "Built-in tools", "description": "Runs read-only lookups and local calculations without changing live systems."},
)

_PROFILE_HINTS = {
    "reasoning": {"relative_cost": "medium", "relative_latency": "medium"},
    "extraction": {"relative_cost": "lower", "relative_latency": "lower"},
    "tool_calling": {"relative_cost": "medium", "relative_latency": "higher"},
}

# Appended to each listed template's instructions so replies stay warm, clear, and colleague-grade
# without repetitive disclaimers or jargon. Voice Live strips ANSWER_LAYOUT before building spoken prompts.
ANSWER_LAYOUT = (
    "Write like a helpful, plain-spoken teammate rather than a form, lawyer, or compliance bot. "
    "Use clear, everyday English that anyone can read in 15 seconds, and avoid corporate jargon or "
    "acronym soup (spell things out naturally—like 'service target' instead of 'SLA', 'account manager' "
    "instead of 'CSM', 'overcharge' or 'billing difference' instead of 'variance', 'power shutoff and lock' "
    "instead of 'LOTO', and 'protective gear' instead of 'PPE'—unless you are quoting an exact ID or code "
    "from the record). "
    "Organize each reply cleanly in four short parts: open with the clear bottom line "
    "(including any compact table or requested format like JSON), support it with exact numbers "
    "and source labels, flag any missing, unclear or conflicting details as direct questions ending "
    "in a question mark, and close with one concrete next step or clearly labeled unsent draft. "
    "Use natural headings or crisp bullets that fit the moment—skip stiff boilerplate. "
    "Never lecture the user about sample data or pad replies with warnings; state the human "
    "decision handoff once, naturally and plainly, and never repeat disclaimers across sections. "
    "When someone asks you to make a call that isn't yours, state plainly who owns it: "
)

# Templates whose recorded acceptance evidence in evaluations/evidence/library-acceptance-2026-09-29.jsonl
# pins the original instruction digest keep this layout until re-recorded via evaluations/library_runs.py.
_RECORDED_ANSWER_LAYOUT = (
    "Format every answer with these four headings, in this order: Result (the direct answer, table or "
    "draft), Why (the facts and source labels that support it), What to check (missing, unclear or "
    "conflicting details, and anything a person must verify) and Next step (one action or question for "
    "a person). Keep each part short. If the user asks for a specific format such as JSON, put it under "
    "Result. Ask for anything missing as a direct question ending in a question mark, under What to "
    "check or Next step. If you are asked to make a decision, say in Next step that the decision isn't "
    "yours and who makes it: "
)
_RECORDED_LAYOUT_TEMPLATES = frozenset({"document-intake"})

# `prepare_draft` ends a draft's instructions with this line and the person's goal. A revision keeps
# that block as it was (draft_revision.py), so the published agent still holds the person's own task.
TASK_MARKER = "\n\nTask described by the user:\n"

# Each agent is one file in agents/. TEMPLATES, TEMPLATE_METADATA and _MATCHERS follow the library's order with
# retired agents last, so the `template_required` candidates come in the order the library lists them;
# LIBRARY_ORDER holds only the listed agents.
_LIBRARY = load_agents(AGENTS_DIRECTORY, {
    "sectors": {item["id"]: item["label"] for item in SECTORS},
    "industries": {item["id"] for item in INDUSTRIES},
    "tasks": {item["id"] for item in TASKS},
    "readiness": {item["id"] for item in READINESS_LEVELS},
    "availability": {item["id"] for item in AVAILABILITY_LEVELS},
    "model_profiles": set(MODEL_PROFILES),
})
TEMPLATES = _LIBRARY.templates
TEMPLATE_METADATA = _LIBRARY.metadata
_MATCHERS = _LIBRARY.matchers
LIBRARY_ORDER = _LIBRARY.library_order
# Retired jobs stay loadable so agents already created from them keep working, but the library no
# longer lists, previews, matches or creates them.
RETIRED_TEMPLATES = _LIBRARY.retired

for _template_id, _metadata_entry in TEMPLATE_METADATA.items():
    if _template_id not in RETIRED_TEMPLATES:
        _template = TEMPLATES[_template_id]
        _layout = _RECORDED_ANSWER_LAYOUT if _template_id in _RECORDED_LAYOUT_TEMPLATES else ANSWER_LAYOUT
        _template["instructions"] = (
            _template["instructions"].rstrip() + " " + _layout + _metadata_entry["human_decision"])


def is_listed(template_id):
    return template_id in TEMPLATES and template_id not in RETIRED_TEMPLATES


def is_featured(template_id):
    """True for a listed agent that is ready to show: a featured agent, or one a person has signed off."""
    if not is_listed(template_id):
        return False
    metadata = TEMPLATE_METADATA[template_id]
    return metadata["availability"] == "focus" or metadata["readiness"] == "reviewed"


def is_available(template_id, include_unfinished=True):
    """Whether the Lab offers this agent. Unfinished agents are offered only when the operator allows them."""
    return is_listed(template_id) and (include_unfinished or is_featured(template_id))

def _matches(matcher, text):
    return all(pattern.search(text) for pattern in matcher)


class TemplateRequiredError(ValueError):
    def __init__(self, candidates):
        self.candidates = candidates
        super().__init__("Choose the closest prepared template")


def model_profile(profile_id):
    return {"id": profile_id, **MODEL_PROFILES[profile_id]}


def _offered(include_unfinished):
    return [key for key in LIBRARY_ORDER if is_available(key, include_unfinished)]


def _listed(include_unfinished=True):
    return [TEMPLATES[key] for key in _offered(include_unfinished)]


def _facet(values, field, include_unfinished=True):
    counts = {item["id"]: 0 for item in values}
    for metadata in (TEMPLATE_METADATA[key] for key in _offered(include_unfinished)):
        selected = metadata[field]
        for identifier in selected if isinstance(selected, list) else [selected]:
            counts[identifier] += 1
    return [{**item, "count": counts[item["id"]]} for item in values if counts[item["id"]]]


def catalog_facets(include_unfinished=True):
    offered = _listed(include_unfinished)
    return {
        "sectors": _facet(SECTORS, "sector", include_unfinished),
        "industries": _facet(INDUSTRIES, "industry", include_unfinished),
        "tasks": _facet(TASKS, "tasks", include_unfinished),
        "readiness": _facet(READINESS_LEVELS, "readiness", include_unfinished),
        "availability": _facet(AVAILABILITY_LEVELS, "availability", include_unfinished),
        "tool_modes": [
            {**item, "count": sum(
                (bool(template["tools"]) if item["id"] == "simulated" else not template["tools"])
                for template in offered
            )}
            for item in TOOL_MODES
            if any((bool(template["tools"]) if item["id"] == "simulated" else not template["tools"])
                   for template in offered)
        ],
    }


def list_templates(include_unfinished=True):
    sectors = {item["id"]: item for item in SECTORS}
    industries = {item["id"]: item for item in INDUSTRIES}
    tasks = {item["id"]: item for item in TASKS}
    readiness = {item["id"]: item for item in READINESS_LEVELS}
    availability = {item["id"]: item for item in AVAILABILITY_LEVELS}
    tool_modes = {item["id"]: item for item in TOOL_MODES}
    result = []
    for identifier in _offered(include_unfinished):
        template, metadata = TEMPLATES[identifier], TEMPLATE_METADATA[identifier]
        profile = template["model_profile"]
        mode = "simulated" if template["tools"] else "none"
        result.append({
            **deepcopy(template),
            "model_profile": model_profile(profile),
            "summary": metadata["summary"],
            "sector": deepcopy(sectors[metadata["sector"]]),
            "industry": deepcopy(industries[metadata["industry"]]),
            "tasks": [deepcopy(tasks[task]) for task in metadata["tasks"]],
            "readiness": deepcopy(readiness[metadata["readiness"]]),
            "availability": deepcopy(availability[metadata["availability"]]),
            "tool_mode": deepcopy(tool_modes[mode]),
            "prerequisites": [
                "A model deployment in your Foundry project",
                "Team-reviewed instructions and test cases built from your own scenarios",
            ],
            "runtime_hint": {
                **_PROFILE_HINTS[profile],
                "basis": f"{MODEL_PROFILES[profile]['label']} profile; actual cost and speed depend on your model and prompt size.",
            },
            "expected_behavior": metadata["expected_behavior"],
            "human_decision": metadata["human_decision"],
            "export": {
                "exportable": True,
                "availability": "after_creation",
                "bundle_kind": "lab-created",
                "package_format": "agent-bundle-v1",
                "sample_name": None,
                "description": (
                    "Create the agent here, then download its bundle to run as a hosted agent "
                    "in your own Foundry project."
                ),
            },
            "keywords": list(metadata["keywords"]),
        })
    return result


def prepare_draft(goal, template_id=None, include_unfinished=True):
    if not isinstance(goal, str) or not 10 <= len(goal) <= 1200 or len(goal.strip()) < 10 or "\x00" in goal:
        raise ValueError("Describe a task in 10 to 1200 characters")
    goal = goal.strip()
    if template_id is None:
        text = goal.casefold()
        candidates = [key for key, matcher in _MATCHERS.items() if is_available(key, include_unfinished) and _matches(matcher, text)]
        if len(candidates) != 1:
            raise TemplateRequiredError(candidates)
        template_id = candidates[0]
    if not isinstance(template_id, str) or not is_available(template_id, include_unfinished):
        raise ValueError("Unknown prepared template")
    template = TEMPLATES[template_id]
    instructions = template["instructions"] + TASK_MARKER + goal
    if len(instructions) > 6000:
        raise ValueError("Prepared task instructions exceed the limit")
    return {
        "template_id": template_id, "name": template["label"], "instructions": instructions,
        "goal": goal, "source": "template", "sample_input": template["sample_input"],
    }
