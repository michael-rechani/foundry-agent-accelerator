"""The Use-case library: the four built flagship agents, described for browsing.

use_case_library.json is written by hand. Each entry describes one agent that already exists in
agents.json, using only facts the repo already holds (its scorecard, its docs and its sample
prompts). This module only reads and checks that file. It calls no model, no gateway and no Azure
service, and it imports nothing from the Lab, so it is safe to run anywhere.

An entry links to the Lab like this:
  Try it        open Chat (/#chat) with agent_id, and offer example_prompts
  Test it       dataset_refs (Experiments datasets) and scorecard_ref (the recorded test results)
  Make your own Agent library > Design in plain English page (/#build); nothing is prefilled
"""
import json
import re
from pathlib import Path

PATH = Path(__file__).with_name("use_case_library.json")
AGENTS_PATH = Path(__file__).with_name("agents.json")
SCORECARDS_PATH = Path(__file__).with_name("agent_scorecards.json")
RECORDED_ANSWERS_PATH = Path(__file__).with_name("recorded_answers.json")
DEMO_TOOLS_PATH = Path(__file__).with_name("agent_runtime") / "demo_tools.py"

# Shown as chips. Add a value here and in use_case_library.schema.json when a new feature is needed.
FEATURES = (
    "model-router",
    "hosted-agent",
    "prompt-agent",
    "mcp-tools",
    "voice",
    "deterministic-calculation",
    "approval-boundary",
    "injection-resistance",
)

# The order the UI can show them in.
ENTRY_KEYS = (
    "id",
    "title",
    "category",
    "problem",
    "who_asks",
    "example_prompts",
    "features_shown",
    "tools",
    "what_to_notice",
    "data_sources",
    "agent_id",
    "scorecard_ref",
    "dataset_refs",
    "recorded_answer_keys",
    "caveats",
)

# Longest text, in characters. use_case_library.schema.json repeats these numbers.
TEXT_LIMITS = {
    "id": 63,
    "title": 60,
    "category": 40,
    "problem": 300,
    "who_asks": 160,
    "example_prompts": 1500,
    "what_to_notice": 240,
    "data_sources": 160,
    "caveats": 280,
}

# Fewest and most items in each list. The schema repeats these too.
LIST_SIZES = {
    "example_prompts": (2, 4),
    "features_shown": (1, 8),
    "tools": (0, 4),
    "what_to_notice": (2, 4),
    "data_sources": (1, 4),
    "dataset_refs": (0, 8),
    "recorded_answer_keys": (0, 1),
    "caveats": (1, 4),
}

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TOOL_NAME = re.compile(r"[a-z][a-z0-9_]*")
# A repo-relative doc path is fine; a web address is not.
WEB_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://|\bwww\.", re.IGNORECASE)
# GUIDs (subscription or tenant ids), ARM paths, key material and long token-like runs.
SECRET_LIKE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|/subscriptions/|-----BEGIN|\b(?:AccountKey|SharedAccessKey|Bearer)\b"
    r"|\b[0-9a-f]{32,}\b|[A-Za-z0-9+/]{40,}={0,2}",
    re.IGNORECASE,
)
FIXTURE_ID = re.compile(r"\b[A-Z]{2,5}-[A-Z]{3,5}-[A-Z0-9]+\b")
SENTENCE_END = re.compile(r"[.!?](?:\s|$)")


def _text_problems(label, value, limit, multiline=False):
    if not isinstance(value, str) or not value.strip():
        return [f"{label} needs plain text"]
    problems = []
    if value != value.strip():
        problems.append(f"{label} has spaces at the start or end")
    if len(value) > limit:
        problems.append(f"{label} is longer than {limit} characters")
    if not multiline and ("\n" in value or "\r" in value):
        problems.append(f"{label} must be one line")
    if WEB_ADDRESS.search(value):
        problems.append(f"{label} has a web address; use a repo-relative doc path instead")
    if SECRET_LIKE.search(value):
        problems.append(f"{label} looks like a secret or an ID")
    return problems


