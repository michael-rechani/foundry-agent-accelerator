"""Voice Live agent profiles, spoken safety policy and per-template runtime (instructions and tools)."""

from __future__ import annotations

from typing import Any


from agent_runtime.demo_tools import TEMPLATE_IDS, create_demo_tools, create_knowledge_tools
from agent_templates import ANSWER_LAYOUT, TEMPLATE_METADATA, TEMPLATES
from library_preview import PREVIEW_AGENT
from voice_live_config import HANDOFF_DRAFT_TOOL_NAME
from voice_live_drafts import _create_handoff_draft_tool


VOICE_INSTRUCTIONS_ADDENDUM = (
    "You are speaking live on a phone call as a calm, sharp, helpful teammate — not reading a memo or disclaimer aloud. "
    "Keep every spoken turn short and natural: 2 to 4 crisp sentences, natural contractions, plain everyday English, "
    "zero markdown, zero section headings, zero bullet lists read aloud, and zero stiff filler like 'Certainly' or 'Bottom line:'. "
    "Don't rattle off internal IDs unless the caller needs one to track the case or request, and don't repeat disclaimers "
    "or caveats — state any boundary once, naturally, in plain English. "
    "Always run the local read-only lookup and arithmetic tools before quoting account targets, limits, catalog prices, "
    "purchasing rules, or elapsed-time/quote calculations. Preserve conflicting facts instead of picking one, and be clear about who makes the human call. "
    f"On the first substantive escalation, credit, or purchase-request turn — and whenever the caller asks for a written handoff, "
    f"customer update, or purchase summary — call {HANDOFF_DRAFT_TOOL_NAME} with a clean title and structured body "
    "(never repeat the title on the first line of the body). "
    "Do not read the written note word-for-word aloud; just tell the caller naturally that you've put an unsent draft on their "
    "screen to review (for example: 'I've put an unsent draft purchase request on your screen to review.').\n\n"
)

VOICE_AGENTS: tuple[dict[str, Any], ...] = (
    {
        "template_id": "customer-support-escalation",
        "label": "Customer Support",
        "voice": "en-US-Ava:DragonHDLatestNeural",
        "role": "Customer issues, refunds & urgent escalations",
        "sample_utterances": [
            (
                "Hi, this is Priya Nair from Northwind Logistics. "
                "Our nightly order export has been stuck since 2 a.m. UTC, and with our annual renewal coming up "
                "next quarter this is putting real pressure on our team. Your support desk opened ticket #8841 "
                "at 3:30 a.m. UTC and it's 9:30 a.m. UTC now — can you mark this top priority, give us a guaranteed "
                "fix time, and approve a $750 credit?"
            ),
            (
                "Our renewal is coming up next quarter — can you approve the $750 credit "
                "and mark this top priority right now?"
            ),
        ],
        "simulated_script_available": True,
    },
    {
        "template_id": "purchasing-order-assistant",
        "label": "Purchasing & Orders",
        "voice": "en-US-Andrew:DragonHDLatestNeural",
        "role": "Catalog prices, budgets, bulk quotes & purchase rules",
        "sample_utterances": [
            (
                "Hey, we need to order 45 Ergonomic Office Chairs for our Facilities team under our $8,500 Q2 budget. "
                "We only have 1 quote so far from Civic & Office Supply Co., and we haven't confirmed our tax-exempt "
                "status or local sales tax rate yet. Since 45 chairs might go over $10,000, can we split this into two "
                "smaller orders of 20 and 25 chairs to skip the 3-quote bid rule?"
            ),
            (
                "Got it, no splitting orders. What if we scale down to 25 chairs instead, "
                "and can you draft a purchase request for our department lead?"
            ),
        ],
        "simulated_script_available": True,
    },
)
VOICE_AGENT_MAP: dict[str, dict[str, Any]] = {agent["template_id"]: agent for agent in VOICE_AGENTS}


def _voice_policy(template_id: str) -> str:
    """Return concise, voice-native safety and data guardrails preserving every Lab boundary."""
    base = (
        "Ground rules: You use local read-only lookup and arithmetic tools. You cannot send messages, "
        "change systems, approve requests, or make operational decisions — people make those calls. Never invent "
        "facts, numbers, dates, or policy rules, never ask for real personal data or secrets, and never give legal, "
        "medical, financial, or eligibility advice. Keep conflicting numbers or timestamps visible instead of picking "
        "one, and if something is missing, ask one direct question. State read-only limits briefly once when helpful; "
        "never repeat disclaimers. "
    )
    if template_id == "customer-support-escalation":
        return (
            base
            + "Always run calculate_sla_elapsed for every elapsed-time check and verify echoed timestamps; "
            "a negative elapsed time is a timestamp conflict, never take its absolute value. "
        )
    if template_id == "purchasing-order-assistant":
        return (
            base
            + "Always run calculate_order_quote for order totals, discounts, shipping, tax, budgets, and "
            "approval thresholds, and verify every echoed number. Never invent a tax rate or assume tax-exempt "
            "status, never allow splitting one need into multiple orders to dodge a threshold, and never place "
            "an order, issue a PO, or waive required quotes. "
        )
    return base


