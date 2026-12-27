"""Offline unit tests for hosted-agents/knowledge_index.py two-tier swappable corpus CLI."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from urllib import error as urllib_error

import knowledge_index


class _FakeResponse:
    def __init__(self, body: dict | None, status: int = 200):
        self.status = status
        self._raw = b"" if body is None else json.dumps(body).encode("utf-8")

    def read(self, _limit: int = -1) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class KnowledgeIndexTests(unittest.TestCase):
    def test_all_industry_packs_have_valid_schema_unique_ids_and_two_tiers(self):
        industries = knowledge_index.list_industries()
        self.assertEqual(
            industries,
            ("cross-sector", "healthcare", "finserv", "public-sector", "manufacturing"),
        )
        expected_fields = set(knowledge_index.EXPECTED_FIELD_TYPES)
        for industry in industries:
            with self.subTest(industry=industry):
                pack = knowledge_index.get_industry_pack(industry)
                self.assertTrue(pack["version"].startswith("sample-"))
                self.assertGreaterEqual(len(pack["general"]), 4)
                self.assertGreaterEqual(len(pack["restricted"]), 2)
                seen_ids = set()
                for doc in pack["general"]:
                    self.assertEqual(set(doc.keys()), expected_fields)
                    self.assertEqual(doc["classification"], "Internal")
                    self.assertTrue(doc["version"].startswith("sample-"))
                    self.assertLessEqual(len(doc["content"]), 2000)
                    self.assertNotIn(doc["id"], seen_ids)
                    seen_ids.add(doc["id"])
                for doc in pack["restricted"]:
                    self.assertEqual(set(doc.keys()), expected_fields)
                    self.assertEqual(doc["classification"], "Restricted")
                    self.assertTrue(doc["version"].startswith("sample-"))
                    self.assertLessEqual(len(doc["content"]), 2000)
                    self.assertNotIn(doc["id"], seen_ids)
                    seen_ids.add(doc["id"])

    def test_offline_plan_cli_succeeds_without_azure_access(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = knowledge_index.main(["plan", "--industry", "healthcare", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["action"], "plan")
        self.assertFalse(payload["mutates_azure"])
        self.assertEqual(payload["industry"], "healthcare")
        self.assertEqual([tier["classification"] for tier in payload["tiers"]], ["Internal", "Restricted"])
        self.assertEqual(payload["tiers"][1]["authorized_templates"], ["finance-contract-control"])

    def test_mutating_commands_require_confirm_and_endpoint(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = knowledge_index.main([
                "load",
                "--search-endpoint",
                "https://srch-demo.search.windows.net",
                "--industry",
                "finserv",
            ])
        self.assertEqual(code, 2)
        self.assertIn("--confirm", err.getvalue())

        err2 = io.StringIO()
        with redirect_stderr(err2):
            code2 = knowledge_index.main(["verify"])
        self.assertEqual(code2, 2)

        with self.assertRaises(ValueError):
            knowledge_index.build_index_plan(general_index="same", restricted_index="same")

    def test_load_verify_remove_lifecycle_and_safety_guards_with_fake_search(self):
        indexes: dict[str, dict] = {}
        docs_store: dict[str, dict[str, dict]] = {}

        def fake_opener(req, timeout=30.0):
            url = req.full_url
            method = req.get_method()
            self.assertEqual(req.get_header("Authorization"), "Bearer fake-token")
            path = url.split(".search.windows.net", 1)[1].split("?", 1)[0]
            index_name = path.split("('", 1)[1].split("')", 1)[0]
            if path.endswith(f"/indexes('{index_name}')"):
                if method == "GET":
                    if index_name not in indexes:
                        raise urllib_error.HTTPError(url, 404, "Not Found", {}, None)
                    return _FakeResponse(indexes[index_name])
                if method == "PUT":
                    indexes[index_name] = json.loads(req.data.decode("utf-8"))
                    docs_store.setdefault(index_name, {})
                    return _FakeResponse(indexes[index_name], status=201)
                if method == "DELETE":
                    indexes.pop(index_name, None)
                    docs_store.pop(index_name, None)
                    return _FakeResponse(None, status=204)
            if path.endswith("/docs/search"):
                rows = list(docs_store.get(index_name, {}).values())
                return _FakeResponse({"@odata.count": len(rows), "value": rows})
            if path.endswith("/docs/index"):
                batch = json.loads(req.data.decode("utf-8"))["value"]
                bucket = docs_store.setdefault(index_name, {})
                for item in batch:
                    action = item["@search.action"]
                    if action == "delete":
                        bucket.pop(item["id"], None)
                    else:
                        doc = {k: v for k, v in item.items() if k != "@search.action"}
                        bucket[doc["id"]] = doc
                return _FakeResponse({"value": []})
            raise AssertionError(f"Unexpected request: {method} {path}")

        loaded = knowledge_index.load_pack(
            search_endpoint="https://srch-demo.search.windows.net",
            industry="manufacturing",
            wait_seconds=1,
            token_provider=lambda: "fake-token",
            opener=fake_opener,
        )
        self.assertEqual(loaded["verification"]["status"], "verified")
        self.assertIn("KB-MFG-001", docs_store["policy-guidance"])
        self.assertIn("KB-MFG-R01", docs_store["finance-restricted"])

        # Non-sample document triggers safety guard refusal.
        docs_store["policy-guidance"]["REAL-001"] = {"id": "REAL-001", "version": "prod-v1"}
        with self.assertRaisesRegex(RuntimeError, "non-sample"):
            knowledge_index.remove_pack(
                search_endpoint="https://srch-demo.search.windows.net",
                token_provider=lambda: "fake-token",
                opener=fake_opener,
            )
        docs_store["policy-guidance"].pop("REAL-001")

        removed = knowledge_index.remove_pack(
            search_endpoint="https://srch-demo.search.windows.net",
            token_provider=lambda: "fake-token",
            opener=fake_opener,
        )
        self.assertEqual([t["status"] for t in removed["tiers"]], ["index_deleted", "index_deleted"])
        self.assertEqual(indexes, {})


if __name__ == "__main__":
    unittest.main()