def _list(entry, key, label, problems):
    """The list under key when its size is allowed, else an empty one and a problem."""
    low, high = LIST_SIZES[key]
    value = entry.get(key)
    if not isinstance(value, list) or not low <= len(value) <= high:
        problems.append(f"{label}.{key} needs {low} to {high} items")
        return []
    return value


def _strings(entry, key, label, problems, multiline=False):
    items = _list(entry, key, label, problems)
    for position, item in enumerate(items):
        problems += _text_problems(f"{label}.{key}[{position}]", item, TEXT_LIMITS[key], multiline)
    if len(set(map(str, items))) != len(items):
        problems.append(f"{label}.{key} repeats an item")
    return items


def _runtime_tools(tools_source, agent_id):
    """The tool names demo_tools.py gives an agent. A prompt agent has no entry there, so it has none."""
    match = re.search(rf'"{re.escape(agent_id)}":\s*\[([^\]]*)\]', tools_source)
    return [name.strip() for name in match.group(1).split(",") if name.strip()] if match else []


def _check_entry(entry, label, agents, scorecard_ids, recorded_ids, tools_source):
    problems = []
    keys = set(entry)
    if keys - set(ENTRY_KEYS):
        problems.append(f"{label} has fields that are not allowed: {sorted(keys - set(ENTRY_KEYS))}")
    if set(ENTRY_KEYS) - keys:
        problems.append(f"{label} is missing fields: {sorted(set(ENTRY_KEYS) - keys)}")

    entry_id = entry.get("id")
    problems += _text_problems(f"{label}.id", entry_id, TEXT_LIMITS["id"])
    if isinstance(entry_id, str) and not SLUG.fullmatch(entry_id):
        problems.append(f"{label}.id must be lowercase words joined by hyphens")
    for key in ("title", "category", "who_asks"):
        problems += _text_problems(f"{label}.{key}", entry.get(key), TEXT_LIMITS[key])
    problem = entry.get("problem")
    problems += _text_problems(f"{label}.problem", problem, TEXT_LIMITS["problem"])
    if isinstance(problem, str) and len(SENTENCE_END.findall(problem)) > 2:
        problems.append(f"{label}.problem must be one or two sentences")

    agent_id = entry.get("agent_id")
    agent = agents.get(agent_id) if isinstance(agent_id, str) else None
    if agent is None:
        problems.append(f"{label}.agent_id must be an agent id in agents.json, not {agent_id!r}")

    prompts = _strings(entry, "example_prompts", label, problems, multiline=True)
    if agent is not None:
        real = {prompt["text"] for prompt in agent["prompts"]}
        for position, text in enumerate(prompts):
            if text not in real:
                problems.append(f"{label}.example_prompts[{position}] is not one of the prompts of {agent_id} in agents.json")

    features = _list(entry, "features_shown", label, problems)
    for feature in features:
        if feature not in FEATURES:
            problems.append(f"{label}.features_shown has {feature!r}, which is not in the feature list")
    if len(set(map(str, features))) != len(features):
        problems.append(f"{label}.features_shown repeats a feature")

    tools = _list(entry, "tools", label, problems)
    for tool in tools:
        if not isinstance(tool, str) or not TOOL_NAME.fullmatch(tool):
            problems.append(f"{label}.tools needs tool names such as lookup_catalog_item")
    if len(set(map(str, tools))) != len(tools):
        problems.append(f"{label}.tools repeats a tool")
    if agent is not None and set(map(str, tools)) != set(_runtime_tools(tools_source, agent_id)):
        problems.append(f"{label}.tools must be the tools demo_tools.py gives {agent_id}")

    if agent is not None:
        if ("hosted-agent" in features) != (agent["agent_kind"] == "hosted"):
            problems.append(f"{label}.features_shown must list hosted-agent exactly when {agent_id} is a hosted agent")
        if ("prompt-agent" in features) != (agent["agent_kind"] == "prompt"):
            problems.append(f"{label}.features_shown must list prompt-agent exactly when {agent_id} is a prompt agent")
        if ("model-router" in features) != (agent["model"] == "model-router"):
            problems.append(f"{label}.features_shown must list model-router exactly when {agent_id} uses it")
    if "mcp-tools" in features and not tools:
        problems.append(f"{label}.features_shown lists mcp-tools but the entry has no tools")
    if "deterministic-calculation" in features and not any(
        isinstance(tool, str) and tool.startswith("calculate_") for tool in tools
    ):
        problems.append(f"{label}.features_shown lists deterministic-calculation but no calculate_ tool is named")

    _strings(entry, "what_to_notice", label, problems)
    sources = _strings(entry, "data_sources", label, problems)
    for position, source in enumerate(sources):
        for fixture in FIXTURE_ID.findall(source) if isinstance(source, str) else ():
            if fixture not in tools_source:
                problems.append(f"{label}.data_sources[{position}] names {fixture}, which demo_tools.py does not hold")
    _strings(entry, "caveats", label, problems)

    scorecard_ref = entry.get("scorecard_ref")
    if scorecard_ref is not None and not (
        isinstance(scorecard_ref, str) and scorecard_ref in scorecard_ids and scorecard_ref == agent_id
    ):
        problems.append(f"{label}.scorecard_ref must be null or the scorecard of its own agent")

    for key in _list(entry, "recorded_answer_keys", label, problems):
        if not (isinstance(key, str) and key in recorded_ids and key == agent_id):
            problems.append(f"{label}.recorded_answer_keys has {key!r}, which is not a recorded answer of its own agent")

    # Experiments datasets are built elsewhere, so only the shape is checked here.
    refs = _list(entry, "dataset_refs", label, problems)
    for ref in refs:
        if not isinstance(ref, str) or not SLUG.fullmatch(ref):
            problems.append(f"{label}.dataset_refs needs dataset ids, which are lowercase words joined by hyphens")
    if len(set(map(str, refs))) != len(refs):
        problems.append(f"{label}.dataset_refs repeats a dataset")
    return problems


