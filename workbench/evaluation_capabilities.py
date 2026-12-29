"""What evidence a benchmark target can produce, decided before anything runs.

Each item is `available`, `estimated`, `unavailable` or `notApplicable`, with a plain reason and, where the person
can act, a next step. A target that cannot run carries a `blocker` instead of evidence, so the page never promises
results it cannot produce. Pure functions: no Azure calls, no prompts or replies.
"""

from benchmark_core import quick_check

AVAILABLE, ESTIMATED, UNAVAILABLE, NOT_APPLICABLE = "available", "estimated", "unavailable", "notApplicable"


def _item(item_id, label, status, detail, next_step=""):
    return {"id": item_id, "label": label, "status": status, "detail": detail, "next": next_step}


def _blocked(reason, next_step):
    return {"runnable": False, "blocker": {"reason": reason, "next": next_step}, "evidence": []}


def _hosted_routing_blocker(version):
    served = version.get("endpoint_version")
    where = (f"The agent's endpoint serves version {served}" if served
             else "The agent's endpoint splits traffic between versions")
    return _blocked(
        f"{where}, so the Lab can't prove that version {version['version']} would answer.",
        (f"Pick version {served}, or route all traffic to this version in Foundry." if served
         else "Route all traffic to one version in Foundry, then pick that version."))


def assess_foundry_version(version, *, priced):
    """Evidence a Quick Check of one listed Foundry agent version can produce.

    `version` is a discovery record (`kind`, `model`, `uses_tools`, and for hosted versions `endpoint_version`).
    `priced` is whether the Lab has a list price for the model, the same rule that refuses a start with
    `no_list_price`.
    """
    kind = version.get("kind")
    hosted = kind == "hosted"
    if kind not in ("prompt", "hosted"):
        return _blocked("The Lab doesn't recognize this kind of agent, so it can't run it safely.",
                        "Choose a Prompt or hosted agent version.")
    if hosted and version.get("endpoint_version") != version.get("version"):
        return _hosted_routing_blocker(version)
    model = version.get("model")
    if not model:
        return _blocked(
            "This version doesn't name the model it uses, so the Lab can't cap its token cost.",
            "Choose another version, or set FOUNDRY_MODEL_NAME on this hosted agent in Foundry." if hosted
            else "Choose another version, or set the model on this agent in Foundry.")
    if not priced:
        return _blocked(f"The Lab has no list price for {model}, so it can't cap this run's token cost. Nothing "
                        "would be charged; Quick Check refuses to start.",
                        "Choose a version on a priced model, or ask your Lab admin to add a list price for it.")
    tools = hosted or bool(version.get("uses_tools"))
    evidence = [
        _item("answers", "Answer checks", AVAILABLE,
              "Each reply is checked for the text you expect. That's a literal match, not a judgment of "
              "correctness."),
        _item("replyTime", "Reply time", AVAILABLE,
              "Measured from the Lab for the whole reply, including network time."
              + (" Each question starts a fresh session, so this includes start-up time." if hosted else "")),
        (_item("firstToken", "Time to first token", UNAVAILABLE,
               "Hosted versions are asked without streaming, so each reply can be matched to its pinned session. "
               "The Lab can't see when the first token arrived.",
               "Use reply time as the speed signal for hosted versions.") if hosted and not quick_check.HOSTED_STREAMING
         else _item("firstToken", "Time to first token", AVAILABLE,
                    "Each reply is streamed in its pinned session, and timed from sending the question, once the "
                    "session is ready, to the first words of the answer. A reply with no text has none." if hosted
                    else "Each reply is streamed, and timed from sending the question to the first words of the "
                         "answer. A reply with no text has none.")),
        _item("tokens", "Token usage", AVAILABLE,
              "As reported by the agent. Its container may make model calls it doesn't report." if hosted
              else "Reported by Foundry for each reply."),
        _item("cost", "Cost", ESTIMATED,
              f"List price for {model} times the reported tokens. Your actual bill can differ."
              + (" Container compute, tool fees and unreported calls aren't included." if hosted
                 else " Tool fees aren't included." if tools else "")),
        _item("toolCalls", "Tool calls", UNAVAILABLE if tools else NOT_APPLICABLE,
              ("A hosted agent's container can call tools, but Quick Check records only the final answer." if hosted
               else "This version can call tools, but Quick Check records only the final answer, not which tools ran."
               if tools else "This version has no tools."),
              "Pick a version without tools for a cleaner cost estimate." if tools and not hosted else ""),
        _item("safety", "Content filter blocks", AVAILABLE,
              "Blocked replies are counted separately, never as failed checks."),
        _item("traces", "Traces", UNAVAILABLE,
              "The Lab doesn't store Quick Check replies or send them to tracing, by design.",
              "If your Foundry project has its own tracing, review the calls there."),
        _item("evaluators", "Evaluator scores", UNAVAILABLE,
              "No groundedness, relevance or other evaluator scores yet. Results are indicative.",
              "Treat a pass as \"the expected text appeared\", not as a quality score."),
    ]
    if hosted:
        evidence.insert(0, _item(
            "version", "Version check", AVAILABLE,
            "The endpoint serves only this version, and each question runs in a session pinned to it. The run stops "
            "if either check fails."))
    return {"runnable": True, "blocker": None, "evidence": evidence}
