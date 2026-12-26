import json
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

WORKBENCH = Path(__file__).resolve().parents[1]
if str(WORKBENCH) not in sys.path:
    sys.path.insert(0, str(WORKBENCH))

from app import Settings  # noqa: E402
from .availability_fixture import create_app_with_enabled_builtins as create_app
from history import Conversation, Source  # noqa: E402
from tool_receipts import (  # noqa: E402
    MAX_SOURCES,
    execution_receipts,
    extract_sources,
    merge_sources,
)


class SourcesExtractionTests(unittest.TestCase):
    def test_extract_knowledge_sources_internal_and_restricted(self):
        payload = {
            "query": "executive variance override",
            "index_name": "policy-guidance",
            "matches": [
                {
                    "source_id": "KB-FIN-001",
                    "title": "Invoice Variance Thresholds",
                    "domain": "finance",
                    "classification": "Internal",
                    "index_name": "policy-guidance",
                    "effective_date": "2026-01-15",
                    "excerpt": "Variances up to 5% require manager approval.",
                    "score": 0.91,
                },
                {
                    "source_id": "KB-FIN-R01",
                    "title": "Executive Variance Override & Dual-Signature Thresholds",
                    "domain": "finance",
                    "classification": "Restricted",
                    "index_name": "finance-restricted",
                    "effective_date": "2026-02-01",
                    "excerpt": "Overrides above $50,000 require Controller and VP Finance dual sign-off.",
                    "score": 0.96,
                },
                # Duplicate source_id + index_name should be deduplicated
                {
                    "source_id": "KB-FIN-R01",
                    "title": "Duplicate",
                    "classification": "Restricted",
                    "index_name": "finance-restricted",
                },
            ],
        }
        tool_result = json.dumps({
            "status": "succeeded",
            "agent": "finance-contract-control-agent",
            "output": "Retrieved 2 policy matches.\n" + json.dumps(payload, sort_keys=True),
        })
        output = [
            {"type": "function_call", "call_id": "call-1", "name": "search_policy_guidance"},
            {"type": "function_call_output", "call_id": "call-1", "output": tool_result},
        ]
        receipts = execution_receipts(
            output,
            {"search_policy_guidance": "finance-contract-control-agent"},
        )
        sources = extract_sources(output, receipts)
        self.assertEqual(len(sources), 2)
        self.assertEqual(sources[0]["kind"], "knowledge")
        self.assertEqual(sources[0]["source_id"], "KB-FIN-001")
        self.assertEqual(sources[0]["classification"], "Internal")
        self.assertEqual(sources[0]["index_name"], "policy-guidance")
        self.assertEqual(sources[0]["effective_date"], "2026-01-15")
        self.assertEqual(sources[1]["source_id"], "KB-FIN-R01")
        self.assertEqual(sources[1]["classification"], "Restricted")
        self.assertEqual(sources[1]["index_name"], "finance-restricted")

    def test_extract_web_citations_validates_http_urls_only(self):
        output = [
            {
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "search",
                    "query": "internal-secret-query-never-shown",
                    "sources": [
                        {"url": "https://learn.microsoft.com/en-us/azure/ai-foundry/", "title": "Microsoft Foundry"},
                        {"url": "javascript:alert(1)", "title": "XSS"},
                    ],
                },
            },
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Foundry supports GA web search.",
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": "https://learn.microsoft.com/en-us/azure/ai-foundry/",
                                "title": "Microsoft Foundry Docs",
                                "snippet": "Official documentation.",
                            },
                            {
                                "type": "url_citation",
                                "url": "https://azure.microsoft.com/pricing/",
                                "title": "Azure Pricing",
                            },
                            {
                                "type": "url_citation",
                                "url": "data:text/html,<script>alert(1)</script>",
                                "title": "Bad data URI",
                            },
                            {
                                "type": "url_citation",
                                "url": "file:///etc/passwd",
                                "title": "Bad file URI",
                            },
                        ],
                    }
                ],
            },
        ]
        sources = extract_sources(output, [])
        self.assertEqual(len(sources), 2)
        urls = [s["url"] for s in sources]
        self.assertEqual(
            urls,
            [
                "https://learn.microsoft.com/en-us/azure/ai-foundry/",
                "https://azure.microsoft.com/pricing/",
            ],
        )
        self.assertEqual(sources[0]["kind"], "web")
        self.assertEqual(sources[0]["domain"], "learn.microsoft.com")
        # Internal query is never leaked into any source field
        self.assertNotIn("internal-secret-query-never-shown", json.dumps(sources))

    def test_web_search_call_without_annotations_records_clean_fallback(self):
        output = [
            {
                "type": "web_search_call",
                "status": "completed",
                "action": {"type": "search", "query": "private internal prompt"},
            },
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "Summary.", "annotations": []}],
            },
        ]
        sources = extract_sources(output, [])
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["kind"], "web")
        self.assertEqual(sources[0]["title"], "Public web search")
        self.assertNotIn("url", sources[0])
        self.assertNotIn("private internal prompt", json.dumps(sources))

    def test_verified_tool_receipts_produce_concise_summaries_and_skip_unverified(self):
        receipts = [
            {
                "tool": "lookup_support_account",
                "call_id": "c1",
                "verified": True,
                "agent": "customer-support-escalation-agent",
                "output": (
                    "Looked up customer account ACCT-4091.\n"
                    + json.dumps({"customer_id": "ACCT-4091", "status": "Enterprise", "risk_level": "high"})
                ),
            },
            {
                "tool": "unverified_tool",
                "call_id": "c2",
                "verified": False,
                "agent": None,
                "output": None,
            },
        ]
        sources = extract_sources([], receipts)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["kind"], "tool")
        self.assertEqual(sources[0]["tool"], "lookup_support_account")
        self.assertEqual(sources[0]["title"], "Lookup support account")
        self.assertIn("ACCT-4091", sources[0]["excerpt"])
        self.assertNotIn("{", sources[0]["excerpt"])

    def test_merge_sources_deduplicates_and_caps(self):
        group_a = [{"kind": "knowledge", "source_id": f"KB-{i}", "title": f"Doc {i}", "classification": "Internal"} for i in range(25)]
        group_b = [{"kind": "knowledge", "source_id": f"KB-{i}", "title": f"Doc {i}", "classification": "Internal"} for i in range(20, 45)]
        merged = merge_sources([group_a, group_b])
        self.assertEqual(len(merged), MAX_SOURCES)

    def test_history_model_preserves_sources_and_keeps_backward_compatibility(self):
        legacy = Conversation.model_validate({
            "agent_id": "finance-contract-control",
            "turns": [
                {
                    "question": "Check policy",
                    "result": {
                        "request_id": "req-1",
                        "agent": "finance-contract-control-agent",
                        "text": "Checked.",
                        "receipts": [],
                        "elapsed_ms": 120,
                    },
                }
            ],
        })
        self.assertIsNone(legacy.turns[0].result.sources)

        with_sources = Conversation.model_validate({
            "agent_id": "finance-contract-control",
            "turns": [
                {
                    "question": "Check restricted policy",
                    "result": {
                        "request_id": "req-2",
                        "agent": "finance-contract-control-agent",
                        "text": "Dual signature required.",
                        "receipts": [],
                        "sources": [
                            {
                                "kind": "knowledge",
                                "title": "Executive Variance Override",
                                "source_id": "KB-FIN-R01",
                                "classification": "Restricted",
                                "index_name": "finance-restricted",
                            },
                            {
                                "kind": "web",
                                "title": "Microsoft Foundry",
                                "url": "https://learn.microsoft.com/azure/ai-foundry/",
                                "domain": "learn.microsoft.com",
                            },
                        ],
                        "elapsed_ms": 200,
                    },
                }
            ],
        })
        self.assertEqual(len(with_sources.turns[0].result.sources), 2)
        self.assertEqual(with_sources.turns[0].result.sources[0].classification, "Restricted")

        with self.assertRaises(ValidationError):
            Source.model_validate({
                "kind": "web",
                "title": "Invalid link",
                "url": "javascript:alert(1)",
            })


