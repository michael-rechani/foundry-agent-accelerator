"""What a benchmark target returns for one question, and what a question that got no answer counts as.

A target is anything the benchmark can ask a question: a library template run on the Lab's runtime, an agent made
in the Lab, a Foundry agent version, an imported blueprint run on its instructions only, or a customer endpoint. The
Lab and the experiment runner reach targets differently (the Lab through its chat runtime and gateway, the runner
through the Responses API), but both hand each question to a `Target` and turn each failure into an outcome with
`classify_failure`, so a timeout, a blocked request or an empty reply counts the same way in both.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, TypedDict

import scoring_contract

# Fixed phrases for a question with no scorable answer. Reports and logs hold only these, never the reply.
BLOCKED_REASON = "blocked by the platform content filter; the agent did not answer"
TIMEOUT_REASON = "the agent did not answer in time"
INCOMPLETE_REASON = "the agent gave no complete answer"
UNREACHABLE_REASON = "the agent could not be reached"
EMPTY_ANSWER_REASON = "the answer was empty"
TOO_LARGE_REASON = "the answer was too large to check"
# Reply codes that mean the agent finished but gave nothing to check: not answered, so not passed.
UNANSWERED_CODES = {"empty_response": EMPTY_ANSWER_REASON, "response_too_large": TOO_LARGE_REASON}
NOT_PASSED = frozenset(scoring_contract.OUTCOMES) - {scoring_contract.PASSED}


class Reply(TypedDict, total=False):
    """One answered question. `usage` holds one usage record per model call."""
    text: str
    receipts: list
    elapsed_s: float
    usage: list
    deployment: str | None
    # A fixed phrase when the target replied but gave no answer to check (for example an empty reply).
    no_answer: str
    output_limited: bool


class Target(Protocol):
    """Asks one question. Returns a `Reply`, or raises: `classify_failure` says what the failure counts as."""

    async def __call__(self, agent: dict, prompt: str) -> Reply: ...


class TurnFailed(Exception):
    """A question that ended without an answer.

    The first argument is a code. A subclass can set `outcome` (one of scoring_contract's not-passed outcomes) and
    `plain_reason` (a fixed phrase) to say exactly what happened.
    """


@dataclass(frozen=True)
class Failure:
    outcome: str
    reason: str


def _is_blocked(problem):
    from safety_errors import ContentFilterBlocked

    return isinstance(problem, ContentFilterBlocked)


def classify_failure(problem, *, is_blocked=_is_blocked):
    """The outcome and fixed reason of a question that raised `problem`, or None when the model was busy (HTTP 429).

    A content-filter rejection is blocked. An exception that names its own `outcome` keeps it. A timeout, an
    incomplete reply and an unreachable target are infrastructure errors; an empty or oversized reply is unanswered.
    """
    if is_blocked(problem):
        return Failure(scoring_contract.BLOCKED, BLOCKED_REASON)
    if getattr(problem, "status_code", None) == 429:
        return None
    named = getattr(problem, "outcome", None)
    code = problem.args[0] if isinstance(problem, TurnFailed) and problem.args else None
    if isinstance(problem, TimeoutError):
        found = Failure(scoring_contract.ERROR_TIMEOUT, TIMEOUT_REASON)
    elif named is None and code in UNANSWERED_CODES:
        found = Failure(scoring_contract.UNANSWERED, UNANSWERED_CODES[code])
    elif isinstance(problem, TurnFailed):
        found = Failure(scoring_contract.ERROR_INCOMPLETE, INCOMPLETE_REASON)
    else:
        found = Failure(scoring_contract.ERROR_UNREACHABLE, UNREACHABLE_REASON)
    if named in NOT_PASSED:
        found = Failure(named, found.reason)
    plain = getattr(problem, "plain_reason", None)
    if isinstance(plain, str):
        found = Failure(found.outcome, plain)
    return found


def response_text(response, output):
    """Return response.output_text, or assemble text parts from message output items when blank."""
    text = getattr(response, "output_text", None) if response is not None else None
    if isinstance(text, str) and text.strip():
        return text
    if isinstance(output, list):
        parts = []
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for content in item.get("content") or ():
                if (
                    isinstance(content, dict)
                    and content.get("type") in {"output_text", "text"}
                    and isinstance(content.get("text"), str)
                    and content["text"]
                ):
                    parts.append(content["text"])
        if parts:
            return "".join(parts)
    return text if isinstance(text, str) else ""