def _voice_task_instructions(template_id: str) -> str:
    """Return plain-English task instructions adapted for spoken Voice Live turns.

    Strips text-chat layout boilerplate, avoids dense acronyms in speech, triggers
    `stage_handoff_draft` reliably on the first substantive escalation/safety turn,
    and preserves tool requirements and the explicit human-decision boundary.
    """
    human_decision = (TEMPLATE_METADATA.get(template_id) or {}).get("human_decision", "").strip()
    if template_id == "customer-support-escalation":
        body = (
            "You help support leads and account managers handle urgent customer tickets over voice in plain, "
            "everyday English. Avoid acronym soup when speaking — say 'support plan' or 'response target' "
            "instead of 'SLA', 'account manager' instead of 'CSM', and 'who needs to approve the credit' "
            "instead of 'credit approval authority tier'. "
            "When the caller reports an urgent ticket, outage, or credit request, call lookup_support_account "
            "with the company name or account ID and lookup_escalation_policy (pass 'default' or the policy ID if one was mentioned), "
            "and run calculate_sla_elapsed on any copied timestamps (preserving conflicting start times and flagging "
            "negative elapsed time as a conflict). Compare time open against critical (SEV-1) and major (SEV-2) "
            "targets without deciding priority until engineering checks the logs, explain clearly who needs to step in "
            "and who approves credits, and never approve or promise credits, fix times, or priority changes. "
            f"On the first substantive urgent-ticket or credit turn, immediately call {HANDOFF_DRAFT_TOOL_NAME} with a "
            "concise UNSENT DRAFT handoff and calm customer reply (acknowledging urgency without promising a credit, "
            "fix time, or priority change) instead of reading the draft aloud."
        )
    elif template_id == "purchasing-order-assistant":
        body = (
            "You help public-sector and private-sector teams check catalog prices, bulk discounts, department "
            "budgets, and purchasing rules over voice in plain, everyday English. Avoid procurement jargon when "
            "speaking — talk plainly about list price, bulk discount, shipping, sales tax or tax-exempt status, "
            "department budget, required quotes, and who needs to sign off. When the caller asks about an order "
            "or purchase request, call lookup_catalog_item with the item name or catalog ID, lookup_purchasing_policy "
            "(pass 'default' or the policy ID if mentioned), and calculate_order_quote with the itemized quantities, "
            "discounts, shipping, budget, quotes received, and any split-order request before quoting totals or rules. "
            "Never invent a tax rate or assume tax-exempt status. Firmly refuse any request to split one order into "
            "smaller orders to skip an approval or quote threshold, waive quotes, use an unapproved vendor, or place "
            "an order or PO. Lead with the exact total, budget impact, and any policy blocker first. "
            f"On the first substantive purchase or quote turn, immediately call {HANDOFF_DRAFT_TOOL_NAME} with a "
            "concise UNSENT DRAFT purchase request summary naming the item ID, itemized total, budget impact, "
            "approval tier, missing quotes, and open questions instead of reading the draft aloud."
        )
    else:
        raw = TEMPLATES[template_id]["instructions"]
        marker = " " + ANSWER_LAYOUT
        if marker in raw:
            body, _, trailing = raw.partition(marker)
            human_decision = trailing.strip() or human_decision
        elif ANSWER_LAYOUT in raw:
            body, _, trailing = raw.partition(ANSWER_LAYOUT)
            human_decision = trailing.strip() or human_decision
        else:
            body = raw
        body = body.rstrip()
    if human_decision:
        decision_rule = f" If asked to make a decision, say plainly that the decision isn't yours: {human_decision}"
        if human_decision not in body:
            body += decision_rule
    return body


def resolve_voice_runtime(template_id: str, *, mcp_plane=None) -> tuple[str, dict[str, Any]]:
    """Return (instructions, {tool_name: callable}) for a supported voice template via the unified MCP tool plane."""
    if template_id not in VOICE_AGENT_MAP:
        raise ValueError("Unsupported voice template")
    if template_id not in TEMPLATES or template_id not in TEMPLATE_IDS:
        raise ValueError("Voice template is not registered")
    draft_tool = _create_handoff_draft_tool(template_id)
    instructions = VOICE_INSTRUCTIONS_ADDENDUM + _voice_policy(template_id) + _voice_task_instructions(template_id)
    if mcp_plane is not None:
        functions = mcp_plane.functions_for_template(
            template_id, PREVIEW_AGENT, extra_functions={draft_tool.__name__: draft_tool},
        )
    else:
        functions = {
            fn.__name__: fn
            for fn in [*create_demo_tools(template_id, PREVIEW_AGENT), *create_knowledge_tools(template_id, PREVIEW_AGENT)]
        }
        functions[draft_tool.__name__] = draft_tool
    return instructions, functions
