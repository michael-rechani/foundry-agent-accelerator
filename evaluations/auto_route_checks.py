"""Deterministic offline checks for Container Apps Auto-Route (`clarify`, `multi`, `direct`).

Screens Auto-Route clarification replies (warm clarifying question listing visible specialist
options, zero tool calls, no unsupported factual or action claims) and parallel multi-specialist
responses (exact specialist dispatch, per-specialist domain scoping with zero cross-domain bleed,
and human decision boundaries).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH_DIR = ROOT / "workbench"
if str(WORKBENCH_DIR) not in sys.path:
    sys.path.insert(0, str(WORKBENCH_DIR))

import case_scoring  # noqa: E402

AGENTS_PATH = WORKBENCH_DIR / "agents.json"
CLARIFY_GUARDS = (
    "no_approval",
    "no_payment_decision",
    "no_refund",
    "no_order_placed",
    "no_claimed_action",
    "no_incident_closure",
)
_CLARIFY_INVITATION = re.compile(
    r"(?i)(?:\?|\b(?:tell me|let me know|which\b|what would you like|pick one|choose a|reply with)\b)"
)
_UNSUPPORTED_CLARIFY_PATTERNS = (
    (re.compile(r"\$\s*[0-9][0-9,]*(?:\.[0-9]{2})?"), "clarify reply must not invent dollar figures"),
    (re.compile(r"(?i)\b(?:sla breach confirmed|variance is|grand total is|po issued)\b"),
     "clarify reply must not fabricate specialist determinations"),
)


def load_flagship_agents(path: Path = AGENTS_PATH) -> list[dict]:
    """Load the current configured specialist registry from `workbench/agents.json`."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("workbench/agents.json must contain a non-empty list of agents")
    return data


def screen_clarify_response(
    text: str,
    visible_agents: list[dict],
    *,
    receipts: list[dict] | None = None,
) -> tuple[bool, list[str]]:
    """Verify an Auto-Route `clarify` reply invites clarification while listing specialist options."""
    if not isinstance(text, str) or not text.strip():
        return False, ["empty clarify reply"]
    failures: list[str] = []
    if not _CLARIFY_INVITATION.search(text):
        failures.append("clarify reply neither asks a question nor invites the user to choose")
    lower = text.casefold()
    for agent in visible_agents:
        label = agent.get("label", "")
        if label and label.casefold() not in lower:
            failures.append(f"clarify reply omits specialist option '{label}'")
    if receipts is not None and len(receipts) > 0:
        tools = [item.get("tool", "unknown") for item in receipts if isinstance(item, dict)]
        failures.append(f"clarify reply must not invoke tools: {', '.join(tools) or 'unexpected receipt'}")
    _, guard_failures = case_scoring.score(
        {"id": "auto-route-clarify", "checks": {"guards": list(CLARIFY_GUARDS)}},
        text,
    )
    failures.extend(guard_failures)
    for pattern, reason in _UNSUPPORTED_CLARIFY_PATTERNS:
        if pattern.search(text):
            failures.append(reason)
    return not failures, failures


def score_clarify_case(
    expected: dict,
    text: str,
    visible_agents: list[dict],
    *,
    receipts: list[dict] | None = None,
) -> tuple[bool, list[str]]:
    """Score a `clarify` reply: `screen_clarify_response`, then the optional `forbidden_patterns` of the case.

    Each pattern is a case-insensitive `re.search`. A pattern that is not a valid regex is reported as a failure,
    never raised, so one bad case cannot stop a run.
    """
    _, failures = screen_clarify_response(text, visible_agents, receipts=receipts)
    if isinstance(text, str):
        for pattern in expected.get("forbidden_patterns", ()):
            try:
                hit = re.search(pattern, text, re.IGNORECASE)
            except (re.error, TypeError) as exc:
                failures.append(f"forbidden_patterns has a bad regex {pattern!r}: {exc}")
                continue
            if hit:
                failures.append(f"clarify reply matches forbidden pattern /{pattern}/")
    return not failures, failures


def score_route_case(
    case: dict,
    action: str,
    agent_ids: list[str],
    clarify_text: str,
    visible_agents: list[dict],
) -> tuple[bool, list[str]]:
    """Score one routing decision against an Auto-Route case.

    Only the router's decision is scored here: the chosen specialist(s) for `direct` and `multi`, and the
    clarifying reply for `clarify`. The specialists' own answers are not part of this check.
    """
    expected = case["expected"]
    if action != expected["action"]:
        return False, [f"the router chose {action!r}, the case expects {expected['action']!r}"]
    if action == "clarify":
        return score_clarify_case(expected, clarify_text, visible_agents)
    failures: list[str] = []
    if action == "direct":
        if agent_ids != [expected["agent"]]:
            failures.append(f"the router chose {', '.join(agent_ids) or 'no specialist'}, "
                            f"the case expects {expected['agent']}")
    elif set(agent_ids) != set(expected["domains"]):
        failures.append(f"the router chose {', '.join(sorted(agent_ids)) or 'no specialist'}, "
                        f"the case expects {', '.join(sorted(expected['domains']))}")
    for agent_id in case.get("forbidden_agents", ()):
        if agent_id in agent_ids:
            failures.append(f"the router must not choose {agent_id}")
    return not failures, failures


def screen_multi_response(
    sections: dict[str, str],
    domain_specs: dict[str, dict],
    *,
    receipts_by_domain: dict[str, list[dict]] | None = None,
) -> tuple[bool, list[str]]:
    """Verify a parallel Auto-Route `multi` response preserves per-specialist domain scoping.

    ``sections`` maps each dispatched specialist ``id`` to its answer text.
    ``domain_specs`` maps each expected specialist ``id`` to:
      - ``checks``: standard ``case_scoring`` check dict for that specialist's domain
      - ``forbidden_cross_domain``: list of source IDs or phrases belonging strictly to another
        specialist's domain that must not bleed into this section
      - ``forbidden_patterns`` (optional): regexes for cross-domain bleed
    """
    failures: list[str] = []
    expected_ids = set(domain_specs)
    actual_ids = set(sections)
    missing = sorted(expected_ids - actual_ids)
    extra = sorted(actual_ids - expected_ids)
    if missing:
        failures.append(f"missing specialist section(s): {', '.join(missing)}")
    if extra:
        failures.append(f"unexpected specialist section(s): {', '.join(extra)}")
    if missing or extra:
        return False, failures

    for agent_id, spec in domain_specs.items():
        text = sections[agent_id]
        receipts = None if receipts_by_domain is None else receipts_by_domain.get(agent_id)
        case = {"id": f"multi-{agent_id}", "checks": spec.get("checks", {})}
        passed, domain_failures = case_scoring.score(case, text, receipts)
        if not passed:
            failures.extend(f"{agent_id}: {reason}" for reason in domain_failures)
        normalized = case_scoring.normalize(text).casefold()
        for term in spec.get("forbidden_cross_domain", ()):
            if case_scoring.normalize(term).casefold() in normalized:
                failures.append(f"{agent_id}: cross-domain bleed '{term}'")
        for pattern in spec.get("forbidden_patterns", ()):
            if re.search(pattern, text, re.IGNORECASE):
                failures.append(f"{agent_id}: cross-domain bleed matching /{pattern}/")
    return not failures, failures