class _FakeGateway:
    def __init__(self, output, text):
        self._output = output
        self._text = text

    async def review(self, agent, prompt, thread=None, usage=None, on_event=None):
        if usage is not None:
            usage.append({
                "input_tokens": 10,
                "output_tokens": 20,
                "total_tokens": 30,
                "cached_tokens": 0,
                "reasoning_tokens": 0,
                "reported_model": "gpt-4.1-mini",
                "model_status": "reported",
            })
        if on_event is not None:
            await on_event({"type": "delta", "text": self._text})
        return "completed", self._text, self._output


class SourcesEndpointTests(unittest.TestCase):
    def _make_app(self, output, text, **extra_settings):
        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("workbench.example",),
            origins=("https://workbench.example",),
            **extra_settings,
        )
        return TestClient(
            create_app(settings, _FakeGateway(output, text)),
            base_url="https://workbench.example",
        )

    def test_json_and_sse_review_responses_include_sources(self):
        output = [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Foundry GA Web Search is active.",
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": "https://learn.microsoft.com/en-us/azure/ai-foundry/",
                                "title": "Microsoft Foundry",
                            }
                        ],
                    }
                ],
            }
        ]
        client = self._make_app(output, "Foundry GA Web Search is active.")
        headers = {
            "Origin": "https://workbench.example",
            "X-Workbench-Request": "1",
        }

        # JSON response
        resp = client.post(
            "/api/reviews",
            json={"agent_id": "document-intake", "input": "Summarize Foundry web search"},
            headers={**headers, "Accept": "application/json"},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(len(body["sources"]), 1)
        self.assertEqual(body["sources"][0]["kind"], "web")
        self.assertEqual(body["sources"][0]["domain"], "learn.microsoft.com")

        # SSE done payload
        sse = client.post(
            "/api/reviews",
            json={"agent_id": "document-intake", "input": "Summarize Foundry web search"},
            headers={**headers, "Accept": "text/event-stream"},
        )
        self.assertEqual(sse.status_code, 200)
        done_payload = None
        lines = sse.text.splitlines()
        for idx, line in enumerate(lines):
            if line == "event: done" and idx + 1 < len(lines) and lines[idx + 1].startswith("data: "):
                done_payload = json.loads(lines[idx + 1][len("data: "):])
        self.assertIsNotNone(done_payload)
        self.assertEqual(len(done_payload["sources"]), 1)
        self.assertEqual(done_payload["sources"][0]["url"], "https://learn.microsoft.com/en-us/azure/ai-foundry/")

    def test_config_exposes_web_search_and_knowledge_tiers(self):
        client = self._make_app(
            [],
            "ok",
            knowledge_search_index="policy-general",
            knowledge_search_restricted_index="finance-restricted",
            document_assistant_web_search_enabled=True,
            document_assistant_web_search_allowed_domains=("learn.microsoft.com", "sec.gov"),
        )
        cfg = client.get("/api/config").json()
        self.assertEqual(
            cfg["web_search"],
            {
                "document_assistant_enabled": True,
                "allowed_domains": ["learn.microsoft.com", "sec.gov"],
            },
        )
        self.assertEqual(cfg["mcp"]["knowledge_tiers"]["general"]["classification"], "Internal")
        self.assertEqual(cfg["mcp"]["knowledge_tiers"]["restricted"]["classification"], "Restricted")
        self.assertEqual(cfg["mcp"]["knowledge_tiers"]["restricted"]["index"], "finance-restricted")


if __name__ == "__main__":
    unittest.main()
