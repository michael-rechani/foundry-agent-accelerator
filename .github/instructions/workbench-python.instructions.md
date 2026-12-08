---
applyTo: "workbench/**/*.py"
---

# Workbench Python instructions

- **Test layout and import path:** Keep tests under `workbench/tests/` and run with `PYTHONPATH=workbench` (for example, `python -m unittest discover -s workbench -p "test_*.py"`).
- **Stateless Responses API:** Preserve `store=False` for Foundry Responses calls and avoid logging user prompts, document content, or model replies.
- **Scorecards and catalog invariants:** Do not change `document-intake` instructions, `DEMO_POLICY`, or template catalog outputs without verifying `python evaluations/scorecards.py check` and `workbench/tests/test_frontend_catalog_fixture.py`.
- **Voice Live safety:** Keep `WORKBENCH_VOICE_LIVE_MODEL` fallback off `model-router` deployments, and omit text-only `ANSWER_LAYOUT` formatting from spoken Voice Live sessions.
- **Validation commands** (from repository root):
  - `ruff check workbench`
  - `PYTHONPATH=workbench python -m unittest discover -s workbench -p "test_*.py"`
  - `python evaluations/scorecards.py check`
