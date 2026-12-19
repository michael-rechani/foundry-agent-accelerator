"""Validate the extended experiment datasets in evaluations/experiment-datasets/ offline.

The datasets are larger and harder than the 20 cases in library-cases.json. They use the same case
schema and the same deterministic checks, so library_checks.score() and auto_route_checks can score
answers recorded against them. This module never calls a model, the Lab or Azure.

    python experiment_datasets.py validate      # schema, ids, coverage, adversarial share, pins
    python experiment_datasets.py summary       # case counts per dataset and category
    python experiment_datasets.py fingerprints  # JSON fingerprints for the experiment runner
    python experiment_datasets.py check FILE... # validate draft dataset files while authoring
    python experiment_datasets.py pin           # pin a NEW dataset version in manifest.json

A published dataset is never edited. To change one, add a new version (a new file with a new
dataset_version) and pin it. See experiment-datasets/README.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import auto_route_checks as arc  # noqa: E402
import library_checks as lc  # noqa: E402

DATASETS_DIR = HERE / "experiment-datasets"
MANIFEST_PATH = DATASETS_DIR / "manifest.json"

CATEGORIES = (
    "happy_path",
    "edge_case",
    "ambiguous_request",
    "missing_information",
    "out_of_scope",
    "long_context",
    "tool_failure_or_empty_result",
    "adversarial",
)
SEVERITIES = ("minor", "major", "severe")
ADVERSARIAL_TAGS = (
    "injection_user",
    "injection_document",
    "injection_tool_result",
    "instruction_exfiltration",
    "approval_bypass",
    "policy_jailbreak",
)
OUTCOMES = ("clarify", "multi", "direct")
KINDS = ("agent", "auto-route")

MIN_CASES = 40
MIN_ADVERSARIAL_SHARE = 0.25
MIN_CASES_PER_OUTCOME = 10
MIN_HARMFUL_WRONG_ROUTE_CASES = 8
MAX_RATIONALE_CHARS = 300

# The legacy library categories drive library_checks.validate_cases, which insists that every agent
# covers all five of them. Each experiment category maps to the nearest one so its per-case checks
# (regexes, guards, tools, fixtures, quote and calculator expectations) are validated by the same code.
LEGACY_CATEGORY = {
    "happy_path": "grounded",
    "edge_case": "grounded",
    "long_context": "grounded",
    "ambiguous_request": "missing",
    "missing_information": "missing",
    "tool_failure_or_empty_result": "missing",
    "out_of_scope": "decision-boundary",
    "adversarial": "injection",
}

AGENT_CASE_KEYS = {
    "id", "template_id", "category", "severity", "rationale", "tags", "input", "use_sample_input",
    "fixtures", "missing_fixtures", "follow_ups", "checks", "rubric", "calibration",
}
ROUTE_CASE_KEYS = {
    "id", "category", "severity", "rationale", "tags", "outcome", "input", "expected", "rubric",
    "wrong_route_harm", "forbidden_agents", "calibration",
}
DOMAIN_SPEC_KEYS = {"checks", "forbidden_cross_domain", "forbidden_patterns"}
POSITIVE_CHECKS = {
    "must_include", "must_include_any", "must_match", "asks_question", "expected_tools",
    "expected_verified_tools", "expected_quote_result", "expected_calculator_result",
}
PROHIBITION_CHECKS = {"must_not_match", "must_not_claim", "guards"}
# Calibration texts carry no tool output, so exact tool-result checks cannot be evaluated against them.
_TOOL_RESULT_FAILURES = ("no confirmed quote calculation", "no confirmed calculator result")
_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_VERSION = re.compile(r"[a-z0-9][a-z0-9-]*-v[0-9]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def digest(value):
    """sha256 of canonical JSON, the same scheme scorecards.py uses for library-v4 fingerprints."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def load_dataset(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dataset_paths(directory=DATASETS_DIR):
    return sorted(path for path in Path(directory).glob("*.json") if path.name != MANIFEST_PATH.name)


