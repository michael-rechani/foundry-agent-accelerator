import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import check_model_retirements as check  # noqa: E402

TODAY = dt.date(2026, 12, 26)

DEPLOYMENTS = [
    {
        "name": "model-router",
        "properties": {
            "model": {"format": "OpenAI", "name": "model-router", "version": "2025-11-18"},
            "routing": {"mode": "balanced", "models": [
                {"format": "OpenAI", "name": "gpt-5", "version": "2025-08-07"},
                {"format": "OpenAI", "name": "gpt-4.1", "version": "2025-04-14"},
                {"format": "xAI", "name": "grok-new", "version": "1"},
            ]},
        },
    },
    {"name": "judge", "properties": {"model": {"format": "OpenAI", "name": "gpt-4o", "version": "2024-05-13"}}},
]


def model(fmt, name, version, retires, default=True):
    return {"format": fmt, "name": name, "version": version, "isDefaultVersion": default,
            "lifecycleStatus": "GenerallyAvailable", "deprecation": {"inference": retires}}


CATALOG = [
    model("OpenAI", "model-router", "2025-11-18", "2027-05-20T00:00:00Z", default=False),
    model("OpenAI", "model-router", "2026-06-01", "2028-01-01T00:00:00Z"),
    model("OpenAI", "GPT-5", "2025-08-07", "2027-02-09T00:00:00Z"),
    model("OpenAI", "gpt-4.1", "2025-04-14", "2027-04-14T00:00:00Z"),
    model("OpenAI", "gpt-4o", "2024-05-13", "2026-12-01T00:00:00Z"),
]


class AssessTests(unittest.TestCase):
    def findings(self, warn_days=90):
        return {f["model"]: f for f in check.assess(DEPLOYMENTS, CATALOG, TODAY, warn_days)}

    def test_flags_retired_soon_ok_and_unknown_including_routed_models(self):
        found = self.findings()
        self.assertEqual(found["gpt-4o@2024-05-13"]["status"], "RETIRED")
        self.assertEqual(found["gpt-5@2025-08-07"]["status"], "SOON")
        self.assertEqual(found["gpt-5@2025-08-07"]["days_left"], 45)
        self.assertEqual(found["gpt-5@2025-08-07"]["role"], "routed")
        self.assertEqual(found["gpt-4.1@2025-04-14"]["status"], "OK")
        self.assertEqual(found["grok-new@1"]["status"], "UNKNOWN")

    def test_warn_window_is_inclusive_and_configurable(self):
        self.assertEqual(self.findings(warn_days=45)["gpt-5@2025-08-07"]["status"], "SOON")
        self.assertEqual(self.findings(warn_days=44)["gpt-5@2025-08-07"]["status"], "OK")

    def test_reports_newer_default_version_for_the_router(self):
        router = self.findings()["model-router@2025-11-18"]
        self.assertEqual(router["default_version"], "2026-06-01")
        self.assertIsNone(self.findings()["gpt-4.1@2025-04-14"]["default_version"])

    def test_most_urgent_first(self):
        order = [f["status"] for f in check.assess(DEPLOYMENTS, CATALOG, TODAY, 90)]
        self.assertEqual(order[:3], ["RETIRED", "SOON", "UNKNOWN"])


class MainTests(unittest.TestCase):
    def run_main(self, deployments, catalog, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            dep, cat = os.path.join(tmp, "d.json"), os.path.join(tmp, "m.json")
            for path, data in ((dep, deployments), (cat, catalog)):
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(data, handle)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = check.main(["--deployments-json", dep, "--models-json", cat,
                                   "--today", TODAY.isoformat(), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_exit_1_and_warn_when_something_retires_soon(self):
        code, out, _ = self.run_main(DEPLOYMENTS, CATALOG)
        self.assertEqual(code, 1)
        self.assertIn("WARN 2 model version(s)", out)

    def test_exit_0_when_nothing_retires_in_the_window(self):
        code, out, _ = self.run_main(DEPLOYMENTS[:1], CATALOG, "--warn-days", "30")
        self.assertEqual(code, 0)
        self.assertIn("OK nothing", out)
        self.assertIn("NOTE 1 model version(s) have no retirement date", out)

    def test_exit_2_without_azure_scope(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(check.main([]), 2)
        self.assertIn("--subscription", err.getvalue())


if __name__ == "__main__":
    unittest.main()
