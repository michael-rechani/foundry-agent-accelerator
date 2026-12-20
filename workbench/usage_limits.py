"""Daily model-turn budgets and the owner's pause switch.

The counts live in this process's memory, per replica. They reset at 00:00 UTC and when the process restarts.
With more than one replica each one counts on its own, so the real cap is replicas x limit.
"""

import math
import threading
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

DEFAULT_TURNS_PER_CALLER_PER_DAY = 200
DEFAULT_TURNS_PER_LAB_PER_DAY = 1000
MAX_TURNS_PER_DAY = 1_000_000
# With sign-in on, callers are signed-in users, so this is far above any real Lab. It only bounds memory.
MAX_TRACKED_CALLERS = 5000
ANONYMOUS_CALLER = "anonymous"
OVERFLOW_CALLER = "overflow"

PAUSED_CODE = "lab_paused"
CALLER_LIMIT_CODE = "daily_limit_caller"
LAB_LIMIT_CODE = "daily_limit_lab"


def parse_daily_limit(raw, name, default):
    """Read a daily limit from the environment. Unset or blank is `default`; 0 is unlimited."""
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as problem:
        raise ValueError(f"{name} must be a whole number from 0 to {MAX_TURNS_PER_DAY}") from problem
    validate_daily_limit(value, name)
    return value


def validate_daily_limit(value, name):
    if type(value) is not int or not 0 <= value <= MAX_TURNS_PER_DAY:
        raise ValueError(f"{name} must be a whole number from 0 to {MAX_TURNS_PER_DAY} (0 means unlimited)")


def caller_key(entra_auth, request):
    """Who a turn counts against: the signed-in user's Entra object id, else one shared anonymous bucket.

    Only a sign-in the Lab itself verified is used. Without Entra sign-in no request header is read, so a caller
    cannot pick or change their own bucket.
    """
    principal = entra_auth.authenticated_principal(request)
    return f"entra:{principal.principal_id.lower()}" if principal is not None else ANONYMOUS_CALLER


@dataclass(frozen=True)
class Charge:
    """One counted turn, kept so it can be given back if no model call was made."""

    day: object
    caller: str


@dataclass(frozen=True)
class Denial:
    """A turn the budget refuses: which limit was hit and how long until it resets."""

    code: str
    retry_after: int


class UsageLimits:
    def __init__(self, per_caller, per_lab, *, clock=None):
        self.per_caller, self.per_lab = per_caller, per_lab
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._day = None
        self._lab_count = 0
        self._callers = {}

    def _roll(self, now):
        if self._day != now.date():
            self._day, self._lab_count, self._callers = now.date(), 0, {}

    def _bucket(self, caller):
        if caller not in self._callers and len(self._callers) >= MAX_TRACKED_CALLERS:
            return OVERFLOW_CALLER
        return caller

    def _denial(self, now, caller):
        if self.per_lab and self._lab_count >= self.per_lab:
            code = LAB_LIMIT_CODE
        elif self.per_caller and self._callers.get(self._bucket(caller), 0) >= self.per_caller:
            code = CALLER_LIMIT_CODE
        else:
            return None
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=timezone.utc)
        return Denial(code, max(1, math.ceil((midnight - now).total_seconds())))

    def _now(self):
        return self._clock().astimezone(timezone.utc)

    def check(self, caller):
        """Return a Denial if this caller's next turn would be refused, without counting anything."""
        now = self._now()
        with self._lock:
            self._roll(now)
            return self._denial(now, caller)

    def remaining(self, caller):
        """Turns this caller may still take today (the lower of the caller's and the Lab's), or None when both are unlimited."""
        now = self._now()
        with self._lock:
            self._roll(now)
            left = []
            if self.per_lab:
                left.append(self.per_lab - self._lab_count)
            if self.per_caller:
                left.append(self.per_caller - self._callers.get(self._bucket(caller), 0))
            return max(0, min(left)) if left else None

    def try_charge(self, caller):
        """Count one turn for the caller and the Lab together, or return a Denial and count nothing."""
        now = self._now()
        with self._lock:
            self._roll(now)
            denial = self._denial(now, caller)
            if denial is not None:
                return denial
            bucket = self._bucket(caller)
            self._callers[bucket] = self._callers.get(bucket, 0) + 1
            self._lab_count += 1
            return Charge(self._day, bucket)

    def refund(self, charge):
        """Give back a turn that made no model call. Does nothing once the day has rolled over."""
        with self._lock:
            if charge.day != self._day:
                return
            if self._callers.get(charge.caller, 0) > 0:
                self._callers[charge.caller] -= 1
                self._lab_count = max(0, self._lab_count - 1)