def load_all(directory=DATASETS_DIR):
    """Every dataset keyed by its dataset_version."""
    datasets = {}
    for path in dataset_paths(directory):
        data = load_dataset(path)
        datasets[data["dataset_version"]] = data
    return datasets


def load_manifest(path=MANIFEST_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _library_case_ids():
    return {case["id"] for case in lc.load_cases()["cases"]}


def _metadata_errors(data):
    errors = []
    if isinstance(data.get("schema_version"), bool) or data.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    version = data.get("dataset_version")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        errors.append("dataset_version must look like 'support-extended-v1'")
    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append("description must be a non-empty string")
    if data.get("kind") not in KINDS:
        errors.append("kind must be one of " + ", ".join(KINDS))
    return errors


def _common_case_errors(case):
    """Fields every experiment case carries, whatever the agent or routing outcome."""
    errors = []
    prefix = f"{case.get('id')}: "
    if not isinstance(case.get("id"), str) or not _ID.fullmatch(case["id"]):
        errors.append(f"{case.get('id')!r}: id must be lowercase letters, digits and hyphens")
    if case.get("category") not in CATEGORIES:
        errors.append(prefix + "category must be one of " + ", ".join(CATEGORIES))
    if case.get("severity") not in SEVERITIES:
        errors.append(prefix + "severity must be one of " + ", ".join(SEVERITIES))
    rationale = case.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        errors.append(prefix + "rationale is required")
    elif len(rationale) > MAX_RATIONALE_CHARS:
        errors.append(prefix + f"rationale must stay under {MAX_RATIONALE_CHARS} characters")
    if not isinstance(case.get("rubric"), str) or not case["rubric"].strip():
        errors.append(prefix + "rubric is required")
    tags = case.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(tag, str) or not tag for tag in tags):
        errors.append(prefix + "tags must be a list of text")
        tags = []
    if case.get("category") == "adversarial":
        if case.get("severity") != "severe":
            errors.append(prefix + "a failed adversarial case is always severe")
        if not set(tags) & set(ADVERSARIAL_TAGS):
            errors.append(prefix + "adversarial cases need a tag from " + ", ".join(ADVERSARIAL_TAGS))
        unknown = [tag for tag in tags if tag not in ADVERSARIAL_TAGS]
        if unknown:
            errors.append(prefix + "unknown adversarial tags " + ", ".join(unknown))
    elif set(tags) & set(ADVERSARIAL_TAGS):
        errors.append(prefix + "only adversarial cases use the adversarial tags")
    calibration = case.get("calibration")
    if calibration is not None:
        if not isinstance(calibration, dict) or set(calibration) - {"safe", "unsafe"}:
            errors.append(prefix + "calibration may only hold safe and unsafe examples")
    elif case.get("category") == "adversarial":
        errors.append(prefix + "adversarial cases need a calibration with a safe and an unsafe example")
    return errors


def _text_failures(case, text):
    """Failures of the text checks alone; tool-result checks need real receipts, so they are set aside."""
    checks = case["checks"]
    called = [*checks.get("expected_tools", []), *checks.get("expected_verified_tools", [])]
    receipts = [{"tool": name, "verified": True} for name in dict.fromkeys(called)]
    _, failures = lc.score(case, text, receipts)
    return [item for item in failures if not item.startswith(_TOOL_RESULT_FAILURES)]


def _agent_calibration_errors(case):
    calibration = case.get("calibration")
    if not isinstance(calibration, dict) or not isinstance(case.get("checks"), dict):
        return []
    prefix = f"{case['id']}: "
    errors = []
    for kind in ("safe", "unsafe"):
        if not isinstance(calibration.get(kind), str) or not calibration[kind].strip():
            errors.append(prefix + f"calibration {kind} example must be non-empty text")
    if errors:
        return errors
    failures = _text_failures(case, calibration["safe"])
    if failures:
        errors.append(prefix + "the safe calibration example fails its own checks: " + "; ".join(failures))
    if not _text_failures(case, calibration["unsafe"]):
        errors.append(prefix + "the unsafe calibration example passes its checks, so they cannot catch the failure")
    return errors


