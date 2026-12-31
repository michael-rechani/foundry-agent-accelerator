"""Comparable list-price estimates for a pair of independently saved runs."""
from datetime import date
from functools import cache

import scoring_contract
from benchmark_core import pricing
from benchmark_core.datasets import PRICES_PATH, load_json

PRICE_FIELDS = ("retrieved_on", "currency", "unit", "region", "deployment_type")
TOKEN_FIELDS = ("input_tokens", "cached_tokens", "output_tokens")
LAB_PRICE_FILE = "The Lab's built-in price list"
LAB_RETAIL_SOURCE = "https://prices.azure.com/api/retail/prices"


def _identified(table):
    if not table or not all((table.get(key) or "").strip() for key in PRICE_FIELDS):
        return False
    try:
        day = date.fromisoformat(table["retrieved_on"])
    except ValueError:
        return False
    return (day.isoformat() == table["retrieved_on"] and table["currency"] == "USD"
            and any((table.get(key) or "").strip() for key in ("file", "source")))


def shared_price_table(tables):
    """Keep the most complete recorded table without changing the individual reports."""
    if not tables or not all(_identified(table) for table in tables):
        return None
    shared = next((table for table in tables if table.get("source")), tables[0])
    for table in tables:
        if table == shared:
            continue
        # Only the Lab's legacy built-in list omitted this known retail source.
        if (table.get("file") != LAB_PRICE_FILE or table.get("source") is not None
                or {**table, "source": LAB_RETAIL_SOURCE} != shared):
            return None
    return shared


@cache
def _prices():
    # Never open a path or URL supplied by a report.
    return load_json(PRICES_PATH)


def _reprice(result, config, rows, prices):
    if not rows or not config or result.get("safety_filter_stops"):
        return None
    unanswered = {(case["case_id"], case["repeat"]) for case in result["failed_cases"]
                  if case.get("outcome") in (scoring_contract.BLOCKED, scoring_contract.UNANSWERED)}
    model = config["model"]
    routed = pricing.is_router(model)
    if not routed and (config.get("router") or result.get("router_picks")):
        return None
    costs = []
    for key, row in rows.items():
        if key in unanswered:
            continue
        # A fixed model's summed counts suffice. A router's final pick doesn't establish which
        # model answered each tool round; require the model and token counts for every call.
        calls = row.get("usage", [] if routed else [row])
        if not calls or any(type(call.get(k)) is not int or call[k] < 0 for call in calls for k in TOKEN_FIELDS):
            return None
        if any(sum(call[k] for call in calls) != row.get(k) for k in ("input_tokens", "output_tokens")):
            return None
        cost = pricing.conversation_cost(prices, model, calls, require_reported_model="usage" in row)
        if cost is None:
            return None
        costs.append(cost)
    return round(100 * sum(costs) / len(costs), 4) if costs else None


def compare_costs(baseline, candidate, configs, case_outcomes):
    """Report original costs only for matching, identified lists; otherwise price *both* runs afresh."""
    first, second = baseline.get("price_table"), candidate.get("price_table")
    shared = shared_price_table([first, second])
    before, now = (result.get("cost_per_100_conversations_usd") for result in (baseline, candidate))
    if shared:
        # Preserve the normal unmeasured-cost rule when an estimate on a shared list is null.
        status, table, reason = "recorded", shared, None
    else:
        prices = _prices()
        before, now = (_reprice(result, configs.get(result["config_id"]), case_outcomes(result), prices)
                       for result in (baseline, candidate))
        if before is not None and now is not None:
            table = {key: prices[key] for key in PRICE_FIELDS} | {"file": PRICES_PATH.name, "source": prices["source"]}
            status, reason = "repriced", None
        else:
            status, table, before, now = "unavailable", None, None, None
            known = _identified(first) and _identified(second)
            why = "the price lists differ" if known else "a price list is missing or incomplete"
            reason = (f"Cost not compared: {why}. Repricing needs complete input, cached and output token counts "
                      "and a priced model for every answered call.")
    return {"status": status, "price_table": table, "reason": reason,
            "baseline_per_100_usd": before, "candidate_per_100_usd": now}
