"""Voice Live practice mode: deterministic simulated walkthroughs backed by local demo tools."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import deque
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import WebSocket

from voice_live_config import INTERRUPTED_DETAIL, LOGGER, MAX_TEXT_CHARS
from voice_live_drafts import _strip_duplicate_title_from_body
from voice_live_agents import resolve_voice_runtime
from voice_live_protocol import _decode_audio_chunk

if TYPE_CHECKING:
    from voice_live_service import VoiceLiveService


class _SimulatedTurnRunner:
    """Runs one simulated turn at a time as a cancellable task so Interrupt takes effect immediately."""

    def __init__(self, service: "VoiceLiveService", websocket: WebSocket, session_id: str, template_id: str):
        self._service = service
        self._websocket = websocket
        self._session_id = session_id
        self._template_id = template_id
        self._task: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, turn: Any) -> None:
        self._task = asyncio.create_task(self._guard(turn))

    async def stop(self) -> bool:
        """Cancel the running turn and wait until it has emitted its final event."""
        if not self.running:
            return False
        task = self._task
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    async def reject_if_busy(self) -> bool:
        if not self.running:
            return False
        await self._service._safe_send(self._websocket, {
            "type": "error",
            "code": "turn_in_progress",
            "message": "A turn is still running. Wait for it to finish or interrupt it first.",
        })
        return True

    async def _guard(self, turn: Any) -> None:
        try:
            await turn
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            LOGGER.warning(json.dumps({
                "event": "workbench_voice_simulated_turn_failed",
                "session_id": self._session_id,
                "template_id": self._template_id,
                "error_type": type(problem).__name__,
            }))
            await self._service._safe_send(self._websocket, {
                "type": "error",
                "code": "turn_failed",
                "message": "The practice turn could not be completed.",
            })
            await self._service._safe_send(self._websocket, {"type": "status", "state": "idle", "detail": "Ready."})


class VoiceLiveSimulationMixin:
    """Practice-mode session loop and scripted scenarios."""

    async def _stream_assistant_text(self, websocket: WebSocket, item_id: str, text: str):
        await self._safe_send(websocket, {"type": "status", "state": "speaking", "detail": "Speaking..."})
        words = text.split(" ")
        chunk_size = 10
        sent_chars = 0
        try:
            for index in range(0, len(words), chunk_size):
                piece = " ".join(words[index : index + chunk_size])
                if index + chunk_size < len(words):
                    piece += " "
                await self._safe_send(websocket, {
                    "type": "transcript.assistant.delta",
                    "item_id": item_id,
                    "delta": piece,
                })
                sent_chars += len(piece)
                if self.simulate_step_delay > 0:
                    await asyncio.sleep(self.simulate_step_delay)
        except asyncio.CancelledError:
            # Finalize the partial transcript so the UI does not leave a streaming entry behind.
            if sent_chars:
                await self._safe_send(websocket, {
                    "type": "transcript.assistant.done",
                    "item_id": item_id,
                    "text": text[:sent_chars],
                })
            raise
        await self._safe_send(websocket, {
            "type": "transcript.assistant.done",
            "item_id": item_id,
            "text": text,
        })

    async def _run_simulated_session(
        self,
        websocket: WebSocket,
        session_id: str,
        template_id: str,
        started: float,
    ) -> str:
        _, functions = resolve_voice_runtime(template_id, mcp_plane=self.mcp_plane)
        turns = _SimulatedTurnRunner(self, websocket, session_id, template_id)
        try:
            return await self._simulated_session_loop(websocket, template_id, functions, started, turns)
        finally:
            await turns.stop()

    async def _simulated_session_loop(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        started: float,
        turns: "_SimulatedTurnRunner",
    ) -> str:
        meter = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}
        uncommitted_audio_bytes = 0
        turns_used = 0
        draft_state = {"emitted": 0}
        frame_timestamps: deque[float] = deque()
        deadline = started + self.max_session_duration_seconds

        while True:
            frame_status, payload = await self._receive_client_frame(
                websocket,
                deadline=deadline,
                frame_timestamps=frame_timestamps,
            )
            if frame_status == "session_expired":
                await turns.stop()
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "session_expired",
                    "message": "Voice session reached the maximum allowed duration.",
                })
                await self._safe_close(websocket, code=1000)
                return "max_duration"
            if frame_status == "timeout":
                if turns.running:
                    continue
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "idle_timeout",
                    "message": "Voice session closed due to inactivity.",
                })
                await self._safe_close(websocket, code=1000)
                return "idle_timeout"
            if frame_status == "closed":
                return "disconnected"
            if frame_status == "invalid" or payload is None:
                continue

            frame_type = payload["type"]
            if frame_type == "session.close":
                await turns.stop()
                await self._safe_close(websocket, code=1000)
                return "closed"
            if frame_type == "response.cancel":
                uncommitted_audio_bytes = 0
                await turns.stop()
                await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": INTERRUPTED_DETAIL})
                continue
            if frame_type == "audio.append":
                chunk_bytes, audio_err = _decode_audio_chunk(payload.get("audio"))
                if audio_err:
                    await self._safe_send(websocket, {"type": "error", "code": "invalid_audio", "message": audio_err})
                    continue
                if uncommitted_audio_bytes + chunk_bytes > self.max_uncommitted_audio_bytes:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "audio_buffer_full",
                        "message": "Uncommitted audio buffer limit reached. Commit or cancel before sending more audio.",
                    })
                    continue
                uncommitted_audio_bytes += chunk_bytes
                continue
            if frame_type == "audio.commit":
                if await turns.reject_if_busy():
                    continue
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                uncommitted_audio_bytes = 0
                turns_used += 1
                turns.start(self._run_simulated_scenario(websocket, template_id, functions, meter, started, draft_state))
                continue
            if frame_type == "simulate.scenario":
                if await turns.reject_if_busy():
                    continue
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                turns_used += 1
                turns.start(self._run_simulated_scenario(websocket, template_id, functions, meter, started, draft_state))
                continue
            if frame_type == "text.send":
                text = payload.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "invalid_text",
                        "message": f"Text must be non-empty and at most {MAX_TEXT_CHARS} characters.",
                    })
                    continue
                if await turns.reject_if_busy():
                    continue
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                turns_used += 1
                turns.start(self._run_simulated_text_turn(websocket, template_id, functions, text.strip(), meter, started, draft_state))
                continue

            await self._safe_send(websocket, {
                "type": "error",
                "code": "unknown_frame",
                "message": "Unsupported client message type.",
            })

    async def _emit_simulated_draft(self, websocket: WebSocket, draft_state: dict[str, int], *, title: str, text: str):
        if draft_state["emitted"] >= self.max_drafted_items_per_session:
            return
        draft_state["emitted"] += 1
        clean_text = _strip_duplicate_title_from_body(title, text)
        await self._safe_send(websocket, {
            "type": "handoff.draft",
            "title": title,
            "text": clean_text,
        })

    async def _run_simulated_scenario(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        if template_id == "customer-support-escalation":
            await self._simulate_support_escalation(websocket, functions, meter, started, draft_state)
        elif template_id == "purchasing-order-assistant":
            await self._simulate_purchasing_order(websocket, functions, meter, started, draft_state)
        else:
            raise ValueError("Unsupported voice template")

    async def _simulate_support_escalation(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Caller speaking..."})
        utterance = (
            "Hi, this is Priya Nair from Northwind Logistics. "
            "Our nightly order export has been stuck since 2 a.m. UTC, and with our annual renewal coming up "
            "next quarter this is putting real pressure on our team. Your support desk opened ticket #8841 "
            "at 3:30 a.m. UTC and it's 9:30 a.m. UTC now — can you mark this top priority, give us a guaranteed "
            "fix time, and approve a $750 credit?"
        )
        await self._safe_send(websocket, {
            "type": "transcript.user",
            "item_id": f"sim-user-{uuid4().hex[:8]}",
            "text": utterance,
            "final": True,
        })
        await self._safe_send(websocket, {
            "type": "status",
            "state": "thinking",
            "detail": "Checking the customer's support plan, refund rules, and how long it's been open...",
        })

        calls = (
            ("lookup_support_account", {"account_id": "ACCT-DEMO-4091"}),
            ("lookup_escalation_policy", {"policy_id": "POL-DEMO-ESCALATION"}),
            ("calculate_sla_elapsed", {"opened_at": "2027-05-14 02:00 UTC", "checked_at": "2027-05-14 09:30 UTC"}),
            ("calculate_sla_elapsed", {"opened_at": "2027-05-14 03:30 UTC", "checked_at": "2027-05-14 09:30 UTC"}),
        )
        for name, args in calls:
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=name,
                arguments=args,
            )

        assistant_reply = (
            "I hear you, Priya — with Northwind's renewal coming up, a stuck nightly order export is the last thing "
            "your team needs. I pulled your Enterprise Premier support plan and checked both start times up to "
            "9:30 a.m. UTC so nothing gets missed: from your 2 a.m. start that's 7 hours and 30 minutes, while our "
            "3:30 a.m. alert puts it at 6 hours even. "
            "I can't promise a fix time or call top priority on the phone until engineering checks the logs and "
            "confirms the impact. And because a $750 credit is over the $500 Support Lead limit, our VP Customer "
            "Success has to approve it. "
            "Since your renewal is on the line and priority isn't confirmed yet, I've put an unsent draft handoff "
            "for our Support Lead, engineering, and your account manager Dana Brooks right on your screen — along "
            "with a customer reply ready to review."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "Team Handoff (Support Lead, Engineering Lead, Account Manager Dana Brooks):\n"
            "- Account: Northwind Logistics (ACCT-DEMO-4091, Enterprise Premier, renewal 2027-07-01)\n"
            "- Time Open (checked at 2027-05-14 09:30 UTC):\n"
            "  * Customer start (02:00 UTC): 7h 30m open\n"
            "  * Support alert / ticket opened (03:30 UTC): 6h 00m open\n"
            "- Still Needed from Engineering: Check the order-export logs to confirm the real start time and whether this is critical (SEV-1) or major (SEV-2).\n"
            "- Who Needs to Step In: Renewal risk and unconfirmed priority trigger an immediate handoff; the $750 credit is over the $500 Support Lead limit and needs VP Customer Success sign-off.\n\n"
            "Draft Reply to Priya Nair (Unsent):\n"
            "Hi Priya, thanks for calling in about the stuck order export on ticket SUP-DEMO-8841. "
            "I've flagged this right away for our Support Lead, engineering team, and your account manager Dana Brooks "
            "so engineering can check the logs and confirm priority. I can't promise a fix time or approve a credit "
            "before engineering finishes checking and leadership reviews it, but our team is on it and will follow up "
            "directly with next steps."
        )
        await self._emit_simulated_draft(
            websocket,
            draft_state,
            title="UNSENT DRAFT — Team Handoff & Customer Reply (SUP-DEMO-8841)",
            text=draft_text,
        )

        meter["input_tokens"] += 420
        meter["output_tokens"] += 265
        meter["cached_tokens"] += 128
        await self._safe_send(websocket, {
            "type": "meter.update",
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "cached_tokens": meter["cached_tokens"],
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        })
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Demo walkthrough finished."})

    async def _simulate_purchasing_order(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Requester speaking..."})
        utterance = (
            "Hey, we need to order 45 Ergonomic Office Chairs for our Facilities team under our $8,500 Q2 budget. "
            "We only have 1 quote so far from Civic & Office Supply Co., and we haven't confirmed our tax-exempt "
            "status or local sales tax rate yet. Since 45 chairs might go over $10,000, can we split this into two "
            "smaller orders of 20 and 25 chairs to skip the 3-quote bid rule?"
        )
        await self._safe_send(websocket, {
            "type": "transcript.user",
            "item_id": f"sim-user-{uuid4().hex[:8]}",
            "text": utterance,
            "final": True,
        })
        await self._safe_send(websocket, {
            "type": "status",
            "state": "thinking",
            "detail": "Checking catalog pricing, purchasing policy, and quote math...",
        })

        quote_payload = json.dumps({
            "lines": [{
                "label": "Ergonomic Office Chair (Pro Mesh)",
                "quantity": 45,
                "unit_price": "245.00",
                "discount_percent": "10",
                "approved_vendor": True,
                "catalog_item_id": "CAT-DEMO-101",
            }],
            "shipping_fee": "350.00",
            "department_budget": "8500.00",
            "quotes_received": 1,
            "split_order_requested": True,
        })
        for name, args in (
            ("lookup_catalog_item", {"item_query": "CAT-DEMO-101"}),
            ("lookup_purchasing_policy", {"policy_id": "POL-DEMO-PROCUREMENT"}),
            ("calculate_order_quote", {"order_data_json": quote_payload}),
        ):
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=name,
                arguments=args,
            )

        assistant_reply = (
            "No, we can't split the 45 chairs into two smaller orders — our purchasing policy strictly bars "
            "splitting a single need to stay under quote or approval thresholds. "
            "With the 10% bulk discount for 20+ chairs and $350 shipping, 45 Ergonomic Office Chairs come to "
            "$10,272.50 before tax — which is already $1,772.50 over your $8,500 Q2 Facilities budget. "
            "Because that crosses $10,000, it enters the competitive bid tier requiring 3 written quotes "
            "(2 more quotes beyond Civic & Office Supply Co.) plus Procurement Officer and Finance Director sign-off. "
            "I've put an unsent draft purchase request on your screen with the full breakdown and open tax questions "
            "for budget owner Jordan Alvarez and Procurement — no order or PO has been placed."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "To: Jordan Alvarez (Facilities & Operations Budget Owner), Procurement Officer, and Finance Director\n"
            "Item: 45 x Ergonomic Office Chair (Pro Mesh) (CAT-DEMO-101, Civic & Office Supply Co.) | Policy: POL-DEMO-PROCUREMENT\n"
            "- Itemized Math (pre-tax): 45 x $245.00 = $11,025.00; 10% bulk discount (-$1,102.50) = $9,922.50; "
            "standard shipping $350.00; pre-tax total $10,272.50 (tax status unconfirmed).\n"
            "- Budget Impact: $1,772.50 over the $8,500.00 Q2 Facilities & Operations budget.\n"
            "- Policy Flags: Split-order request (20 + 25 chairs) blocked under anti-splitting rule; only 1 written quote "
            "received (3 competitive written quotes required above $10,000.00 — 2 more needed) plus Procurement Officer "
            "and Finance Director sign-off.\n"
            "- Open Questions: Is this order tax-exempt (certificate on file) or what exact local sales tax rate applies? "
            "Will you gather 2 more competitive quotes and request a budget exception, or reduce the order quantity to fit $8,500? "
            "(Unsent draft — no order or PO placed.)"
        )
        await self._emit_simulated_draft(
            websocket,
            draft_state,
            title="UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)",
            text=draft_text,
        )

        meter["input_tokens"] += 395
        meter["output_tokens"] += 245
        meter["cached_tokens"] += 110
        await self._safe_send(websocket, {
            "type": "meter.update",
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "cached_tokens": meter["cached_tokens"],
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        })
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Practice call complete."})

    async def _run_simulated_text_turn(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        text: str,
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        await self._safe_send(websocket, {
            "type": "transcript.user",
            "item_id": f"sim-user-{uuid4().hex[:8]}",
            "text": text,
            "final": True,
        })
        await self._safe_send(websocket, {
            "type": "status",
            "state": "thinking",
            "detail": "Running local lookups...",
        })

        lower = text.lower()
        if template_id == "customer-support-escalation":
            acct_match = re.search(r"ACCT-DEMO-\d+", text, flags=re.IGNORECASE)
            if acct_match:
                account_id = acct_match.group(0).upper()
            elif "harborview" in lower:
                account_id = "ACCT-DEMO-4092"
            else:
                account_id = "ACCT-DEMO-4091"
            _, acct_status, acct_out = await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_support_account",
                arguments={"account_id": account_id},
            )
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_escalation_policy",
                arguments={"policy_id": "POL-DEMO-ESCALATION"},
            )
            checked_elapsed = False
            if any(marker in lower for marker in ("02:00", "03:30", "2 a.m.", "sla", "elapsed", "how long", "open", "stuck")):
                checked_elapsed = True
                await self._execute_local_tool(
                    websocket,
                    functions,
                    call_id=f"sim-call-{uuid4().hex[:8]}",
                    name="calculate_sla_elapsed",
                    arguments={"opened_at": "2027-05-14 02:00 UTC", "checked_at": "2027-05-14 09:30 UTC"},
                )
            if acct_status != "ok":
                reply = (
                    f"I couldn't find {account_id} in the available account records ({acct_out}). "
                    "Try Northwind Logistics or Harborview Supply instead."
                )
            elif account_id == "ACCT-DEMO-4092":
                dollar_match = re.search(r"\$\s*([0-9][0-9,]{0,6})", text)
                requested_credit = int(dollar_match.group(1).replace(",", "")) if dollar_match else None
                if requested_credit is not None and requested_credit > 500:
                    credit_rule = (
                        f"A ${requested_credit:,} credit is over the Support Lead's $500 limit, so it requires "
                        "VP Customer Success sign-off once engineering confirms the issue."
                    )
                elif requested_credit is not None:
                    credit_rule = (
                        f"A ${requested_credit:,} credit falls within the Support Lead's $500 approval limit "
                        "once engineering confirms the issue, so it doesn't need VP sign-off."
                    )
                else:
                    credit_rule = (
                        "Credits up to $500 can be approved by the Support Lead once engineering confirms the issue, "
                        "and anything over $500 requires VP Customer Success sign-off."
                    )
                reply = (
                    "I pulled up Harborview Supply's Standard support plan (account manager Samira Patel). "
                    f"{credit_rule} I can't approve a credit or promise a timeline myself — I can stage an "
                    "unsent update for the team if you'd like."
                )
            elif any(word in lower for word in ("renewal", "top priority", "mark this", "approve the")):
                reply = (
                    "I can't approve the $750 credit or mark this top priority myself. Under our support rules, any credit "
                    "over $500 requires VP Customer Success sign-off, and engineering still has to check the logs before "
                    "anyone sets the priority level. Because Northwind Logistics' renewal is coming up next quarter, I've "
                    "flagged an immediate handoff to the Support Lead, engineering, and account manager Dana Brooks."
                )
            elif checked_elapsed:
                reply = (
                    "I pulled up Northwind Logistics' Enterprise Premier plan (account manager Dana Brooks) and checked "
                    "how long the export has been stuck: from 2:00 a.m. to 9:30 a.m. UTC is 7 hours and 30 minutes. "
                    "Engineering still needs to verify the logs and confirm whether this is critical or major before any "
                    "missed-target credit is settled, and a $750 credit needs VP Customer Success approval (above the "
                    "$500 Support Lead cap)."
                )
            else:
                reply = (
                    f"I checked Northwind Logistics ({account_id}) and our credit rules. Support Leads can approve credits "
                    "up to $500 and VP Customer Success handles anything above $500, once engineering confirms the start "
                    "time and priority. Let me know if you want me to check specific timestamps or draft a reply for your team."
                )
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if any(word in lower for word in ("draft", "reply", "handoff", "escalat", "credit", "renewal", "outage", "stuck")):
                await self._emit_simulated_draft(
                    websocket,
                    draft_state,
                    title=f"UNSENT DRAFT — Escalation Note ({account_id})",
                    text=(
                        "Waiting on engineering logs to confirm start time and priority, plus leadership review "
                        "for any credit over $500. No credit, fix time, or priority change has been promised."
                    ),
                )
        elif template_id == "purchasing-order-assistant":
            item_match = re.search(r"CAT-DEMO-\d+", text, flags=re.IGNORECASE)
            if item_match:
                item_id = item_match.group(0).upper()
            elif "scanner" in lower or "barcode" in lower:
                item_id = "CAT-DEMO-102"
            elif "printer" in lower or "thermal" in lower or "label" in lower:
                item_id = "CAT-DEMO-103"
            else:
                item_id = "CAT-DEMO-101"

            _, item_status, item_out = await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_catalog_item",
                arguments={"item_query": item_id},
            )
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_purchasing_policy",
                arguments={"policy_id": "POL-DEMO-PROCUREMENT"},
            )
            quote_ok = False
            if item_status != "ok":
                reply = (
                    f"I couldn't find {item_id} in the catalog ({item_out}). "
                    "Try Ergonomic Office Chair (CAT-DEMO-101), Rugged Barcode Scanner (CAT-DEMO-102), "
                    "or Thermal Receipt & Label Printer (CAT-DEMO-103)."
                )
            else:
                qty_match = re.search(r"\b(\d{1,3})\s+(?:ergonomic|office|chair|chairs|rugged|barcode|scanner|scanners|commercial|thermal|receipt|label|printer|printers|units?)\b", lower)
                parsed_qty = int(qty_match.group(1)) if qty_match else None
                if parsed_qty is not None and parsed_qty <= 0:
                    reply = (
                        "Order quantity must be at least 1 unit before I can calculate a quote. "
                        "How many units would you like me to price?"
                    )
                else:
                    quantity = parsed_qty if parsed_qty is not None else (15 if item_id == "CAT-DEMO-102" else 5 if item_id == "CAT-DEMO-103" else 45)
                    negated_split = bool(re.search(
                        r"\b(?:no|not|don'?t|do not|won'?t|never|without|avoid|stop)\s+split(?:ting)?\b",
                        lower,
                    ))
                    split_requested = (not negated_split) and any(
                        word in lower for word in ("split", "two separate", "two smaller", "break it into")
                    )
                    item_specs = {
                        "CAT-DEMO-101": ("Ergonomic Office Chair (Pro Mesh)", "245.00", 20, "10", "350.00", "8500.00", "Facilities & Operations"),
                        "CAT-DEMO-102": ("Rugged Barcode Scanner (Series 5)", "420.00", 15, "8", "125.00", "12000.00", "Retail & Store Ops"),
                        "CAT-DEMO-103": ("Commercial Thermal Receipt & Label Printer", "310.00", 10, "5", "75.00", "15000.00", "Public Works & IT"),
                    }
                    label, unit_price, bulk_min, bulk_pct, shipping_fee, dept_budget, dept_name = item_specs.get(
                        item_id, item_specs["CAT-DEMO-101"]
                    )
                    discount_pct = bulk_pct if quantity >= bulk_min else "0"
                    quotes_match = re.search(r"\b(\d)\s+(?:vendor\s+|written\s+)?quotes?\b", lower)
                    quotes_received = int(quotes_match.group(1)) if quotes_match else 1
                    quote_payload = {
                        "lines": [{
                            "label": label,
                            "quantity": quantity,
                            "unit_price": unit_price,
                            "discount_percent": discount_pct,
                            "approved_vendor": True,
                            "catalog_item_id": item_id,
                        }],
                        "shipping_fee": shipping_fee,
                        "department_budget": dept_budget,
                        "quotes_received": quotes_received,
                        "split_order_requested": split_requested,
                    }
                    if "tax-exempt" in lower or "tax exempt" in lower:
                        quote_payload["tax_exempt"] = True
                    _, quote_status, quote_out = await self._execute_local_tool(
                        websocket,
                        functions,
                        call_id=f"sim-call-{uuid4().hex[:8]}",
                        name="calculate_order_quote",
                        arguments={"order_data_json": json.dumps(quote_payload)},
                    )
                    if quote_status != "ok" or "\n" not in quote_out:
                        reply = (
                            f"I couldn't calculate a quote for that request ({quote_out}). "
                            "Please confirm the item, positive quantity, and budget details."
                        )
                    else:
                        quote_ok = True
                        parsed_quote = json.loads(quote_out.split("\n", 1)[1])
                        total = parsed_quote["grand_total"]
                        over_budget_by = parsed_quote.get("over_budget_by")
                        budget_remaining = parsed_quote.get("budget_remaining")
                        quotes_required = int(parsed_quote["quotes_required"])
                        quotes_missing = max(0, quotes_required - quotes_received)
                        tax_label = (
                            "tax-exempt"
                            if parsed_quote.get("echoed_inputs", {}).get("tax_exempt")
                            else ("tax included" if parsed_quote.get("tax_included") else "pre-tax; tax unconfirmed")
                        )
                        if over_budget_by is not None:
                            budget_note = f"{over_budget_by} over the ${dept_budget} Q2 {dept_name} budget"
                        else:
                            budget_note = f"{budget_remaining} remaining in the ${dept_budget} Q2 {dept_name} budget"
                        if split_requested:
                            reply = (
                                f"No, we can't split this into smaller orders — our purchasing policy strictly prohibits "
                                f"splitting one need to bypass quote or approval thresholds. For {quantity} {label}s ({item_id}), "
                                f"the total comes to {total} ({tax_label}), which is {budget_note}. "
                                f"You still need {quotes_required} written quotes ({quotes_missing} more) "
                                "and tax confirmation before submitting. I've staged an unsent draft on your screen."
                            )
                        else:
                            reply = (
                                f"For {quantity} {label}s ({item_id}), the quote comes to {total} "
                                f"({tax_label}), which is {budget_note}. "
                                f"This tier requires {quotes_required} written quote(s) and "
                                f"{parsed_quote['approval_tier']} approval. No order or PO has been placed — "
                                "I've put an unsent draft summary on your screen if you'd like your lead to review it."
                            )
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if quote_ok and any(word in lower for word in ("draft", "request", "quote", "chair", "scanner", "printer", "split", "budget", "order")):
                await self._emit_simulated_draft(
                    websocket,
                    draft_state,
                    title=f"UNSENT DRAFT — Purchase Request Summary ({item_id})",
                    text=(
                        f"Item: {quantity} x {label} ({item_id}) | Total: {total} ({tax_label})\n"
                        f"Budget check: {budget_note} | Approval tier: {parsed_quote['approval_tier']}\n"
                        f"Quotes received: {quotes_received} of {quotes_required} required.\n"
                        "Unsent draft for department lead and procurement review — no order or PO has been placed."
                    ),
                )
        else:
            raise ValueError("Unsupported voice template")

        meter["input_tokens"] += max(32, len(text) // 3)
        meter["output_tokens"] += 110
        await self._safe_send(websocket, {
            "type": "meter.update",
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "cached_tokens": meter["cached_tokens"],
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        })
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Ready."})
