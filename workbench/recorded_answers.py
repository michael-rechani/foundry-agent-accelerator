"""Real answers recorded from live runs, shown by the Lab's local preview.

recorded_answers.json is generated offline by evaluations/export_recorded_answers.py from the
recorded acceptance answers. Serving one only reads that file. Nothing here calls a model, a
gateway or any Azure service, and the route exists only in preview mode.
"""
import json
from pathlib import Path

from fastapi import APIRouter, Request

from agent_templates import TEMPLATES
from library_rules import REPORTED_MODEL_NAME, valid_date
from request_guard import api_error, request_allowed

PATH = Path(__file__).with_name("recorded_answers.json")
DOCS_URL = "https://github.com/michael-rechani/foundry-agent-accelerator/blob/main/docs/zero-to-first-reply.md"
ENTRY_KEYS = {"template_id", "case_id", "recorded_on", "model", "text"}


def label(recorded_on, model):
    """The one sentence the screen shows with a recorded answer."""
    return f"Recorded answer from a live run on {recorded_on} (served by {model}). No model was called."


def load_recorded_answers(path=PATH):
    """The recorded answers by template id, checked so a bad file stops the Lab instead of mislabelling an answer."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("answers"), list):
        raise ValueError("recorded_answers.json has an unsupported shape")
    answers = {}
    for entry in data["answers"]:
        if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
            raise ValueError("recorded_answers.json: each answer needs exactly template_id, case_id, recorded_on, model and text")
        template_id = entry["template_id"]
        if template_id not in TEMPLATES or template_id in answers:
            raise ValueError(f"recorded_answers.json: unknown or repeated template {template_id!r}")
        if not isinstance(entry["case_id"], str) or not entry["case_id"].strip():
            raise ValueError(f"recorded_answers.json: {template_id} needs a case_id")
        if not valid_date(entry["recorded_on"]):
            raise ValueError(f"recorded_answers.json: {template_id} needs a real recorded_on date")
        if not isinstance(entry["model"], str) or not REPORTED_MODEL_NAME.fullmatch(entry["model"]):
            raise ValueError(f"recorded_answers.json: {template_id} needs the model that served the answer")
        if not isinstance(entry["text"], str) or not entry["text"].strip():
            raise ValueError(f"recorded_answers.json: {template_id} needs its answer text")
        answers[template_id] = entry
    return answers


class RecordedAnswers:
    def __init__(self, settings, answers=None):
        self.settings = settings
        self.answers = load_recorded_answers() if answers is None else answers
        self.router = APIRouter()
        self.router.add_api_route("/api/recorded-answers/{template_id}", self.answer, methods=["GET"])

    async def answer(self, request: Request, template_id: str):
        if not request_allowed(request, self.settings.origins):
            return api_error(request, 403, "request_not_allowed")
        entry = self.answers.get(template_id)
        if entry is None:
            return api_error(request, 404, "no_recorded_answer")
        return {
            **entry,
            "label": label(entry["recorded_on"], entry["model"]),
            "docs_url": DOCS_URL,
        }


def recorded_answers_router(settings, answers=None):
    """The preview-only route. A deployed Lab gets an empty router, so nothing changes there."""
    if settings.mode != "preview":
        return APIRouter()
    return RecordedAnswers(settings, answers).router
