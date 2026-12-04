"""Library previews: chat with a catalog template without publishing a hosted agent.

A preview applies the same fixed policy, template instructions and simulated tools a created agent
uses, on the model deployment that creation would pick. Nothing is published or stored in Foundry.
"""
import inspect
import json
import re

from agent_runtime.demo_tools import PROMPT_ONLY_ID, TEMPLATE_IDS, create_demo_tools
from agent_runtime.main import demo_policy
from agent_templates import TEMPLATES, is_available
from library_rules import REPORTED_MODEL_NAME
from safety_errors import CONTENT_FILTER_CODES, ContentFilterBlocked, response_content_filtered

PREVIEW_ID = re.compile(r"library-([a-z0-9]+(?:-[a-z0-9]+)*)\Z")
# Receipt binding for simulated lookups; it names no Foundry resource.
PREVIEW_AGENT = "lab-library-preview"
# The Agent designer is a plain conversation, not a library template: it has no tools, no answer layout and
# no entry in the catalog, scorecards or acceptance cases. It shares the preview path and its budget.
DESIGNER_TEMPLATE = "agent-designer"
DESIGNER_ID = f"library-{DESIGNER_TEMPLATE}"
MAX_STREAMED_CHARS = 100000


class StreamTooLargeError(Exception):
    """Raised when a streaming Responses API reply exceeds the text size cap."""


def _designer_catalog():
    """The finished library agents by id, so a spec can name its closest match without inventing one."""
    return "; ".join(f"{template['id']} ({template['label']})" for identifier, template in TEMPLATES.items()
                     if is_available(identifier, False))


DESIGNER_INSTRUCTIONS = (
    "You are the Agent designer in the Foundry Agent Lab, a place to try and build AI agents on sample data. "
    "Talk like a helpful colleague: short, plain replies, one or two questions at a time, no headings or "
    "templates unless asked. Answer greetings and small talk briefly, then offer to help. "
    "Help the person work out an agent: what job it does, who uses it, what it receives, what it returns, "
    "which lookups or tools it needs, and where a person must check or decide. Summarize the idea back in a few "
    "lines when it is clear enough. Stay focused on the person's own agent idea and do not pitch or list other "
    "pre-built agents unless they ask what is already in the Agents library. "
    "Only when they ask about ready-made agents or publishing built-in templates, mention that the Agents library "
    "has blueprints and ready-to-use agents they can try or customize, and Create agent publishes built-in "
    "templates after operator and cost confirmation. "
    "If they ask about moving an agent to another Foundry project, here is what the Lab does. Under Agents, "
    "opening an agent and choosing Take it to Foundry offers a downloadable agent definition (instructions and "
    "settings for a Foundry prompt agent, without a model deployment), its test requests as a file, and for agents "
    "created in the Lab, a hosted-agent package. The person deploys it into a project they control with their own "
    "credentials; the Lab does not do cross-project deployment or direct import from another Foundry project. "
    "To remix a previously exported .agent-bundle.zip or .foundry-agent.json file locally, they can drop it into "
    "Chat or use Import in Chat or Agents. "
    "If asked to export or save this conversation, explain the controls above the conversation after the first "
    "reply. Export conversation downloads the completed exchanges and current draft as a JSON file on their "
    "computer; it shares nothing and makes no model call. Save (Save to history when signed in, or Save to shared "
    "history in shared mode), when history is enabled, explicitly saves this designer conversation to their own "
    "Saved history when signed in, or to Shared history for everyone with Lab access otherwise. Chats are not saved "
    "automatically; save again after adding replies. If saving is unavailable, they can still use Export conversation. "
    "Download agent spec is a separate action on the spec card: it downloads an agent definition, not the "
    "conversation, and does not create an agent or configure retrieval or tools. Download ready-to-deploy agent "
    "is a second action on the spec card: it builds a self-contained bundle file (manifest.json, agent.zip, and "
    "README.md with Foundry import and deploy steps) the person can deploy to their own Foundry project. "
    "The agent follows the spec's instructions like a plain chat assistant, with no lookups, no documents and "
    "none of the Lab's built-in safety rules. The download sends nothing to Foundry; the person deploys it "
    "with their own credentials and should check it over first. If no template matches and creation is enabled, "
    "the spec card can offer Review prompt-only agent. The person reviews the instructions and can try them "
    "if previews are enabled. Publication requires the Lab's access gate and cost confirmation. This shared "
    "Lab agent cannot use tools, look up information or retrieve documents. "
    "Never tell them to paste into Saved history or "
    "Shared history or offer a reconstructed transcript as a substitute for the real export. You cannot click "
    "these controls or inspect their current settings, and must not claim to have saved or exported anything. "
    "Do not describe buttons or menus beyond these, and say so if you are unsure. "
    "When the idea is clear enough to build, after your short plain summary add one agent spec as a fenced block "
    "whose language is agent-spec, containing only JSON with these keys: name (short), summary (one sentence), "
    "instructions (the full instructions a Foundry prompt agent would run on, written to the agent in second "
    "person, covering its job, how it answers, what it must not do, and when to hand off to a person), inputs, "
    "outputs, tools_needed (a list of plain-language lookup names, empty if none), human_decision (who decides "
    "what), and closest_template (one id from the list below, or null when none fits). Add the block only when you "
    "have enough to fill every key honestly, never for greetings or early questions, and write a fresh complete "
    "block if the idea changes. The Lab shows the block as a card the person can download; you only write it. "
    "Pick closest_template only when the job really matches, and otherwise use null. Pre-built agents by id: "
    f"{_designer_catalog()}. "
    "You are a conversation only. You cannot create, publish, run or change any agent, look anything up, or "
    "open files, and you must not say you did. Never ask for personal or confidential data; use made-up "
    "examples. Do not give legal, medical, financial or eligibility advice."
)
MAX_TOOL_ROUNDS = 4
MAX_CALLS_PER_ROUND = 8
USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "cached_tokens", "reasoning_tokens")