def validate_library(data, agents, scorecard_ids, recorded_ids, tools_source):
    """Every problem found in the library, as plain sentences. An empty list means it is good.

    agents: the agents.json agents by id. scorecard_ids and recorded_ids: the template ids that have a
    scorecard or a recorded answer. tools_source: the text of agent_runtime/demo_tools.py.
    """
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("entries"), list):
        return ["the file has an unsupported shape; it needs schema_version 1 and an entries list"]
    if set(data) != {"schema_version", "entries"}:
        return [f"the file has fields that are not allowed: {sorted(set(data) - {'schema_version', 'entries'})}"]
    if not data["entries"]:
        return ["the library needs at least one entry"]
    problems = []
    seen = set()
    for index, entry in enumerate(data["entries"]):
        entry_id = entry.get("id") if isinstance(entry, dict) else None
        label = f"entry {entry_id!r}" if isinstance(entry_id, str) else f"entry {index}"
        if not isinstance(entry, dict):
            problems.append(f"{label} must be an object")
            continue
        if isinstance(entry_id, str) and entry_id in seen:
            problems.append(f"{label} repeats an id")
        seen.add(entry_id)
        problems += _check_entry(entry, label, agents, scorecard_ids, recorded_ids, tools_source)
    return problems


def load_use_case_library(
    path=PATH,
    agents_path=AGENTS_PATH,
    scorecards_path=SCORECARDS_PATH,
    recorded_answers_path=RECORDED_ANSWERS_PATH,
    demo_tools_path=DEMO_TOOLS_PATH,
):
    """The library entries in display order. A bad file stops the caller instead of showing wrong facts."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    agents = {agent["id"]: agent for agent in json.loads(Path(agents_path).read_text(encoding="utf-8"))}
    scorecards = json.loads(Path(scorecards_path).read_text(encoding="utf-8"))
    recorded = json.loads(Path(recorded_answers_path).read_text(encoding="utf-8"))
    problems = validate_library(
        data,
        agents,
        {card["template_id"] for card in scorecards["scorecards"]},
        {answer["template_id"] for answer in recorded["answers"]},
        Path(demo_tools_path).read_text(encoding="utf-8"),
    )
    if problems:
        raise ValueError("use_case_library.json: " + "; ".join(problems))
    return data["entries"]


if __name__ == "__main__":
    print(f"use_case_library.json is valid: {len(load_use_case_library())} entries")
