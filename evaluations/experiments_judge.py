"""Optional, metered Foundry scoring of the answers already collected by an experiment."""
from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass
from types import SimpleNamespace

import foundry_evaluators as fe
from experiments_stats import run_cost
from library_runs import Stop
from verdict_rules import rounded

SCALE = "1-5"
BINARY_SCALE = "pass/fail"
BATCH_SIZE = fe.HARD_CAP
INPUT_TOKENS = 6_000
OUTPUT_TOKENS = 2_000
MEASURED, INCOMPLETE, UNAVAILABLE = "measured", "incomplete", "unavailable"
# What an experiment captures for each answer: the conversation text only. Retrieved context and tool calls are not
# captured yet (#905), so evaluators that need them are reported as unavailable and never sent.
CAPTURED = frozenset({"conversation"})


@dataclass(frozen=True)
class ScoredEvaluator:
    """One Foundry built-in evaluator an experiment can add as its own column. It never sets pass/fail."""
    key: str
    label: str
    service_name: str
    scale: str
    needs: str = "conversation"
    needs_tools: bool = False

    def unavailable_reason(self):
        if self.needs in CAPTURED:
            return None
        return {"context": "needs the retrieved context, which experiments don't capture",
                "tool_calls": "needs the agent's tool calls, which experiments don't capture"}[self.needs]


CATALOG = {evaluator.key: evaluator for evaluator in (
    ScoredEvaluator("intent_resolution", "Intent Resolution", "builtin.intent_resolution", SCALE),
    ScoredEvaluator("task_adherence", "Task Adherence", "builtin.task_adherence", BINARY_SCALE),
    ScoredEvaluator("relevance", "Relevance", "builtin.relevance", SCALE),
    ScoredEvaluator("coherence", "Coherence", "builtin.coherence", SCALE),
    ScoredEvaluator("groundedness", "Groundedness", "builtin.groundedness", SCALE, needs="context"),
    ScoredEvaluator("tool_call_accuracy", "Tool Call Accuracy", "builtin.tool_call_accuracy", SCALE,
                    needs="tool_calls", needs_tools=True),
)}
DEFAULT_EVALUATORS = ("intent_resolution",)
EVALUATOR = CATALOG["intent_resolution"]


def chosen(judge):
    """The evaluators an experiment's judge entry asks for, in catalog order."""
    names = set((judge or {}).get("evaluators") or DEFAULT_EVALUATORS)
    return [evaluator for key, evaluator in CATALOG.items() if key in names]


def runnable(judge):
    """The chosen evaluators that have the evidence they need; only these are sent to Foundry."""
    return [evaluator for evaluator in chosen(judge) if evaluator.unavailable_reason() is None]


def problems(judge):
    names = judge.get("evaluators", list(DEFAULT_EVALUATORS))
    if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
        return ["judge.evaluators must be a non-empty list of evaluator names"]
    found = []
    if unknown := sorted(set(names) - set(CATALOG)):
        found.append(f"judge.evaluators: unknown {', '.join(unknown)}; choose from {', '.join(CATALOG)}")
    if len(set(names)) != len(names):
        found.append("judge.evaluators lists an evaluator more than once")
    if not found and not runnable(judge):
        found.append("judge.evaluators: none of the chosen evaluators has the evidence it needs, so nothing would be scored")
    return found


def estimate(prices, deployment, rows=None, evaluators=1):
    """Worst-case judge cost: each evaluator reads every row once."""
    if rows is None:
        each = run_cost(prices, deployment, INPUT_TOKENS, 0, OUTPUT_TOKENS)
        return None if each is None else each * evaluators
    # Give unusually large conversations more room than the fixed offline estimate.
    costs = [run_cost(prices, deployment, max(INPUT_TOKENS, 3_000 + len(json.dumps(row, ensure_ascii=False).encode())),
                      0, OUTPUT_TOKENS) for row in rows]
    return None if None in costs else sum(costs) * evaluators


