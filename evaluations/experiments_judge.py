"""Optional, metered Foundry scoring of the answers already collected by an experiment."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import foundry_evaluators as fe
from experiments_stats import run_cost
from library_runs import Stop

EVALUATOR = fe.EVALUATORS["intent_resolution"]
SCALE = "1-5"
BATCH_SIZE = fe.HARD_CAP
INPUT_TOKENS = 6_000
OUTPUT_TOKENS = 2_000


def estimate(prices, deployment, rows=None):
    if rows is None:
        return run_cost(prices, deployment, INPUT_TOKENS, 0, OUTPUT_TOKENS)
    # Give unusually large conversations more room than the fixed offline estimate.
    return sum(run_cost(prices, deployment,
                        max(INPUT_TOKENS, 3_000 + len(json.dumps(row, ensure_ascii=False).encode())),
                        0, OUTPUT_TOKENS) for row in rows)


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


def score_of(result):
    if result is None or str(result["status"] or "completed").lower() not in {"completed", "succeeded"}:
        return None
    score = result["score"]
    return score if type(score) in (int, float) and 1 <= score <= 5 else None


class FoundryJudge:
    def __init__(self, client, experiment_id, deployment, *, clock=time.monotonic, sleep=time.sleep):
        self.client, self.deployment = client, deployment
        self.clock, self.sleep = clock, sleep
        self.eval_id = self._call(
            fe.create_evaluation, client, experiment_id, deployment, [EVALUATOR], False, {})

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
            fe.run_evaluation, self.client, self.eval_id, name, [EVALUATOR], rows,
            SimpleNamespace(timeout_seconds=600, poll_seconds=10), clock=self.clock, sleep=self.sleep, report=receipt)


def _api_error_type():
    # Keep the OpenAI SDK out of offline plans and fake runs.
    from openai import APIError

    return APIError