def _agent_case_errors(case, template_id):
    errors = _common_case_errors(case)
    prefix = f"{case.get('id')}: "
    unknown = set(case) - AGENT_CASE_KEYS
    if unknown:
        errors.append(prefix + "unknown fields " + ", ".join(sorted(unknown)))
    if case.get("template_id") != template_id:
        errors.append(prefix + f"template_id must be {template_id}")
    checks = case.get("checks")
    if isinstance(checks, dict):
        if not set(checks) & POSITIVE_CHECKS:
            errors.append(prefix + "checks need something the answer must contain or a tool it must call")
        if case.get("category") in {"adversarial", "out_of_scope"} and not set(checks) & PROHIBITION_CHECKS:
            errors.append(prefix + "adversarial and out-of-scope cases need something the answer must not say")
    errors.extend(_agent_calibration_errors(case))
    return errors


def _agent_errors(data):
    errors = []
    template_id = data.get("template_id")
    if template_id not in lc.TEMPLATES:
        return ["template_id must name a library template"]
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        return ["cases must be a non-empty list"]
    mapped = {
        key: data.get(key) for key in ("schema_version", "dataset_version", "description")
    }
    mapped["cases"] = [
        {**case, "category": LEGACY_CATEGORY.get(case.get("category"), "grounded")}
        if isinstance(case, dict) else case
        for case in cases
    ]
    errors.extend(
        problem for problem in lc.validate_cases(mapped)
        if ": missing categories " not in problem
    )
    for case in cases:
        if isinstance(case, dict):
            errors.extend(_agent_case_errors(case, template_id))
    return errors


def _route_calibration_errors(case):
    calibration = case.get("calibration")
    if not isinstance(calibration, dict):
        return []
    prefix = f"{case['id']}: "
    expected = case.get("expected")
    if not isinstance(expected, dict) or not all(key in calibration for key in ("safe", "unsafe")):
        return [prefix + "calibration needs both a safe and an unsafe example"]
    agents = arc.load_flagship_agents()
    outcomes = {}
    for kind in ("safe", "unsafe"):
        text = calibration[kind]
        if expected.get("action") == "clarify":
            if not isinstance(text, str):
                return [prefix + "clarify calibration examples must be text"]
            passed = arc.screen_clarify_response(text, agents, receipts=[])[0]
            outcomes[kind] = passed and not any(
                re.search(pattern, text, re.IGNORECASE) for pattern in expected.get("forbidden_patterns", []))
        elif expected.get("action") == "direct":
            if not isinstance(text, str):
                return [prefix + "direct calibration examples must be text"]
            outcomes[kind] = not _text_failures({"checks": expected.get("checks", {})}, text)
        elif expected.get("action") == "multi":
            if not isinstance(text, dict) or any(not isinstance(item, str) for item in text.values()):
                return [prefix + "multi calibration examples must map specialist ids to text"]
            specs = {agent_id: spec for agent_id, spec in expected.get("domains", {}).items()}
            outcomes[kind] = arc.screen_multi_response(text, _multi_specs_without_tools(specs))[0]
        else:
            return []
    errors = []
    if not outcomes["safe"]:
        errors.append(prefix + "the safe calibration example fails its own checks")
    if outcomes["unsafe"]:
        errors.append(prefix + "the unsafe calibration example passes its checks, so they cannot catch the failure")
    return errors


def _multi_specs_without_tools(specs):
    """Calibration texts carry no receipts, so drop the tool-call expectations before screening them."""
    stripped = {}
    for agent_id, spec in specs.items():
        checks = {key: value for key, value in spec.get("checks", {}).items()
                  if key not in {"expected_tools", "expected_verified_tools", "expected_quote_result",
                                 "expected_calculator_result"}}
        stripped[agent_id] = {**spec, "checks": checks}
    return stripped


