"""Export one real recorded answer per example case for the Lab's local preview.

Offline only. For each case that sends its agent's sample input (the example a person sees under
"Try example"), it picks one recorded answer from evidence/ that passed every automated check:
run 1 when it passed, otherwise the lowest passing repeat run. A case with no passing answer is
left out, and the preview then keeps showing the example without an answer. It copies the answer
text unchanged, with the agent, the case, the date it was recorded and the model that served it.
It never copies prompts, tool receipts, tokens or timings.

    python export_recorded_answers.py write   # regenerate the Lab's copy
    python export_recorded_answers.py check   # fail if the Lab's copy is out of date
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from library_checks import load_cases, score_record
from library_rules import REPORTED_MODEL_NAME, valid_date
from scorecards import METRICS, REPEATS, RUNS, _lines, load_answers, load_repeats

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parent / "workbench" / "recorded_answers.json"


def _entry(case, record, model):
    where = case["id"]
    text, recorded_on = record.get("text"), record.get("recorded_on")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{where}: the recorded answer has no text")
    if not valid_date(recorded_on):
        raise ValueError(f"{where}: recorded_on must be a real date, not {recorded_on!r}")
    if not isinstance(model, str) or not REPORTED_MODEL_NAME.fullmatch(model):
        raise ValueError(f"{where}: the recorded answer has no valid model name, not {model!r}")
    return {
        "template_id": case["template_id"],
        "case_id": case["id"],
        "recorded_on": recorded_on,
        "model": model,
        "text": text,
    }


def build():
    cases = load_cases()["cases"]
    by_id = {case["id"]: case for case in cases}
    answers = load_answers(by_id, RUNS)
    repeats = load_repeats(REPEATS, by_id)
    models = {row["case_id"]: row.get("model") for row in _lines(METRICS)}
    entries = {}
    for case in cases:
        if not case.get("use_sample_input") or case.get("follow_ups"):
            continue
        case_id = case["id"]
        if case["template_id"] in entries:
            raise ValueError(f"{case['template_id']} has more than one case that sends its sample input")
        candidates = []
        if case_id in answers:
            candidates.append((answers[case_id][1], models.get(case_id)))
        candidates.extend((row, row.get("model")) for _, row in sorted(repeats.get(case_id, {}).items()))
        for record, model in candidates:
            if score_record(case, record)[0]:
                entries[case["template_id"]] = _entry(case, record, model)
                break
    return {
        "schema_version": 1,
        "answers": sorted(entries.values(), key=lambda entry: entry["template_id"]),
    }


def render(result):
    return json.dumps(result, indent=2, ensure_ascii=False) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("write", "check"))
    args = parser.parse_args(argv)
    text = render(build())
    if args.command == "write":
        OUTPUT.write_text(text, encoding="utf-8", newline="\n")
        print("Wrote workbench/recorded_answers.json")
        return 0
    current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
    if current != text:
        print(
            "workbench/recorded_answers.json is out of date. Run: python evaluations/export_recorded_answers.py write",
            file=sys.stderr,
        )
        return 1
    print("Recorded answers are up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
