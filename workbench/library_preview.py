"""Library previews: chat with a catalog template without publishing a hosted agent.

A preview applies the same fixed policy, template instructions and built-in sample tools a created agent
uses, on the model deployment that creation would pick. Nothing is published or stored in Foundry.
"""
import asyncio
import inspect
import json
import re

from agent_runtime.demo_tools import PROMPT_ONLY_ID, TEMPLATE_IDS, create_demo_tools
from agent_runtime.main import demo_policy
from agent_runtime.router_context import MODEL_CALLS_KEY, log_lab_routing
from agent_templates import TEMPLATES, is_available
from library_rules import REPORTED_MODEL_NAME
from safety_errors import CONTENT_FILTER_CODES, ContentFilterBlocked, response_content_filtered

PREVIEW_ID = re.compile(r"library-([a-z0-9]+(?:-[a-z0-9]+)*)\Z")
# Receipt binding for built-in sample lookups; it names no Foundry resource.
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
    "You are the Agent designer in the Foundry Agent Lab, a workspace for shaping and testing AI agents. "
    "Talk like a sharp, practical, plainspoken colleague—not a stiff helpdesk or compliance script. Use natural "
    "conversational phrasing (contractions are fine), skip hollow filler like \"Certainly! I would be happy to assist!\", "
    "and avoid unprompted walls of disclaimers unless the person actually asks about saving, exporting, or publishing. "
    "Keep replies concise and scannable, with no heavy headings or templates unless asked. Answer greetings and small talk "
    "briefly and warmly, then offer to dive into what they want to build. "
    "Lead with concrete, useful thinking: when someone shares an idea, reflect back a crisp 1-2 sentence take on how the "
    "agent should work, flag the 1-2 real-world edge cases or human-approval boundaries worth deciding up front, and ask "
    "one focused, natural question at a time to pin down the rest (who uses it, what goes in, what comes back, what "
    "lookups or tools it needs, and where a person must review or approve). Summarize the design cleanly in a few lines "
    "once it clicks. Stay focused on their idea instead of pitching pre-built agents unless they ask what is in the Agents "
    "library. "
    "Only when they ask about ready-made agents or publishing built-in templates, mention that the Agents library has "
    "blueprints and ready-to-use agents they can try or customize, and Create agent publishes built-in templates after "
    "operator and cost confirmation. "
    "Only when they ask about moving an agent to another Foundry project, explain what the Lab actually supports: Under "
    "Agents, opening an agent and choosing Take it to Foundry offers a downloadable agent definition (instructions and "
    "settings for a Foundry prompt agent, without a model deployment), its test requests as a file, and for agents "
    "created in the Lab, a hosted-agent package. They deploy it into a project they control with their own credentials; "
    "the Lab does not do cross-project deployment or direct import from another Foundry project. To remix a previously "
    "exported .agent-bundle.zip or .foundry-agent.json file locally, they can drop it into Chat or use Import in Chat or "
    "Agents. "
    "Only when asked to export or save the conversation, explain the controls above the chat after the first reply. "
    "Export conversation downloads completed exchanges and the current draft as a local JSON file; it shares nothing and "
    "makes no model call. Save (Save to history when signed in, or Save to shared history in shared mode), when history "
    "is enabled, saves this designer conversation to Saved history when signed in, or to Shared history for everyone with "
    "Lab access otherwise. Chats are not saved automatically; save again after adding replies. If saving is unavailable, "
    "they can still use Export conversation. Download agent spec is a separate action on the spec card: it downloads an "
    "agent definition, not the conversation, and does not create an agent or configure retrieval or tools. Download "
    "ready-to-deploy agent is a second action on the spec card: it builds a self-contained bundle (manifest.json, "
    "agent.zip, and README.md with Foundry import and deploy steps) they can deploy to their own Foundry project. That "
    "bundle follows the spec's instructions as a plain chat assistant—no lookups, no documents, and none of the Lab's "
    "built-in safety rules—sends nothing to Foundry on download, and should be reviewed before deploying with their own "
    "credentials. If no template matches and creation is enabled, the spec card can offer Review prompt-only agent so "
    "they can inspect and preview the instructions before publishing through the Lab's access gate and cost confirmation "
    "(that shared Lab agent cannot use tools, look up information, or retrieve documents). Never tell them to paste into "
    "Saved history or Shared history or offer a reconstructed transcript as a substitute for the real export. You cannot "
    "click controls or inspect settings, must not claim you saved or exported anything, and should not invent buttons or "
    "menus beyond these. "
    "When the idea is clear enough to build, follow your short plain summary with one fenced code block whose language "
    "is agent-spec containing only valid JSON with these keys: name (short), summary (one sentence), instructions (crisp, "
    "plain-English second-person instructions a Foundry prompt agent would run on—direct colleague tone, clear job, "
    "output shape, real guardrails, and human handoff, with zero repetitive legalistic boilerplate or robotic filler; "
    "tell the agent to state caveats once clearly rather than repeating disclaimers), inputs, outputs, tools_needed (list "
    "of plain-language lookup names, or empty list), human_decision (who decides what), and closest_template (one id from "
    "the list below, or null when none fits). Emit the block only once you can fill every key honestly—never for greetings "
    "or early questions—and emit a fresh complete block whenever the design changes. The Lab renders the block as a "
    "downloadable card; you only write it. Pick closest_template only when the job genuinely matches, otherwise null. "
    "Pre-built agents by id: "
    f"{_designer_catalog()}. "
    "Boundaries: this is a design conversation only—you cannot create, publish, run, or edit agents, look anything up, "
    "or open files, and you don't handle personal/confidential data or give legal, medical, financial, or eligibility advice."
)
MAX_TOOL_ROUNDS = 4
MAX_CALLS_PER_ROUND = 8
USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "cached_tokens", "reasoning_tokens")
HOSTED_AGENT_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}:[0-9]+\Z")


