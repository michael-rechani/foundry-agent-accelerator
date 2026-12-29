"""List-price cost of model calls, from the one price file (datasets.PRICES_PATH).

`token_cost` is strict: it raises for a model with no price or cached tokens above the input. `call_cost` and
`conversation_cost` are for measurements: anything that can't be priced is None, never 0. That includes a call with no
cached-token count: cached input is billed at a different rate, so taking the count as 0 would make a number up.
Every cost here is an estimate at list prices, never a billed amount.
"""
from __future__ import annotations

import json
import re
import statistics
from decimal import ROUND_CEILING, Decimal

# A model name's date or version suffix, which the price list leaves out: -2026-09-29 or -0613.
DATE_SUFFIX = re.compile(r"-(?:20\d{2}-\d{2}-\d{2}|\d{4})$")
# The size of one model call in an estimate.
CALL_INPUT_TOKENS = 3_000
CALL_OUTPUT_TOKENS = 500


def is_router(name):
    return isinstance(name, str) and name.lower().startswith("model-router")


def find_rate(models, name):
    """The price entry for a model name, ignoring case and a date suffix, or None when it isn't priced."""
    if not isinstance(name, str):
        return None
    if name in models:
        return models[name]
    lowered = {key.lower(): value for key, value in models.items()}
    candidate = name.strip().lower()
    return lowered.get(candidate) or lowered.get(DATE_SUFFIX.sub("", candidate))


def rate_for(prices, model):
    """The price entry for a model, or KeyError."""
    rate = find_rate(prices["models"], model)
    if rate is None:
        raise KeyError(model)
    return rate


def rate_cost(rate, input_tokens, cached_tokens, output_tokens, *, model=None):
    uncached = input_tokens - cached_tokens
    if uncached < 0:
        raise ValueError(f"{model or 'model'}: cached tokens exceed input tokens")
    cached_rate = rate["input"] if rate.get("cached_input") is None else rate["cached_input"]
    return (uncached * rate["input"] + cached_tokens * cached_rate + output_tokens * rate["output"]) / 1_000_000


def token_cost(prices, model, input_tokens, cached_tokens, output_tokens):
    """US dollars at list price. KeyError when the model has no price, ValueError when cached > input."""
    return rate_cost(rate_for(prices, model), input_tokens, cached_tokens, output_tokens, model=model)


def routing_fee_per_million(prices):
    fee = (prices.get("routing_fee") or {}).get("per_million_input_tokens_usd")
    return fee if isinstance(fee, (int, float)) and not isinstance(fee, bool) else None


def is_priced(prices, model):
    return find_rate(prices["models"], model) is not None


def call_cost(prices, model, input_tokens, cached_tokens, output_tokens, *, routed=False):
    """US dollars for one model call at list prices, or None when it can't be priced.

    `model` is the model that answered. A call through model-router also pays the router's fee on its input tokens,
    so the cost is unknown when the price list has no fee.
    """
    if model is None or input_tokens is None or cached_tokens is None or output_tokens is None:
        return None
    rate = find_rate(prices["models"], model)
    if rate is None:
        return None
    try:
        cost = rate_cost(rate, input_tokens, cached_tokens, output_tokens, model=model)
    except ValueError:
        return None
    if routed:
        fee = routing_fee_per_million(prices)
        if fee is None:
            return None
        cost += input_tokens * fee / 1_000_000
    return cost


def conversation_cost(prices, deployment, records, *, require_reported_model=False):
    """The list-price cost of one conversation's calls, or None when any call can't be priced.

    Each record is a usage record ({input_tokens, cached_tokens, output_tokens, reported_model}). A call is priced at
    the model it reported, or at the deployment when it reported none, unless the deployment is a router or the
    caller requires the reported model.
    """
    if not records:
        return None
    routed = is_router(deployment)
    fallback = None if require_reported_model or routed else deployment
    total = 0.0
    for record in records:
        counts = [record.get(key) for key in ("input_tokens", "cached_tokens", "output_tokens")]
        if any(not isinstance(count, int) or isinstance(count, bool) for count in counts):
            return None
        input_tokens, cached, output_tokens = counts
        cost = call_cost(prices, record.get("reported_model") or fallback, input_tokens, cached, output_tokens,
                         routed=routed)
        if cost is None:
            return None
        total += cost
    return total


def _is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# Said wherever a routed call that named no model is counted at its ceiling.
CEILING_ASSUMPTION = ("A routing deployment's own model list can't be read here, so a routed call that named no model "
                      "is counted at the dearest model in the price list, plus the router fee.")
# Said instead when the deployment's own model list was configured (WORKBENCH_ROUTER_MODELS).
LISTED_CEILING = ("A routed call that named no model is counted at the dearest model its routing deployment may "
                  "route to, as configured for this Lab from the deployment's verified model list, plus the router fee.")


def ceiling_note(candidates):
    """Which assumption bounded a routed call that named no model."""
    return LISTED_CEILING if candidates else CEILING_ASSUMPTION


