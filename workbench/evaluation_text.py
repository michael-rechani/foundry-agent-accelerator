"""Question and answer text a run's owner chose to keep, held in this process's memory only (issue #936).

Off unless a Lab admin sets WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED=true, which needs Microsoft Entra
sign-in, and then kept only for a run whose signed-in owner asks for it. The text is never written to disk, Cosmos DB,
a report, an export, telemetry or a log. Only the owner can read or delete it, and it is dropped after
WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS (at most 24), when its run is pruned, or when this process stops. A Lab with
more than one replica serves it only from the replica that ran the check.
"""
from __future__ import annotations

import asyncio
import datetime
import time
from dataclasses import dataclass, field

DEFAULT_TTL_HOURS = 24
MAX_TTL_HOURS = 24
# Enough for a long answer while bounding memory: a run asks at most 50 questions.
MAX_CHARACTERS = 20_000
MAX_RUNS = 50


def parse_ttl_hours(raw, name):
    if raw is None or not raw.strip():
        return DEFAULT_TTL_HOURS
    raw = raw.strip()
    value = int(raw) if raw.isdigit() and len(raw) <= 2 else None
    validate_ttl_hours(value, name)
    return value


def validate_ttl_hours(value, name):
    if type(value) is not int or not 1 <= value <= MAX_TTL_HOURS:
        raise ValueError(f"{name} must be a whole number of hours from 1 to {MAX_TTL_HOURS}")


def clip(text):
    return text[:MAX_CHARACTERS] if isinstance(text, str) else None


@dataclass
class Kept:
    owner: str
    expires: float
    cases: dict = field(default_factory=dict)


class KeptText:
    def __init__(self, ttl_hours, clock=time.time):
        self.ttl_seconds = ttl_hours * 3600
        self.clock = clock
        self.runs: dict[str, Kept] = {}
        self.timer: asyncio.TimerHandle | None = None

    def schedule(self):
        """Arm one timer for the earliest expiry, so text leaves memory on time even when nobody reads it."""
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if not self.runs:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        earliest = min(kept.expires for kept in self.runs.values())
        self.timer = loop.call_later(max(0.0, earliest - self.clock()), self.expire)

    def expire(self):
        self.timer = None
        self.purge()
        self.schedule()

    def close(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        self.runs.clear()

    def purge(self):
        now = self.clock()
        for run_id in [run_id for run_id, kept in self.runs.items() if kept.expires <= now]:
            del self.runs[run_id]

    def open(self, run_id, owner):
        self.purge()
        while len(self.runs) >= MAX_RUNS:
            self.runs.pop(min(self.runs, key=lambda key: self.runs[key].expires))
        self.runs[run_id] = Kept(owner, self.clock() + self.ttl_seconds)
        self.schedule()

    def add(self, run_id, index, case_id, question, answer, repeat=1):
        kept = self.runs.get(run_id)
        if kept is not None and kept.expires > self.clock():
            kept.cases[index] = {"index": index, "caseId": case_id, "repeat": repeat, "question": clip(question),
                                 "answer": clip(answer)}

    def read(self, run_id, owner):
        """The owner's kept text for a run, or None when there is none, it expired, or the caller isn't the owner."""
        self.purge()
        kept = self.runs.get(run_id)
        if kept is None or kept.owner != owner:
            return None
        expires = datetime.datetime.fromtimestamp(kept.expires, datetime.timezone.utc).isoformat(timespec="seconds")
        return {"runId": run_id, "expiresAt": expires, "cases": [kept.cases[index] for index in sorted(kept.cases)]}

    def delete(self, run_id, owner):
        self.purge()
        kept = self.runs.get(run_id)
        if kept is None or kept.owner != owner:
            return False
        del self.runs[run_id]
        self.schedule()
        return True

    def drop(self, run_id):
        if self.runs.pop(run_id, None) is not None:
            self.schedule()