def usage_record(response):
    """Keep the service's reported model and token counts for one Responses API call."""
    reported = getattr(response, "usage", None)
    if hasattr(reported, "model_dump"):
        reported = reported.model_dump()
    if not isinstance(reported, dict):
        reported = {}
    counts = {key: reported.get(key) for key in ("input_tokens", "output_tokens", "total_tokens")}
    counts["cached_tokens"] = (reported.get("input_tokens_details") or {}).get("cached_tokens")
    counts["reasoning_tokens"] = (reported.get("output_tokens_details") or {}).get("reasoning_tokens")
    model = getattr(response, "model", None)
    valid_model = isinstance(model, str) and REPORTED_MODEL_NAME.fullmatch(model) is not None
    return {
        **{key: value if type(value) is int and value >= 0 else None for key, value in counts.items()},
        "reported_model": model if valid_model else None,
        "model_status": "reported" if valid_model else "not_reported" if model is None else "invalid",
    }


def summarize_usage(records):
    """Sum per-call token counts. A count missing from any call is None, so partial totals never look complete."""
    if not records:
        return None
    total = {key: sum(record[key] for record in records) if all(record[key] is not None for record in records) else None
             for key in USAGE_FIELDS}
    return total if any(value is not None for value in total.values()) else None


def model_observation(deployment, records):
    """Describe direct calls without inferring an unreported model or a bill."""
    if not records:
        return None
    return {
        "deployment": deployment,
        "calls": [{
            "reported_model": record["reported_model"],
            "model_status": record["model_status"],
            "usage": summarize_usage([record]),
        } for record in records],
    }


def preview_agent(identifier, include_unfinished=True):
    """Return the server-side binding for a library preview ID, or None."""
    match = PREVIEW_ID.fullmatch(identifier) if isinstance(identifier, str) else None
    template_id = match.group(1) if match else None
    if identifier == DESIGNER_ID:
        return {"id": DESIGNER_ID, "label": "Agent designer", "agent": PREVIEW_AGENT, "template_id": DESIGNER_TEMPLATE,
                "model_profile": "extraction", "preview": True, "tools": {}}
    if not is_available(template_id, include_unfinished) or template_id not in TEMPLATE_IDS:
        return None
    template = TEMPLATES[template_id]
    return {
        "id": identifier, "label": template["label"], "agent": PREVIEW_AGENT, "template_id": template_id,
        "model_profile": template["model_profile"], "preview": True,
        "tools": {tool["name"]: PREVIEW_AGENT for tool in template["tools"]},
    }


def tool_specs(functions):
    specs = []
    for function in functions:
        names = list(inspect.signature(function).parameters)
        specs.append({
            "type": "function", "name": function.__name__, "description": inspect.getdoc(function) or "",
            "parameters": {"type": "object", "properties": {name: {"type": "string"} for name in names},
                           "required": names, "additionalProperties": False},
            "strict": True,
        })
    return specs


def run_tool(functions, call):
    """Run one simulated lookup. Bad calls return a failed receipt instead of raising."""
    function = functions.get(call.get("name"))
    try:
        arguments = json.loads(call.get("arguments") or "{}")
    except (TypeError, ValueError):
        arguments = None
    if (function is None or not isinstance(arguments, dict)
            or set(arguments) != set(inspect.signature(function).parameters)
            or any(not isinstance(value, str) for value in arguments.values())):
        return json.dumps({"status": "failed", "error": "Invalid sample lookup call"})
    try:
        return function(**arguments)
    except ValueError as problem:
        return json.dumps({"status": "failed", "error": str(problem)})


