import asyncio
import json
import logging
import re
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from azure.cosmos.exceptions import CosmosHttpResponseError
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from entra_auth import SHARED_WORKSPACE, document_owned_by, owner_workspace
from model_budget import estimate_input_tokens
from request_guard import (
    MAX_REQUEST_BYTES, RateGate, RequestRejected, api_error, cosmos_failure, is_content_filter_error,
    read_json_body, record_request_failure, request_allowed,
)
from reviews import Evidence, ReviewInput, review_prompt, validate_result

LOGGER = logging.getLogger("uvicorn.error")

# Allow the admission write, final write, and shutdown to finish before recovery.
RECOVERY_GRACE_SECONDS = 90
LEGACY_TIMEOUT_SECONDS = 180
REVIEW_ID = re.compile(r"review-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class ReviewRuns:
    def __init__(self, settings, registry, store, gateway, receipts, model_gate, budgets=None):
        self.settings, self.registry, self.store = settings, registry, store
        self.gateway, self.receipts, self.model_gate, self.budgets = gateway, receipts, model_gate, budgets
        self.tasks = {}
        self.router = APIRouter()
        self.router.add_api_route("/api/review-runs", self.handle, methods=["GET", "POST"])
        self.router.add_api_route("/api/review-runs/{identifier}", self.handle, methods=["GET"])
        self.router.add_api_route("/api/review-runs/{identifier}/{action}", self.handle, methods=["POST"])
        self.read_gate = RateGate(120, 4)

    @property
    def entra_enabled(self):
        return self.settings.mode == "private" and self.settings.entra_auth.enabled

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def storage(self, operation):
        async with asyncio.timeout(25):
            return await operation

    def public_status(self, document):
        if document["status"] == "running" and document["id"] not in self.tasks:
            deadline = document.get("recovery_after")
            if deadline:
                recovery_after = datetime.fromisoformat(deadline)
            else:
                recovery_after = datetime.fromisoformat(document["updated_at"]) + timedelta(
                    seconds=LEGACY_TIMEOUT_SECONDS + RECOVERY_GRACE_SECONDS)
            if datetime.now(timezone.utc) >= recovery_after:
                return "interrupted"
        return document["status"]

    def public(self, document):
        result = {key: deepcopy(document[key]) for key in (
            "id", "title", "agent_id", "criteria", "evidence", "status", "runs", "updated_at", "_etag")}
        result["status"] = self.public_status(document)
        return result

    def error(self, request, status, code):
        return api_error(request, status, code, retry_after=60 if status == 429 else None)

    async def handle(self, request: Request, identifier: str | None = None, action: str | None = None):
        if not request_allowed(request, self.settings.origins):
            return self.error(request, 403, "request_not_allowed")
        if self.settings.mode == "preview" or self.store is None:
            return self.error(request, 503, "reviews_disabled")
        principal = None
        if self.entra_enabled:
            principal = self.settings.entra_auth.authenticated_principal(request)
            if principal is None:
                return self.error(request, 403, "entra_signin_required")
        if identifier and not REVIEW_ID.fullmatch(identifier):
            return self.error(request, 400, "invalid_review")
        if action not in {None, "execute", "resume", "evidence"}:
            return self.error(request, 404, "not_found")
        if not self.read_gate.try_admit():
            return self.error(request, 429, "reviews_busy")
        try:
            async with self.read_gate.slots, asyncio.timeout(35):
                return await self.dispatch(request, identifier, action, principal)
        except (ValidationError, ValueError):
            return self.error(request, 400, "invalid_review")
        except RequestRejected as problem:
            return self.error(request, problem.status, problem.code)
        except CosmosHttpResponseError as problem:
            return cosmos_failure(request, problem, missing="not_found", changed="review_changed", unavailable="reviews_unavailable")
        except TimeoutError as problem:
            record_request_failure(request, problem, "cosmos")
            return self.error(request, 504, "reviews_timeout")
        except Exception as problem:
            record_request_failure(request, problem, "cosmos")
            return self.error(request, 503, "reviews_unavailable")

    async def dispatch(self, request, identifier, action, principal):
        if request.method == "GET" and not identifier:
            return await self.list_page(request, principal)
        if identifier:
            document = (
                await self.store.get(identifier, partition_key=owner_workspace(principal.principal_id))
                if principal is not None
                else await self.store.get(identifier)
            )
            if (
                not isinstance(document, dict)
                or document.get("kind") != "review"
                or (principal is not None and not document_owned_by(document, principal.principal_id))
                or (principal is None and document.get("workspace", SHARED_WORKSPACE) != SHARED_WORKSPACE)
                or document["agent_id"] not in self.registry
            ):
                return self.error(request, 404, "not_found")
        else:
            document = None
        if request.method == "GET":
            return self.public(document)
        if document and request.headers.get("if-match") != document["_etag"]:
            return self.error(request, 409, "review_changed")
        body = None
        if action != "execute":
            body = await read_json_body(request, MAX_REQUEST_BYTES)
        if action in {"execute", "resume"}:
            return await self.start(request, identifier, document, body, recovering=action == "resume")
        if action == "evidence":
            return await self.add_evidence(request, document, body)
        return await self.create(request, body, principal)

    async def list_page(self, request, principal):
        cursor = request.query_params.get("cursor")
        if cursor and len(cursor) > 8192:
            return self.error(request, 400, "invalid_cursor")
        page = (
            await self.store.list_reviews(self.registry, cursor, owner_id=principal.principal_id)
            if principal is not None
            else await self.store.list_reviews(self.registry, cursor)
        )
        return {**page, "items": [
            {**{key: item[key] for key in ("id", "title", "agent_id", "updated_at")},
             "status": self.public_status(item)} for item in page["items"]]}

    def snapshot(self, request, identifier, document, body, recovering):
        """Return (input snapshot, previous run) for a start or resume, or an error response."""
        previous = document["runs"][-1] if document["runs"] else None
        if not recovering:
            if document["status"] != "draft" or len(document["runs"]) >= 4:
                return self.error(request, 409, "review_not_runnable"), None
            return {key: deepcopy(document[key]) for key in ("title", "agent_id", "criteria", "evidence")}, None
        if (self.public_status(document) != "interrupted" or identifier in self.tasks
                or not previous or not isinstance(previous.get("input"), dict)
                or len(document["runs"]) >= 4):
            return self.error(request, 409, "review_not_resumable"), None
        confirmation = json.loads(body)
        if (not isinstance(confirmation, dict) or set(confirmation) != {"confirm_cost"}
                or confirmation["confirm_cost"] is not True):
            return self.error(request, 400, "recovery_confirmation_required"), None
        snapshot = ReviewInput.model_validate(previous["input"]).model_dump()
        if snapshot["agent_id"] != document["agent_id"]:
            return self.error(request, 409, "review_not_resumable"), None
        return snapshot, previous

    async def start(self, request, identifier, document, body, recovering):
        snapshot, previous = self.snapshot(request, identifier, document, body, recovering)
        if isinstance(snapshot, JSONResponse):
            return snapshot
        if not self.model_gate.try_admit():
            return self.error(request, 429, "busy")
        deployment = self.registry[document["agent_id"]].get("model")
        prompt = review_prompt(ReviewInput.model_validate(snapshot))
        wait = (self.budgets.try_admit(deployment, None, input_tokens=estimate_input_tokens(prompt))
                if self.budgets is not None else 0)
        if wait:
            LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                    "template_id": None, "retry_after": wait}))
            return api_error(request, 429, "busy", retry_after=wait)
        await self.model_gate.slots.acquire()
        try:
            if recovering:
                previous["error"] = "execution_interrupted"
                if not any(event["name"] == "interrupted" for event in previous["events"]):
                    previous["events"].append({"name": "interrupted", "at": timestamp()})
            document["status"] = "running"
            document["updated_at"] = timestamp()
            document["recovery_after"] = (
                datetime.now(timezone.utc)
                + timedelta(seconds=self.settings.timeout + RECOVERY_GRACE_SECONDS)
            ).isoformat()
            document["runs"].append({"id": str(uuid4()), "started_at": timestamp(),
                                     "events": [{"name": "review_recovery_requested" if recovering else "review_started",
                                                 "at": timestamp()}],
                                     "input": snapshot,
                                     **({"resumed_from": previous["id"]} if recovering else {})})
            saved = await self.store.replace(document, document["_etag"])
            self.tasks[identifier] = asyncio.create_task(self.execute(saved))
        except BaseException:
            self.model_gate.slots.release()
            raise
        return JSONResponse(self.public(saved), status_code=202)

    async def add_evidence(self, request, document, body):
        if document["status"] != "waiting_input" or len(document["runs"]) >= 4:
            return self.error(request, 409, "review_not_waiting")
        source = Evidence.model_validate_json(body)
        review = ReviewInput.model_validate({key: document[key] for key in ("title", "agent_id", "criteria", "evidence")})
        review = ReviewInput.model_validate({**review.model_dump(), "evidence": [*review.model_dump()["evidence"], source.model_dump()]})
        document.update(evidence=review.model_dump()["evidence"], status="draft", updated_at=timestamp())
        return self.public(await self.store.replace(document, document["_etag"]))

    async def create(self, request, body, principal=None):
        review = ReviewInput.model_validate_json(body)
        if review.agent_id not in self.registry:
            return self.error(request, 400, "invalid_agent")
        ownership = (
            {
                "workspace": owner_workspace(principal.principal_id),
                "owner_id": principal.principal_id,
                "created_by": principal.created_by_record(),
            }
            if principal is not None
            else {"workspace": SHARED_WORKSPACE}
        )
        document = {**review.model_dump(), "id": "review-" + str(uuid4()), "kind": "review",
                    **ownership, "status": "draft", "runs": [], "updated_at": timestamp(), "ttl": 2592000}
        return JSONResponse(self.public(await self.store.create(document)), status_code=201)

    async def execute(self, document):
        started = time.monotonic()
        run = document["runs"][-1]
        agent = self.registry[document["agent_id"]]
        try:
            review = ReviewInput.model_validate(run["input"])
            async with asyncio.timeout(self.settings.timeout):
                status, text, output = await self.gateway.review(agent, review_prompt(review))
            if status != "completed" or not isinstance(text, str) or len(text.encode("utf-8")) > 100000 or len(json.dumps(output).encode()) > 524288:
                raise ValueError("Invalid response")
            receipts = self.receipts(output, agent["tools"])
            if len(receipts) > 32 or (agent["tools"] and (not receipts or any(not receipt["verified"] for receipt in receipts))):
                raise ValueError("Missing verified specialist execution")
            run["receipts"] = [{key: receipt[key] for key in ("tool", "call_id", "agent", "verified")} for receipt in receipts]
            if receipts:
                run["events"].append({"name": "specialist_receipts_checked", "at": timestamp()})
            run["result"] = validate_result(text, review)
            run["events"].append({"name": "citations_checked", "at": timestamp()})
            document["status"] = "waiting_input" if run["result"]["questions"] else "completed"
        except asyncio.CancelledError:
            document["status"] = "interrupted"
            run["error"] = "execution_interrupted"
        except TimeoutError:
            document["status"] = "failed"
            run["error"] = "agent_timeout"
        except (ValueError, ValidationError):
            document["status"] = "failed"
            run["error"] = "invalid_agent_result"
        except Exception as problem:
            # The type separates a code bug from a real outage; the message may hold submitted content or URLs.
            LOGGER.error(json.dumps({"event": "review_execution_error", "review_id": document["id"],
                                     "error_type": type(problem).__name__}))
            document["status"] = "failed"
            run["error"] = "content_filtered" if is_content_filter_error(problem) else "agent_unavailable"
        finally:
            run["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            run["events"].append({"name": document["status"], "at": timestamp()})
            document["updated_at"] = timestamp()
            try:
                await self.storage(self.store.replace(document, document["_etag"]))
            except Exception as problem:
                LOGGER.warning(json.dumps({"event": "review_persistence_failed", "review_id": document["id"],
                                           "error_type": type(problem).__name__}))
            else:
                LOGGER.info(json.dumps({"event": "review_execution", "review_id": document["id"],
                                        "status": document["status"], "elapsed_ms": run["elapsed_ms"]}))
            finally:
                self.tasks.pop(document["id"], None)
                self.model_gate.slots.release()