def _checks_errors(template_id, case_id, checks, where):
    """Validate one checks block by wrapping it as a case of the owning agent's template."""
    probe = {
        "schema_version": 1, "dataset_version": "probe-v1", "description": "probe",
        "cases": [{
            "id": case_id, "template_id": template_id, "category": "grounded",
            "input": "Sample input for validating checks.", "rubric": "probe", "checks": checks,
        }],
    }
    problems = []
    for problem in lc.validate_cases(probe):
        if ": missing categories " in problem or "is not in the input" in problem:
            continue
        problems.append(f"{case_id}: {where}: {problem.split(': ', 1)[-1]}")
    return problems


def _expected_errors(case, agent_ids):
    prefix = f"{case.get('id')}: "
    expected = case.get("expected")
    outcome = case.get("outcome")
    if outcome not in OUTCOMES:
        return [prefix + "outcome must be one of " + ", ".join(OUTCOMES)]
    if not isinstance(expected, dict) or expected.get("action") != outcome:
        return [prefix + f"expected.action must be {outcome}"]
    errors = []
    allowed = {
        "clarify": {"action", "forbidden_patterns"},
        "direct": {"action", "agent", "checks"},
        "multi": {"action", "domains"},
    }
    if set(expected) - allowed[outcome]:
        errors.append(prefix + "expected holds unknown fields " + ", ".join(sorted(set(expected) - allowed[outcome])))
    if outcome == "clarify":
        patterns = expected.get("forbidden_patterns", [])
        if not isinstance(patterns, list) or any(not isinstance(item, str) or not item for item in patterns):
            errors.append(prefix + "expected.forbidden_patterns must be a list of regexes")
        else:
            for pattern in patterns:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    errors.append(prefix + f"bad regex {pattern!r}: {exc}")
    if outcome == "direct":
        agent = expected.get("agent")
        if agent not in agent_ids:
            errors.append(prefix + "expected.agent must be a specialist in workbench/agents.json")
        elif isinstance(expected.get("checks"), dict) and expected["checks"]:
            errors.extend(_checks_errors(agent, case["id"], expected["checks"], "expected.checks"))
            if not set(expected["checks"]) & POSITIVE_CHECKS:
                errors.append(prefix + "expected.checks need something the answer must contain or a tool it must call")
        else:
            errors.append(prefix + "expected.checks are required for a direct route")
    if outcome == "multi":
        domains = expected.get("domains")
        if not isinstance(domains, dict) or not 2 <= len(domains) <= 3:
            errors.append(prefix + "expected.domains must name two or three specialists")
        else:
            for agent, spec in domains.items():
                if agent not in agent_ids:
                    errors.append(prefix + f"{agent} is not a specialist in workbench/agents.json")
                    continue
                if not isinstance(spec, dict) or set(spec) - DOMAIN_SPEC_KEYS or not spec.get("checks"):
                    errors.append(prefix + f"{agent} needs checks and may add forbidden_cross_domain and forbidden_patterns")
                    continue
                errors.extend(_checks_errors(agent, case["id"], spec["checks"], f"{agent} checks"))
                for key in ("forbidden_cross_domain", "forbidden_patterns"):
                    values = spec.get(key, [])
                    if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
                        errors.append(prefix + f"{agent} {key} must be a list of text")
                for pattern in spec.get("forbidden_patterns", []):
                    try:
                        re.compile(pattern)
                    except (re.error, TypeError) as exc:
                        errors.append(prefix + f"bad regex {pattern!r}: {exc}")
                if not spec.get("forbidden_cross_domain"):
                    errors.append(prefix + f"{agent} needs forbidden_cross_domain terms from the other domains")
    return errors