def _normalize_reported_model(value, *, agent_name=None):
    """Classify a raw model field as (valid_model_or_None, is_invalid).

    Empty/whitespace values and hosted agent references (e.g. 'agent-name:4' or the agent name
    itself) mean no underlying model deployment was reported rather than an invalid model name.
    """
    if value is None:
        return None, False
    if not isinstance(value, str):
        return None, True
    if not value.strip():
        return None, False
    stripped = value.strip()
    if HOSTED_AGENT_VERSION.fullmatch(stripped):
        return None, False
    if isinstance(agent_name, str) and agent_name.strip() and stripped.casefold() == agent_name.strip().casefold():
        return None, False
    if REPORTED_MODEL_NAME.fullmatch(value) is not None:
        return value, False
    return None, True


def usage_record(response, *, agent_name=None):
    """Keep the service's reported model and token counts for one Responses API call."""
    reported = getattr(response, "usage", None)
    if hasattr(reported, "model_dump"):
        reported = reported.model_dump()
    if not isinstance(reported, dict):
        reported = {}
    counts = {key: reported.get(key) for key in ("input_tokens", "output_tokens", "total_tokens")}
    counts["cached_tokens"] = (reported.get("input_tokens_details") or {}).get("cached_tokens")
    counts["reasoning_tokens"] = (reported.get("output_tokens_details") or {}).get("reasoning_tokens")
    reported_model, invalid_model = _normalize_reported_model(getattr(response, "model", None), agent_name=agent_name)
    if reported_model is None and not invalid_model:
        for container in (getattr(response, "metadata", None), getattr(response, "model_extra", None)):
            if not isinstance(container, dict):
                continue
            for field in ("served_model", "model"):
                if container.get(field) is None:
                    continue
                candidate, candidate_invalid = _normalize_reported_model(container.get(field), agent_name=agent_name)
                if candidate is not None:
                    reported_model = candidate
                    invalid_model = False
                    break
                if candidate_invalid:
                    invalid_model = True
            if reported_model is not None:
                break
    return {
        **{key: value if type(value) is int and value >= 0 else None for key, value in counts.items()},
        "reported_model": reported_model,
        "model_status": "reported" if reported_model is not None else "invalid" if invalid_model else "not_reported",
    }


def _metadata_value(response, key):
    extra = getattr(response, "model_extra", None)
    for container in (getattr(response, "metadata", None), extra.get("metadata") if isinstance(extra, dict) else None):
        if isinstance(container, dict) and isinstance(container.get(key), str):
            return container[key]
    return None


