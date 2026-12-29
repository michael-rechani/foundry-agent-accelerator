"""What evidence a benchmark target can produce, decided before anything runs.

Each item is `available`, `estimated`, `unavailable` or `notApplicable`, with a plain reason and, where the person
can act, a next step. A target that cannot run carries a `blocker` instead of evidence, so the page never promises
results it cannot produce. Pure functions: no Azure calls, no prompts or replies.
"""

AVAILABLE, ESTIMATED, UNAVAILABLE, NOT_APPLICABLE = "available", "estimated", "unavailable", "notApplicable"


def _item(item_id, label, status, detail, next_step=""):
    return {"id": item_id, "label": label, "status": status, "detail": detail, "next": next_step}


def _blocked(reason, next_step):
    return {"runnable": False, "blocker": {"reason": reason, "next": next_step}, "evidence": []}


def assess_foundry_version(version, *, priced):
    """Evidence a Quick Check of one listed Foundry agent version can produce.

    `version` is a discovery record (`kind`, `model`, `uses_tools`). `priced` is whether the Lab has a list price for
    the version's model, the same rule that refuses a start with `no_list_price`.
    """
    kind = version.get("kind")
    if kind == "hosted":
        return _blocked(
            "Quick Check doesn't run hosted agents yet. A hosted endpoint picks which version answers, so the Lab "
            "can't prove this version replied, and its container costs can't be capped.",
            "Choose a Prompt agent version, or compare hosted versions in the Foundry portal for now.")
    if kind != "prompt":
        return _blocked("The Lab doesn't recognize this kind of agent, so it can't run it safely.",
                        "Choose a Prompt agent version.")
    model = version.get("model")
    if not model:
        return _blocked("This version doesn't name the model it uses, so the Lab can't cap its token cost.",
                        "Choose another version, or set the model on this agent in Foundry.")
    if not priced:
        return _blocked(f"The Lab has no list price for {model}, so it can't cap this run's token cost. Nothing "
                        "would be charged; Quick Check refuses to start.",
                        "Choose a version on a priced model, or ask your Lab admin to add a list price for it.")
    tools = bool(version.get("uses_tools"))
    return {"runnable": True, "blocker": None, "evidence": [
        _item("answers", "Answer checks", AVAILABLE,
              "Each reply is checked for the text you expect. That's a literal match, not a judgment of "
              "correctness."),
        _item("replyTime", "Reply time", AVAILABLE,
              "Measured from the Lab for the whole reply, including network time."),
        _item("firstToken", "Time to first token", UNAVAILABLE,
              "Quick Check waits for the whole reply, so it can't see when the first token arrived.",
              "Use reply time as the speed signal for now."),
        _item("tokens", "Token usage", AVAILABLE, "Reported by Foundry for each reply."),
        _item("cost", "Cost", ESTIMATED,
              f"List price for {model} times the reported tokens. Your actual bill can differ."
              + (" Tool fees aren't included." if tools else "")),
        _item("toolCalls", "Tool calls", UNAVAILABLE if tools else NOT_APPLICABLE,
              "This version can call tools, but Quick Check records only the final answer, not which tools ran."
              if tools else "This version has no tools.",
              "Pick a version without tools for a cleaner cost estimate." if tools else ""),
        _item("safety", "Content filter blocks", AVAILABLE,
              "Blocked replies are counted separately, never as failed checks."),
        _item("traces", "Traces", UNAVAILABLE,
              "The Lab doesn't store Quick Check replies or send them to tracing, by design.",
              "If your Foundry project has its own tracing, review the calls there."),
        _item("evaluators", "Evaluator scores", UNAVAILABLE,
              "No groundedness, relevance or other evaluator scores yet. Results are indicative.",
              "Treat a pass as \"the expected text appeared\", not as a quality score."),
    ]}
