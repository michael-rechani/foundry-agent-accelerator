"""The one run loop the Lab and the experiment runner share.

`run_cases` asks every case once per repeat, in order: repeat 1 of every case, then repeat 2, and so on. It skips
attempts that already finished, so a resumed run picks up where it stopped. Each question goes to the caller's `ask`,
the target adapter for one case and repeat.

- A reply is scored by the caller's `score`.
- A failure is classified by `targets.classify_failure`, so a timeout, a blocked request or an empty reply counts
  the same way in the Lab and the CLI.
- A busy model is retried as the `Policy` allows, then stops the run.

The `Policy` holds each caller's own rules: cost caps, daily budgets, checkpoints and logging. Before and after each
question it can stop the run, and it can end the run on an exception without scoring that question.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from benchmark_core.targets import Failure, classify_failure


@dataclass
class Attempt:
    """One case asked once. `reply` is set when the target answered; `failure` and `error` when it did not."""
    case: dict
    repeat: int
    reply: Any = None
    failure: Failure | None = None
    error: BaseException | None = None
    # What the caller's `score` made of this attempt (the Lab's Outcome, the CLI's Run).
    scored: Any = None
    # How many times the question was sent again after `Policy.retry_after` asked to wait (see `Policy.retried`).
    retries: int = 0

    @property
    def answered(self):
        return self.failure is None


@dataclass
class LoopResult:
    attempts: list = field(default_factory=list)
    # Why the loop stopped before the last case, or None when it asked every case.
    stop_reason: str | None = None
    # Retries sent for a question the run stopped on before it got an attempt (see `Policy.stopped_retries`).
    stopped_retries: int = 0


class Policy:
    """A caller's rules for one run. The defaults never stop the run and retry nothing."""

    # Exceptions that end the run at once, unscored, and propagate to the caller.
    passes: tuple = ()
    # Exceptions that are a failed question; anything else propagates.
    classifies: tuple = (Exception,)
    busy_retries = 0
    # Retries sent for a question that ended the run without an attempt: the model stayed busy, or the run was
    # cancelled while waiting to retry. They are real calls to the target, so reliability counts them, but they have no
    # attempt and are never in a pass rate.
    stopped_retries = 0
    # A test for a content-filter rejection, or None for `classify_failure`'s own.
    blocked = None

    def before(self, case, repeat):
        """A stop reason to end the run before this question is asked, or None to ask it."""
        return None

    def after(self, attempt):
        """A stop reason to end the run after this question, or None to go on."""
        return None

    async def checkpoint(self):
        """Persist the work completed so far before another question is asked."""

    def stop_for(self, problem):
        """A stop reason to end the run on `problem` without scoring the question, or None to classify it."""
        return None

    def retry_after(self, problem):
        """Seconds to wait before asking again when `problem` means the model is busy, or None when it doesn't."""
        return None

    def retried(self, problem):
        """True when waiting on `problem` counts as a retry of the target. A caller's own pacing (nothing was sent)
        returns False, so the retry rate measures the target, not the caller."""
        return True

    def busy(self, problem):
        """The stop reason when the model stays busy (HTTP 429, or retries used up)."""
        return "busy"

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


async def run_cases(cases, ask, score, *, policy=None, repeats=1, finished=frozenset()):
    """Ask every case `repeats` times, skipping the (case id, repeat) pairs in `finished`. Returns a `LoopResult`."""
    policy = policy or Policy()
    result = LoopResult()
    for repeat in range(1, repeats + 1):
        for case in cases:
            if (case["id"], repeat) in finished:
                continue
            attempt, reason = await run_one(case, repeat, ask, score, policy=policy)
            if attempt is not None:
                result.attempts.append(attempt)
            if reason:
                result.stop_reason = reason
                result.stopped_retries = policy.stopped_retries
                return result
    result.stopped_retries = policy.stopped_retries
    return result


async def run_one(case, repeat, ask, score, *, policy=None):
    """Ask one case once, with the same retries, classification and policy hooks as `run_cases`.

    Returns (the scored Attempt or None, a stop reason or None). The CLI uses it to interleave configs per case.
    """
    policy = policy or Policy()
    reason = policy.before(case, repeat)
    if reason:
        return None, reason
    attempt, reason = await _ask(case, repeat, ask, policy)
    if attempt is None:
        return None, reason
    attempt.scored = score(attempt)
    reason = policy.after(attempt)
    await policy.checkpoint()
    return attempt, reason


async def _ask(case, repeat, ask, policy):
    """(Attempt, None) for a question that answered or failed, or (None, stop reason) when the run must stop.

    Retries sent for a question that ends without an attempt (a stop, or any exception, cancellation included) are
    added to `policy.stopped_retries`, so reliability still counts them.
    """
    retries = 0
    try:
        for retry in range(policy.busy_retries + 1):
            try:
                return Attempt(case, repeat, reply=await ask(case, repeat), retries=retries), None
            except policy.passes:
                raise
            except policy.classifies as problem:
                reason = policy.stop_for(problem)
                if reason:
                    policy.stopped_retries += retries
                    return None, reason
                wait = policy.retry_after(problem)
                if wait is not None:
                    if retry == policy.busy_retries:
                        policy.stopped_retries += retries
                        return None, policy.busy(problem)
                    await policy.sleep(wait)
                    retries += bool(policy.retried(problem))
                    continue
                failure = (classify_failure(problem) if policy.blocked is None
                           else classify_failure(problem, is_blocked=policy.blocked))
                if failure is None:
                    policy.stopped_retries += retries
                    return None, policy.busy(problem)
                return Attempt(case, repeat, failure=failure, error=problem, retries=retries), None
    except BaseException:
        policy.stopped_retries += retries
        raise
    raise AssertionError("unreachable")  # pragma: no cover