async def consume_response_stream(stream, *, on_event, max_chars=MAX_STREAMED_CHARS):
    """Consume a Responses API async stream, forwarding text deltas and tool activity via on_event.

    Returns (terminal_response, saw_text), where terminal_response comes from response.completed,
    response.incomplete, or response.failed (or None if the stream ended before a terminal event).
    """
    final_response = None
    streamed_chars = 0
    saw_text = False

    async def _iterate(source):
        nonlocal final_response, streamed_chars, saw_text
        async for event in source:
            event_type = getattr(event, "type", None)
            if event_type == "response.output_text.delta":
                delta = getattr(event, "delta", None)
                if isinstance(delta, str) and delta:
                    streamed_chars += len(delta)
                    if streamed_chars > max_chars:
                        raise StreamTooLargeError("response_too_large")
                    saw_text = True
                    await on_event({"type": "delta", "text": delta})
            elif event_type == "response.output_item.added":
                item = getattr(event, "item", None)
                item_type = item.get("type") if isinstance(item, dict) else getattr(item, "type", None)
                if item_type == "function_call":
                    tool_name = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
                    if isinstance(tool_name, str) and tool_name:
                        await on_event({"type": "status", "stage": "tool", "tool": tool_name})
            elif event_type in {"response.completed", "response.incomplete", "response.failed"}:
                final_response = getattr(event, "response", None)
            elif event_type == "error":
                code = getattr(event, "code", None)
                if not isinstance(code, str):
                    error = getattr(event, "error", None)
                    code = error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
                if isinstance(code, str) and code.lower() in CONTENT_FILTER_CODES:
                    raise ContentFilterBlocked("content_filter")
                raise RuntimeError("response_stream_error")

    if hasattr(stream, "__aenter__"):
        async with stream as active:
            await _iterate(active)
    else:
        try:
            await _iterate(stream)
        finally:
            close = getattr(stream, "aclose", None) or getattr(stream, "close", None)
            if callable(close):
                maybe = close()
                if inspect.isawaitable(maybe):
                    await maybe

    return final_response, saw_text


async def run_preview(client, *, template_id, model, prompt, reasoning=False, usage=None, admit_model_call=None,
                      instructions=None, on_event=None):
    """Return (status, text, output items) after a bounded simulated-tool loop.

    Output items include each function_call_output so the caller can verify receipts the same way it
    does for hosted agents. With store=False, reasoning models need their encrypted reasoning passed back.
    `instructions` replaces the template's, for a draft that has not been published; the caller composes
    the fixed policy into it. When `on_event` is supplied, tokens stream live via `stream=True`.
    """
    designer = template_id == DESIGNER_TEMPLATE
    functions = {} if designer else {
        function.__name__: function for function in create_demo_tools(template_id, PREVIEW_AGENT)}
    if instructions is None:
        instructions = DESIGNER_INSTRUCTIONS if designer else demo_policy(template_id) + TEMPLATES[template_id]["instructions"]
    streaming = on_event is not None
    options = {"model": model, "instructions": instructions, "store": False, "stream": streaming}
    if functions:
        options["tools"] = tool_specs(functions.values())
        if reasoning:
            options["include"] = ["reasoning.encrypted_content"]
    items = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else [dict(message) for message in prompt]
    transcript = []
    for _ in range(MAX_TOOL_ROUNDS + 1):
        if admit_model_call is not None:
            admit_model_call({"instructions": instructions, "input": [dict(item) for item in items],
                              "tools": options.get("tools", [])})
        saw_text = False
        if streaming:
            stream = await client.responses.create(input=items, **options)
            response, saw_text = await consume_response_stream(stream, on_event=on_event)
            if response is None:
                return "incomplete", "", transcript
        else:
            response = await client.responses.create(input=items, **options)
        if usage is not None:
            usage.append(usage_record(response))
        if response_content_filtered(response):
            raise ContentFilterBlocked("content_filter")
        output = response.model_dump(exclude_none=True).get("output", [])
        transcript.extend(output)
        calls = [item for item in output if item.get("type") == "function_call"]
        if response.status != "completed" or not calls:
            return response.status, response.output_text, transcript
        if template_id == PROMPT_ONLY_ID:
            return "incomplete", "", transcript
        if len(calls) > MAX_CALLS_PER_ROUND:
            break
        if streaming and saw_text:
            await on_event({"type": "reset"})
        items.extend(output)
        for call in calls:
            if streaming and isinstance(call.get("name"), str) and call["name"]:
                await on_event({"type": "status", "stage": "tool", "tool": call["name"]})
            result = {"type": "function_call_output", "call_id": call.get("call_id"), "output": run_tool(functions, call)}
            items.append(result)
            transcript.append(result)
    return "incomplete", "", transcript