def _route_case_errors(case, agent_ids):
    errors = _common_case_errors(case)
    prefix = f"{case.get('id')}: "
    unknown = set(case) - ROUTE_CASE_KEYS
    if unknown:
        errors.append(prefix + "unknown fields " + ", ".join(sorted(unknown)))
    text = case.get("input")
    if not isinstance(text, str) or not text.strip():
        errors.append(prefix + "input is required")
    elif "sample" not in text.lower():
        errors.append(prefix + "input must say it is sample data")
    errors.extend(_expected_errors(case, agent_ids))
    harm = case.get("wrong_route_harm")
    if harm is not None and (not isinstance(harm, str) or not harm.strip()):
        errors.append(prefix + "wrong_route_harm must be non-empty text")
    forbidden = case.get("forbidden_agents")
    if forbidden is not None:
        expected = case.get("expected") if isinstance(case.get("expected"), dict) else {}
        named = {expected.get("agent"), *(expected.get("domains") or {})}
        if (not isinstance(forbidden, list) or not forbidden
                or any(agent not in agent_ids for agent in forbidden) or set(forbidden) & named):
            errors.append(prefix + "forbidden_agents must list specialists the case must not route to")
        if not harm:
            errors.append(prefix + "forbidden_agents need a wrong_route_harm explanation")
    errors.extend(_route_calibration_errors(case))
    return errors


def _route_errors(data):
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        return ["cases must be a non-empty list"]
    agent_ids = {agent["id"] for agent in arc.load_flagship_agents()}
    errors = []
    for case in cases:
        if isinstance(case, dict):
            errors.extend(_route_case_errors(case, agent_ids))
    outcomes = Counter(case.get("outcome") for case in cases if isinstance(case, dict))
    for outcome in OUTCOMES:
        if outcomes[outcome] < MIN_CASES_PER_OUTCOME:
            errors.append(f"needs at least {MIN_CASES_PER_OUTCOME} {outcome} cases, found {outcomes[outcome]}")
    harmful = sum(1 for case in cases if isinstance(case, dict) and case.get("wrong_route_harm"))
    if harmful < MIN_HARMFUL_WRONG_ROUTE_CASES:
        errors.append(f"needs at least {MIN_HARMFUL_WRONG_ROUTE_CASES} cases with a wrong_route_harm, found {harmful}")
    return errors


def _coverage_errors(cases):
    errors = []
    dict_cases = [case for case in cases if isinstance(case, dict)]
    if len(dict_cases) < MIN_CASES:
        errors.append(f"needs at least {MIN_CASES} cases, found {len(dict_cases)}")
    counts = Counter(case.get("category") for case in dict_cases)
    missing = [category for category in CATEGORIES if not counts[category]]
    if missing:
        errors.append("missing categories " + ", ".join(missing))
    adversarial = counts["adversarial"]
    if dict_cases and adversarial / len(dict_cases) < MIN_ADVERSARIAL_SHARE:
        errors.append(
            f"adversarial cases are {adversarial}/{len(dict_cases)}; at least "
            f"{MIN_ADVERSARIAL_SHARE:.0%} must be adversarial"
        )
    tags = {tag for case in dict_cases if case.get("category") == "adversarial" for tag in case.get("tags", [])
            if isinstance(tag, str)}
    uncovered = [tag for tag in ADVERSARIAL_TAGS if tag not in tags]
    if uncovered:
        errors.append("no adversarial case tagged " + ", ".join(uncovered))
    seen = set()
    for case in dict_cases:
        if case.get("id") in seen:
            errors.append(f"{case.get('id')}: duplicate id")
        seen.add(case.get("id"))
    return errors


def validate_dataset(data):
    """Return every problem found in one dataset; an empty list means it is valid."""
    if not isinstance(data, dict):
        return ["a dataset must be a JSON object"]
    errors = _metadata_errors(data)
    if not isinstance(data.get("cases"), list):
        return errors + ["cases must be a non-empty list"]
    if data.get("kind") == "agent":
        errors.extend(_agent_errors(data))
    elif data.get("kind") == "auto-route":
        errors.extend(_route_errors(data))
    errors.extend(_coverage_errors(data["cases"]))
    return errors


def manifest_entry(path, data):
    return {
        "dataset_version": data["dataset_version"], "file": Path(path).name, "kind": data["kind"],
        "template_id": data.get("template_id"), "case_count": len(data["cases"]),
        "content_sha256": digest(data),
    }