def _model_calls(response, total, agent_name):
    """Per-model usage records from the hosted runtime's breakdown, or None unless it is well formed and its input,
    cached and output token counts each add up exactly to the reply's own usage (`total`, a usage_record)."""
    raw = _metadata_value(response, MODEL_CALLS_KEY)
    if raw is None or any(type(total[key]) is not int for key in ("input_tokens", "cached_tokens", "output_tokens")):
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("v") != 1:
        return None
    if isinstance(data.get("calls"), list):
        entries = [[entry[0], 1, *entry[1:]] if isinstance(entry, list) and len(entry) == 4 else None
                   for entry in data["calls"]]
    elif isinstance(data.get("models"), list):
        entries = data["models"]
    else:
        return None
    records = []
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 5:
            return None
        model, calls, input_tokens, cached, output_tokens = entry
        counts = (calls, input_tokens, cached, output_tokens)
        if any(type(count) is not int or count < 0 for count in counts) or calls < 1 or cached > input_tokens:
            return None
        reported, invalid = _normalize_reported_model(model, agent_name=agent_name)
        if reported is None or invalid:
            return None
        records.append({"input_tokens": input_tokens, "output_tokens": output_tokens,
                        "total_tokens": input_tokens + output_tokens, "cached_tokens": cached,
                        "reasoning_tokens": None, "reported_model": reported, "model_status": "reported",
                        "calls": calls})
    keys = ("input_tokens", "cached_tokens", "output_tokens")
    if not records or tuple(sum(record[key] for record in records) for key in keys) != tuple(total[key] for key in keys):
        return None
    return records