def round_up(value, places):
    """`value` rounded up to `places` decimals, for showing or saving an upper bound: rounding one to the nearest
    could say less than a run can have cost. The cap's own arithmetic stays unrounded."""
    return float(Decimal(repr(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_CEILING))


ROUTER_MODELS_ENV = "WORKBENCH_ROUTER_MODELS"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def parse_router_models(raw):
    """WORKBENCH_ROUTER_MODELS: a JSON object mapping each router deployment to the model names it may route to
    (Terraform's verified model_router_models). Unset or blank is {}, so every router falls back to
    CEILING_ASSUMPTION. Anything malformed raises ValueError rather than being read as a narrower list."""
    if raw is None or not raw.strip():
        return {}
    message = f"{ROUTER_MODELS_ENV} must be a JSON object mapping deployment names to nonempty lists of model names"
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as problem:
        raise ValueError(message) from problem
    if not isinstance(value, dict):
        raise ValueError(message)
    result = {}
    for deployment, models in value.items():
        if (not _NAME.fullmatch(deployment) or not isinstance(models, list) or not models
                or not all(isinstance(model, str) and _NAME.fullmatch(model) for model in models)
                or len(set(models)) != len(models)):
            raise ValueError(message)
        result[deployment] = tuple(models)
    return result


def router_models_for(router_models, deployment):
    """The configured models `deployment` may route to, as ceiling candidates, or None when it isn't listed."""
    models = (router_models or {}).get(deployment) if deployment else None
    return list(models) if models else None


def ceiling_models(prices, candidates=None):
    """The models a routed call that named no model is bounded at: `candidates` when the set is known (a pinned model
    or a declared model list), else every model in the price list (CEILING_ASSUMPTION). The price list has no flag
    for which models a router may serve, and a deployment can be given any of them, so none is left out."""
    if candidates:
        return list(candidates)
    return sorted(name for name in prices["models"] if not is_router(name))


def call_cost_at_most(prices, deployment, record, *, require_reported_model=False, candidates=None):
    """The most one call can have cost from its reported token counts, or None when even that can't be bounded.

    The exact cost when `conversation_cost` can price it. Otherwise, with both token counts reported, all input is
    priced as uncached (cached input is never dearer). A call through model-router that names no model is priced at
    the dearest of `ceiling_models(prices, candidates)`, plus the router fee. A call that names a model with no
    price has no bound.
    """
    exact = conversation_cost(prices, deployment, [record], require_reported_model=require_reported_model)
    if exact is not None:
        return exact
    input_tokens, output_tokens = record.get("input_tokens"), record.get("output_tokens")
    if not _is_count(input_tokens) or not _is_count(output_tokens):
        return None
    routed = is_router(deployment)
    reported = record.get("reported_model")
    if isinstance(reported, str) and reported and not is_router(reported):
        models = [reported]
    elif routed:
        models = ceiling_models(prices, candidates)
    else:
        models = [] if require_reported_model or deployment is None else [deployment]
    costs = [call_cost(prices, model, input_tokens, 0, output_tokens, routed=routed) for model in models]
    return max(costs) if costs and None not in costs else None


def cost_at_most(prices, deployment, records, *, require_reported_model=False, candidates=None):
    """`call_cost_at_most` summed over one conversation's calls, or None when any call can't be bounded."""
    if not records:
        return None
    bounds = [call_cost_at_most(prices, deployment, record, require_reported_model=require_reported_model,
                                candidates=candidates)
              for record in records]
    return None if None in bounds else sum(bounds)


def router_candidates(prices):
    """The models model-router picks from by default, for an estimate."""
    return sorted(name for name, entry in prices["models"].items() if entry.get("routed_by_default"))


def estimate(prices, deployment, turns, *, likely_calls_per_turn=1, max_calls_per_turn=1,
             output_tokens=CALL_OUTPUT_TOKENS, candidates=None):
    """Calls and a dollar range, with an unrounded upper bound for budget decisions.

    For a router, the likely figure averages the models it may pick (`candidates`, else its defaults), but the upper bound uses the same
    models a routed call's ceiling does (`ceiling_models(prices, candidates)`), so a call the cap admits on this
    reservation can never be counted dearer afterwards.
    """
    likely_calls, most_calls = turns * likely_calls_per_turn, turns * max_calls_per_turn
    routed = is_router(deployment)

    def costs(models):
        found = [call_cost(prices, model, CALL_INPUT_TOKENS, 0, output_tokens, routed=routed) for model in models]
        return [cost for cost in found if cost is not None]

    likely = costs((candidates or router_candidates(prices)) if routed else [deployment])
    if routed:
        bounded = [call_cost(prices, model, CALL_INPUT_TOKENS, 0, output_tokens, routed=True)
                   for model in ceiling_models(prices, candidates)]
        # A listed model with no price leaves the router with no upper bound, as call_cost_at_most has none.
        most = [] if None in bounded else bounded
    else:
        most = likely
    result = {"calls": likely_calls, "callsAtMost": most_calls, "usdLikely": None, "usdAtMost": None}
    if likely:
        result["usdLikely"] = round(statistics.mean(likely) * likely_calls, 4)
    if most:
        result["usdAtMost"] = (max(most) * max_calls_per_turn) * turns
    return result