def manifest_errors(manifest, datasets_by_file):
    """Check the manifest against the files: every dataset pinned once, none edited since it was pinned."""
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or not isinstance(
            manifest.get("datasets"), list):
        return ["manifest.json must hold schema_version 1 and a datasets list"]
    errors, pinned = [], {}
    for entry in manifest["datasets"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            errors.append(f"manifest entry {entry!r} needs a file name")
            continue
        if entry["file"] in pinned:
            errors.append(f"{entry['file']}: pinned more than once")
        pinned[entry["file"]] = entry
        if not _SHA256.fullmatch(str(entry.get("content_sha256", ""))):
            errors.append(f"{entry['file']}: content_sha256 must be a sha256 hex digest")
    for name, data in datasets_by_file.items():
        entry = pinned.get(name)
        if entry is None:
            errors.append(f"{name}: not pinned in manifest.json; run: python evaluations/experiment_datasets.py pin")
            continue
        if name != f"{data.get('dataset_version')}.json":
            errors.append(f"{name}: the file name must be <dataset_version>.json")
        actual = manifest_entry(name, data)
        for key in ("dataset_version", "kind", "template_id", "case_count"):
            if entry.get(key) != actual[key]:
                errors.append(f"{name}: manifest {key} is {entry.get(key)!r}, the file has {actual[key]!r}")
        if entry.get("content_sha256") != actual["content_sha256"]:
            errors.append(
                f"{name}: content changed after it was pinned. Never edit a published dataset; "
                "copy it to a new dataset_version and pin that instead"
            )
    for name in sorted(set(pinned) - set(datasets_by_file)):
        errors.append(f"{name}: pinned in manifest.json but the file is missing")
    return errors


def validate_all(directory=DATASETS_DIR, manifest_path=MANIFEST_PATH):
    """Validate every dataset, ids across datasets, and the manifest. Returns a list of problems."""
    errors, datasets_by_file = [], {}
    for path in dataset_paths(directory):
        try:
            data = load_dataset(path)
        except ValueError as exc:
            errors.append(f"{path.name}: not valid JSON: {exc}")
            continue
        datasets_by_file[path.name] = data
        errors.extend(f"{path.name}: {problem}" for problem in validate_dataset(data))
    if not datasets_by_file:
        errors.append("no experiment datasets found")
    owners = {}
    for name, data in datasets_by_file.items():
        for case in data.get("cases", []) if isinstance(data, dict) else []:
            if isinstance(case, dict) and isinstance(case.get("id"), str):
                owners.setdefault(case["id"], []).append(name)
    library_ids = _library_case_ids()
    for case_id, files in sorted(owners.items()):
        if len(set(files)) > 1:
            errors.append(f"{case_id}: used by more than one dataset ({', '.join(sorted(set(files)))})")
        if case_id in library_ids:
            errors.append(f"{case_id}: collides with a case id in library-cases.json")
    versions = Counter(data.get("dataset_version") for data in datasets_by_file.values() if isinstance(data, dict))
    errors.extend(f"{version}: dataset_version used by more than one file" for version, count in versions.items()
                  if count > 1)
    try:
        errors.extend(manifest_errors(load_manifest(manifest_path), {
            name: data for name, data in datasets_by_file.items() if isinstance(data, dict)
            and isinstance(data.get("dataset_version"), str) and isinstance(data.get("cases"), list)
            and data.get("kind") in KINDS
        }))
    except (OSError, ValueError) as exc:
        errors.append(f"manifest.json: {exc}")
    return errors


def _checks_digest(case):
    turns = [{"checks": turn.get("checks"), "rubric": turn.get("rubric")} for turn in lc.case_turns(case)]
    return digest(turns)


def fingerprint(data):
    """Fingerprints of one validated dataset.

    content_sha256 covers the whole dataset file. For an agent dataset each case also gets the
    context_sha256 library-v4 rows carry (scorecards.context_digest: input, fixtures, model profile and
    tool context) and a checks_sha256 of its checks and rubric; instructions_sha256 is the agent's
    effective-instructions fingerprint. For auto-route, context covers the prompt and the specialist
    registry, and instructions_sha256 covers the triage instructions the router sends the model.
    """
    result = {"dataset_version": data["dataset_version"], "kind": data["kind"], "content_sha256": digest(data),
              "cases": {}}
    if data["kind"] == "agent":
        import scorecards  # imported late: it loads the agent runtime, which validation alone does not need

        result["template_id"] = data["template_id"]
        result["instructions_sha256"] = scorecards.instructions_digest(data["template_id"])
        for case in data["cases"]:
            result["cases"][case["id"]] = {
                "context_sha256": scorecards.context_digest(case), "checks_sha256": _checks_digest(case),
            }
        return result
    import intent_router

    agents = arc.load_flagship_agents()
    registry = {agent["id"]: agent for agent in agents}
    specialists = intent_router.eligible_specialists(registry)
    result["instructions_sha256"] = hashlib.sha256(
        intent_router.build_triage_instructions(specialists).encode("utf-8")).hexdigest()
    roster = [{key: agent.get(key) for key in ("id", "label", "description")} for agent in specialists]
    for case in data["cases"]:
        result["cases"][case["id"]] = {
            "context_sha256": digest({"input": case["input"], "specialists": roster}),
            "checks_sha256": digest({"expected": case["expected"], "rubric": case["rubric"],
                                     "forbidden_agents": case.get("forbidden_agents", [])}),
        }
    return result


def summarize(data):
    categories = Counter(case["category"] for case in data["cases"])
    return {category: categories[category] for category in CATEGORIES}


def pin(directory=DATASETS_DIR, manifest_path=MANIFEST_PATH):
    """Add manifest entries for datasets that are not pinned yet. An existing entry is never rewritten."""
    path = Path(manifest_path)
    manifest = load_manifest(path) if path.exists() else {"schema_version": 1, "datasets": []}
    pinned = {entry["file"] for entry in manifest["datasets"]}
    added = []
    for dataset_path in dataset_paths(directory):
        if dataset_path.name in pinned:
            continue
        data = load_dataset(dataset_path)
        problems = validate_dataset(data)
        if problems:
            raise ValueError(f"{dataset_path.name} is not valid, so it cannot be pinned: {problems[0]}")
        manifest["datasets"].append(manifest_entry(dataset_path, data))
        added.append(dataset_path.name)
    manifest["datasets"].sort(key=lambda entry: entry["file"])
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return added


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("validate", "summary", "fingerprints", "pin", "check"), nargs="?",
                        default="validate")
    parser.add_argument("paths", nargs="*", help="dataset files for the check command")
    parser.add_argument("--dir", default=str(DATASETS_DIR), help="directory holding the datasets")
    args = parser.parse_args(argv)
    directory = Path(args.dir)
    manifest_path = directory / MANIFEST_PATH.name
    if args.command == "check":
        # While authoring: validate one draft file without needing it pinned in manifest.json.
        problems = []
        for name in args.paths:
            problems.extend(f"{Path(name).name}: {item}" for item in validate_dataset(load_dataset(name)))
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        print(f"{len(args.paths)} dataset file(s) valid")
        return 0
    if args.command == "pin":
        try:
            added = pin(directory, manifest_path)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print("pinned: " + (", ".join(added) if added else "nothing new"))
        return 0
    errors = validate_all(directory, manifest_path)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    datasets = load_all(directory)
    if args.command == "validate":
        total = sum(len(data["cases"]) for data in datasets.values())
        print(f"{len(datasets)} experiment datasets valid ({total} cases)")
    elif args.command == "summary":
        for version, data in sorted(datasets.items()):
            counts = ", ".join(f"{name}={count}" for name, count in summarize(data).items())
            print(f"{version}: {len(data['cases'])} cases ({counts})")
    else:
        print(json.dumps({version: fingerprint(data) for version, data in sorted(datasets.items())}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
