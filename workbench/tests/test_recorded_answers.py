import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from httpx import ASGITransport, AsyncClient

from agent_creation import CreationSettings
from app import Settings, create_app
from log_capture import CapturedLabLogs
from recorded_answers import DOCS_URL, PATH, label, load_recorded_answers, recorded_answers_router

ROOT = Path(__file__).resolve().parents[2]
FLAGSHIPS = {
    "customer-support-escalation",
    "finance-contract-control",
    "purchasing-order-assistant",
    "document-intake",
}
ENDPOINT = "https://fictional.services.ai.azure.com/api/projects/lab"


def entry(**changes):
    return {
        "template_id": "document-intake",
        "case_id": "document-intake-sample-policy-qa",
        "recorded_on": "2026-12-10",
        "model": "fictional-model",
        "text": "Illustrative recorded answer.",
        **changes,
    }


def write(folder, data):
    path = Path(folder) / "recorded_answers.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class LoadTests(unittest.TestCase):
    def test_the_checked_in_file_holds_the_four_flagship_examples(self):
        self.assertEqual(set(load_recorded_answers()), FLAGSHIPS)

    def test_the_label_says_it_is_recorded_and_that_no_model_was_called(self):
        self.assertEqual(
            label("2026-12-19", "gpt-5.4-mini"),
            "Recorded answer from a live run on 2026-12-19 (served by gpt-5.4-mini). No model was called.",
        )

    def test_the_docs_link_points_at_a_page_in_this_repository(self):
        prefix = "https://github.com/michael-rechani/foundry-agent-accelerator/blob/main/"
        self.assertTrue(DOCS_URL.startswith(prefix))
        self.assertTrue((ROOT / DOCS_URL.removeprefix(prefix)).is_file())

    def test_a_bad_file_stops_the_lab_instead_of_mislabelling_an_answer(self):
        bad = {
            "wrong version": {"schema_version": 2, "answers": []},
            "no answers list": {"schema_version": 1},
            "extra key": {"schema_version": 1, "answers": [{**entry(), "prompt": "x"}]},
            "missing key": {"schema_version": 1, "answers": [{k: v for k, v in entry().items() if k != "model"}]},
            "unknown agent": {"schema_version": 1, "answers": [entry(template_id="not-an-agent")]},
            "repeated agent": {"schema_version": 1, "answers": [entry(), entry()]},
            "impossible date": {"schema_version": 1, "answers": [entry(recorded_on="2026-02-31")]},
            "no model": {"schema_version": 1, "answers": [entry(model="")]},
            "model with spaces": {"schema_version": 1, "answers": [entry(model="a model")]},
            "empty text": {"schema_version": 1, "answers": [entry(text="  ")]},
            "no case": {"schema_version": 1, "answers": [entry(case_id="")]},
        }
        for name, data in bad.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
                load_recorded_answers(write(folder, data))

    def test_the_checked_in_file_holds_only_answers_and_their_labels(self):
        data = json.loads(PATH.read_text(encoding="utf-8"))
        for item in data["answers"]:
            self.assertEqual(set(item), {"template_id", "case_id", "recorded_on", "model", "text"})


class RecordedAnswerRouteTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def client(self, settings, gateway=None):
        return AsyncClient(
            transport=ASGITransport(app=create_app(settings, gateway)),
            base_url="http://localhost", headers={"X-Workbench-Request": "1"},
        )

    def preview(self):
        return Settings("preview", "", ("localhost",), ("http://localhost",), unfinished_agents=True)

    async def test_preview_serves_the_recorded_answer_with_its_label_and_calls_no_model(self):
        gateway = AsyncMock()
        async with self.client(self.preview(), gateway) as client:
            for template_id, recorded in load_recorded_answers().items():
                with self.subTest(template_id):
                    response = await client.get(f"/api/recorded-answers/{template_id}")
                    self.assertEqual(response.status_code, 200, response.text)
                    body = response.json()
                    self.assertEqual(body["text"], recorded["text"])
                    self.assertEqual(body["template_id"], template_id)
                    self.assertEqual(body["label"], label(recorded["recorded_on"], recorded["model"]))
                    self.assertEqual(body["docs_url"], DOCS_URL)
        gateway.review.assert_not_called()
        self.assertEqual([call for call in gateway.mock_calls if not call[0].startswith("__")], [])

    async def test_a_template_with_no_recorded_answer_is_a_plain_404(self):
        async with self.client(self.preview()) as client:
            response = await client.get("/api/recorded-answers/not-an-agent")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"], "no_recorded_answer")

    async def test_the_lab_header_and_an_allowed_origin_are_required(self):
        async with self.client(self.preview()) as client:
            for headers in ({"X-Workbench-Request": ""}, {"Origin": "https://untrusted.test"}):
                with self.subTest(headers):
                    response = await client.get("/api/recorded-answers/document-intake", headers=headers)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["error"], "request_not_allowed")

    async def test_a_deployed_lab_has_no_recorded_answer_route(self):
        private = Settings(
            "private", ENDPOINT, ("lab.test",), ("https://lab.test",),
            creation=CreationSettings(True, "test-model", "0" * 64, max_agents=2), unfinished_agents=True,
        )
        self.assertEqual(recorded_answers_router(private).routes, [])
        self.assertNotEqual(recorded_answers_router(self.preview()).routes, [])
        async with AsyncClient(
            transport=ASGITransport(app=create_app(private, AsyncMock()), raise_app_exceptions=False),
            base_url="https://lab.test", headers={"X-Workbench-Request": "1", "Origin": "https://lab.test"},
        ) as client:
            response = await client.get("/api/recorded-answers/document-intake")
            self.assertNotEqual(response.status_code, 200)
            self.assertNotIn("Recorded answer", response.text)


if __name__ == "__main__":
    unittest.main()