def evaluation_row(case_id, repeat, prompt, row):
    """Judge the final answer in context. Do not rerun the agent or add test expectations to the query."""
    turns = row.get("turns") or [{"input": prompt, "text": row["text"]}]
    query = []
    for turn in turns:
        query.extend(({"role": "user", "content": turn["input"]},
                      {"role": "assistant", "content": turn["text"]}))
    return {"item": {"case_id": f"{repeat}:{case_id}", "query": query[:-1], "response": query[-1]["content"]}}


def usage_cost(prices, deployment, usage):
    if not usage:
        return None
    total = 0.0
    for entry in usage:
        prompt, completion, cached = (entry.get(key) for key in ("prompt_tokens", "completion_tokens", "cached_tokens"))
        cached = 0 if cached is None else cached
        if not all(type(n) is int and n >= 0 for n in (prompt, completion, cached)) or cached > prompt:
            return None
        cost = run_cost(prices, deployment, prompt, cached, completion)
        if cost is None:
            return None
        total += cost
    return total if total > 0 else None


def score_of(result, evaluator=EVALUATOR):
    """One evaluator's score for one answer, or None when Foundry errored or returned something off its scale.
    A pass/fail evaluator scores 1 for pass and 0 for fail, so its mean is the share that passed."""
    if result is None or str(result.get("status") or "completed").lower() not in {"completed", "succeeded"}:
        return None
    if evaluator.scale == BINARY_SCALE:
        passed = result.get("passed")
        return float(passed) if isinstance(passed, bool) else None
    score = result.get("score")
    return score if type(score) in (int, float) and 1 <= score <= 5 else None


def rollup(judge, attempts, sent, *, complete):
    """`evaluator_scores` for one config's result: one entry per chosen evaluator, with its source.

    `sent` is how many answers went to Foundry. A mean is shown only when every sent answer has a score; otherwise
    the column is incomplete. Evaluators without the evidence they need are unavailable and were never sent.
    """
    deployment = judge["deployment"]
    entries = {}
    for evaluator in chosen(judge):
        entry = {"label": evaluator.label, "source": f"Foundry {evaluator.service_name}",
                 "judge_deployment": deployment, "scale": evaluator.scale,
                 "mean": None, "stdev": None, "scored": 0, "sent": 0}
        reason = evaluator.unavailable_reason()
        if reason is not None:
            entries[evaluator.key] = {**entry, "status": UNAVAILABLE, "reason": f"{evaluator.label} {reason}."}
            continue
        scores = [a.evaluator_scores[evaluator.key] for a in attempts
                  if a.evaluator_scores and a.evaluator_scores.get(evaluator.key) is not None]
        entry.update(scored=len(scores), sent=sent)
        if complete and sent and len(scores) == sent:
            entry.update(status=MEASURED, mean=rounded(statistics.fmean(scores), 2),
                         stdev=rounded(statistics.stdev(scores), 2) if len(scores) > 1 else None)
        else:
            entry.update(status=INCOMPLETE,
                         reason=f"Foundry scored {len(scores)} of {sent} submitted answers, so no mean is shown.")
        entries[evaluator.key] = entry
    return entries


class FoundryJudge:
    def __init__(self, client, experiment_id, deployment, evaluators=None, *, clock=time.monotonic, sleep=time.sleep):
        self.client, self.deployment = client, deployment
        self.evaluators = list(evaluators or [EVALUATOR])
        self.clock, self.sleep = clock, sleep
        self.eval_id = self._call(
            fe.create_evaluation, client, experiment_id, deployment, self.evaluators, False, {})

    @staticmethod
    def _call(operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except Stop:
            raise
        except OSError as error:
            raise Stop(f"Foundry judge request failed ({type(error).__name__}).") from error
        except _api_error_type() as error:
            status = getattr(error, "status_code", None)
            raise Stop(f"Foundry judge request failed ({f'HTTP {status}' if status else type(error).__name__}).") from error

    def score(self, name, rows, receipt):
        return self._call(
            fe.run_evaluation, self.client, self.eval_id, name, self.evaluators, rows,
            SimpleNamespace(timeout_seconds=600, poll_seconds=10), clock=self.clock, sleep=self.sleep, report=receipt)


def _api_error_type():
    # Keep the OpenAI SDK out of offline plans and fake runs.
    from openai import APIError

    return APIError