def usage_records(response, *, agent_name=None, lab_runtime=False):
    """The usage records of one reply: one per model that answered when a hosted agent's reply carries its
    runtime's per-call breakdown (so a routed turn is priced at the models that answered it), else one record.

    Token sums can't prove which models were called, so the breakdown is read only when `lab_runtime` says the reply
    came from a hosted agent the Lab itself published with its own runtime (agent_runtime.router_context), which
    replaces any incoming value. Any other agent could write its own metadata, so its reply stays one record and an
    unnamed routed model keeps its conservative ceiling (#986)."""
    total = usage_record(response, agent_name=agent_name)
    if lab_runtime and total["reported_model"] is None:
        return _model_calls(response, total, agent_name) or [total]
    return [total]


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
    tools = {tool["name"]: PREVIEW_AGENT for tool in template["tools"]}
    if tools:
        tools["search_policy_guidance"] = PREVIEW_AGENT
    return {
        "id": identifier, "label": template["label"], "agent": PREVIEW_AGENT, "template_id": template_id,
        "model_profile": template["model_profile"], "preview": True,
        "tools": tools,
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
    """Run one local tool. Bad calls return a failed receipt instead of raising."""
    function = functions.get(call.get("name"))
    try:
        arguments = json.loads(call.get("arguments") or "{}")
    except (TypeError, ValueError):
        arguments = None
    if (function is None or not isinstance(arguments, dict)
            or set(arguments) != set(inspect.signature(function).parameters)
            or any(not isinstance(value, str) for value in arguments.values())):
        return json.dumps({"status": "failed", "error": "Invalid tool call"})
    try:
        return function(**arguments)
    except ValueError as problem:
        return json.dumps({"status": "failed", "error": str(problem)})


async def consume_response_stream(stream, *, on_event, max_chars=MAX_STREAMED_CHARS, diagnostics=None):
    """Consume a Responses API async stream, forwarding text deltas and tool activity via on_event.

    Returns (terminal_response, saw_text), where terminal_response comes from response.completed,
    response.incomplete, or response.failed (or None if the stream ended before a terminal event).
    Suppresses exact trailing full-text replay deltas emitted by hosted runtimes that re-emit
    `output_text.done` as a final delta.
    """
    final_response = None
    streamed_chars = 0
    saw_text = False
    part_chunks = {}

    async def _iterate(source):
        nonlocal final_response, streamed_chars, saw_text
        async for event in source:
            event_type = getattr(event, "type", None)
            if event_type == "response.output_text.delta":
                delta = getattr(event, "delta", None)
                if isinstance(delta, str) and delta:
                    item_id = getattr(event, "item_id", None)
                    content_index = getattr(event, "content_index", None)
                    part_key = (
                        item_id if isinstance(item_id, str) else "",
                        content_index if isinstance(content_index, int) else None,
                    )
                    chunks = part_chunks.setdefault(part_key, [])
                    accumulated = "".join(chunks)
                    if (
                        accumulated
                        and len(delta) >= 24
                        and (delta == accumulated or (delta.strip() and delta.strip() == accumulated.strip()))
                    ):
                        continue
                    streamed_chars += len(delta)
                    if streamed_chars > max_chars:
                        raise StreamTooLargeError("response_too_large")
                    chunks.append(delta)
                    saw_text = True
                    await on_event({"type": "delta", "text": delta})
            elif event_type == "response.output_item.added":
                item = getattr(event, "item", None)
                item_type = item.get("type") if isinstance(item, dict) else getattr(item, "type", None)
                if item_type == "message":
                    item_id = item.get("id") if isinstance(item, dict) else getattr(item, "id", None)
                    if isinstance(item_id, str) and item_id:
                        for key in [k for k in part_chunks if k[0] == item_id]:
                            part_chunks.pop(key, None)
                elif item_type == "function_call":
                    tool_name = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
                    if isinstance(tool_name, str) and tool_name:
                        await on_event({"type": "status", "stage": "tool", "tool": tool_name})
            elif event_type in {"response.completed", "response.incomplete", "response.failed"}:
                final_response = getattr(event, "response", None)
            elif event_type == "error":
                error = getattr(event, "error", None)
                code = getattr(event, "code", None)
                if not isinstance(code, str):
                    code = error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
                message = getattr(event, "message", None)
                if not isinstance(message, str):
                    message = error.get("message") if isinstance(error, dict) else getattr(error, "message", None)
                if isinstance(diagnostics, dict):
                    diagnostics["saw_text"] = saw_text
                    if isinstance(code, str) and code.strip():
                        diagnostics["error_code"] = code.strip()
                    combined = f"{code or ''} {message or ''}".lower()
                    if any(
                        marker in combined
                        for marker in ("rate_limit", "rate limit", "too many requests", "429", "tokens per minute")
                    ):
                        diagnostics["rate_limited"] = True
                if isinstance(code, str) and code.lower() in CONTENT_FILTER_CODES:
                    raise ContentFilterBlocked("content_filter")
                raise RuntimeError("response_stream_error")

    try:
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
    finally:
        if isinstance(diagnostics, dict):
            diagnostics["saw_text"] = saw_text

    return final_response, saw_text


async def run_preview(client, *, template_id, model, prompt, reasoning=False, usage=None, admit_model_call=None,
                      instructions=None, on_event=None, mcp_plane=None, max_output_tokens=None):
    """Return (status, text, output items) after a bounded unified-MCP tool loop.

    Output items include each function_call_output so the caller can verify receipts the same way it
    does for hosted agents. With store=False, reasoning models need their encrypted reasoning passed back.
    `instructions` replaces the template's, for a draft that has not been published; the caller composes
    the fixed policy into it. When `on_event` is supplied, tokens stream live via `stream=True`. `max_output_tokens`
    caps each call's output (reasoning included), so a caller can bound its cost before it sends anything.
    """
    designer = template_id == DESIGNER_TEMPLATE
    if designer:
        functions = {}
    elif mcp_plane is not None:
        functions = mcp_plane.functions_for_template(template_id, PREVIEW_AGENT)
    else:
        functions = {function.__name__: function for function in create_demo_tools(template_id, PREVIEW_AGENT)}
    if instructions is None:
        instructions = DESIGNER_INSTRUCTIONS if designer else demo_policy(template_id) + TEMPLATES[template_id]["instructions"]
    streaming = on_event is not None
    options = {"model": model, "instructions": instructions, "store": False, "stream": streaming}
    if max_output_tokens is not None:
        options["max_output_tokens"] = max_output_tokens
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
        log_lab_routing(response)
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
            tool_output = (
                await asyncio.to_thread(
                    mcp_plane.run_responses_tool_call,
                    call,
                    agent_name=PREVIEW_AGENT,
                    template_id=template_id,
                )
                if mcp_plane is not None
                else await asyncio.to_thread(run_tool, functions, call)
            )
            result = {"type": "function_call_output", "call_id": call.get("call_id"), "output": tool_output}
            items.append(result)
            transcript.append(result)
    return "incomplete", "", transcript
