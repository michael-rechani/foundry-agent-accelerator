import copy
import json
import tempfile
import unittest
from pathlib import Path

from use_case_library import (
    ENTRY_KEYS,
    FEATURES,
    LIST_SIZES,
    PATH,
    TEXT_LIMITS,
    load_use_case_library,
    validate_library,
)

WORKBENCH = Path(__file__).resolve().parents[1]
FLAGSHIPS = [
    "customer-support-escalation",
    "finance-contract-control",
    "purchasing-order-assistant",
    "document-intake",
]


def read(name):
    return json.loads((WORKBENCH / name).read_text(encoding="utf-8"))


def shipped():
    return read("use_case_library.json")


def problems_for(data):
    return validate_library(
        data,
        {agent["id"]: agent for agent in read("agents.json")},
        {card["template_id"] for card in read("agent_scorecards.json")["scorecards"]},
        {answer["template_id"] for answer in read("recorded_answers.json")["answers"]},
        (WORKBENCH / "agent_runtime" / "demo_tools.py").read_text(encoding="utf-8"),
    )


def changed(mutate, index=0):
    data = copy.deepcopy(shipped())
    mutate(data["entries"][index])
    return problems_for(data)


class ShippedFileTests(unittest.TestCase):
    def test_the_file_holds_exactly_the_four_flagship_agents_and_is_valid(self):
        entries = load_use_case_library()
        self.assertEqual([entry["id"] for entry in entries], FLAGSHIPS)
        self.assertEqual(problems_for(shipped()), [])

    def test_each_entry_has_exactly_the_agreed_fields_and_no_idea_card_fields(self):
        for entry in load_use_case_library():
            self.assertEqual(tuple(entry), ENTRY_KEYS)
        for removed in ("status", "test_ideas", "make_your_own"):
            self.assertNotIn(removed, ENTRY_KEYS)

    def test_every_entry_points_at_its_own_agent_scorecard_and_recorded_answer(self):
        for entry in load_use_case_library():
            self.assertEqual(entry["agent_id"], entry["id"])
            self.assertEqual(entry["scorecard_ref"], entry["agent_id"])
            self.assertEqual(entry["recorded_answer_keys"], [entry["agent_id"]])

    def test_an_entry_whose_recorded_test_was_not_clean_says_so(self):
        cards = {card["template_id"]: card for card in read("agent_scorecards.json")["scorecards"]}
        for entry in load_use_case_library():
            summary = cards[entry["scorecard_ref"]]["summary"]
            if summary["runs_passed"] < summary["runs"]:
                self.assertTrue(any("not a clean pass" in caveat.lower() for caveat in entry["caveats"]), entry["id"])

    def test_the_loader_reads_a_file_from_another_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "use_case_library.json"
            path.write_text(json.dumps(shipped()), encoding="utf-8")
            self.assertEqual(len(load_use_case_library(path)), 4)

    def test_the_loader_names_the_file_when_it_is_wrong(self):
        data = shipped()
        data["entries"][0]["agent_id"] = "no-such-agent"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "use_case_library.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"use_case_library\.json: .*agent_id"):
                load_use_case_library(path)


class ValidatorTests(unittest.TestCase):
    def assertProblem(self, problems, text):
        self.assertTrue(any(text in problem for problem in problems), f"{text!r} not in {problems}")

    def test_idea_card_fields_are_rejected(self):
        for field, value in (("status", "flagship"), ("test_ideas", ["a", "b", "c"]), ("make_your_own", {})):
            self.assertProblem(changed(lambda entry, f=field, v=value: entry.update({f: v})), "not allowed")

    def test_a_missing_field_is_rejected(self):
        self.assertProblem(changed(lambda entry: entry.pop("caveats")), "missing fields")

    def test_the_file_shape_is_checked(self):
        for data in ({}, {"schema_version": 2, "entries": []}, {"schema_version": 1, "entries": []},
                     {"schema_version": 1, "entries": [], "extra": 1}, {"schema_version": 1, "entries": ["x"]}):
            self.assertTrue(problems_for(data), data)

    def test_ids_must_be_unique_and_plain(self):
        data = shipped()
        data["entries"][1]["id"] = data["entries"][0]["id"]
        self.assertProblem(problems_for(data), "repeats an id")
        self.assertProblem(changed(lambda entry: entry.update(id="Not A Slug")), "lowercase words")

    def test_the_agent_must_exist_in_agents_json(self):
        self.assertProblem(changed(lambda entry: entry.update(agent_id="no-such-agent")), "agent_id")
        self.assertProblem(changed(lambda entry: entry.update(agent_id=None)), "agent_id")

    def test_example_prompts_must_be_real_prompts_of_the_agent(self):
        self.assertProblem(
            changed(lambda entry: entry["example_prompts"].__setitem__(0, entry["example_prompts"][0] + " Please hurry.")),
            "not one of the prompts",
        )
        other = next(p for p in read("agents.json") if p["id"] == "document-intake")["prompts"][0]["text"]
        self.assertProblem(changed(lambda entry: entry["example_prompts"].__setitem__(0, other)), "not one of the prompts")

    def test_features_come_from_the_list_and_match_the_agent(self):
        self.assertProblem(changed(lambda entry: entry["features_shown"].append("magic")), "not in the feature list")
        self.assertProblem(changed(lambda entry: entry["features_shown"].remove("hosted-agent")), "hosted-agent")
        self.assertProblem(changed(lambda entry: entry["features_shown"].append("prompt-agent")), "prompt-agent")
        self.assertProblem(changed(lambda entry: entry["features_shown"].remove("model-router")), "model-router")
        self.assertProblem(changed(lambda entry: entry["features_shown"].append("model-router")), "repeats a feature")
        self.assertProblem(
            changed(lambda entry: entry.update(tools=[]), index=0), "must be the tools demo_tools.py gives"
        )

    def test_a_calculation_or_mcp_claim_needs_tools_to_back_it(self):
        def no_calculator(entry):
            entry["tools"] = [tool for tool in entry["tools"] if not tool.startswith("calculate_")]

        self.assertProblem(changed(no_calculator), "calculate_")
        self.assertProblem(changed(lambda entry: entry["features_shown"].append("mcp-tools"), index=3), "mcp-tools")

    def test_tools_must_be_the_ones_the_runtime_gives_the_agent(self):
        self.assertProblem(changed(lambda entry: entry["tools"].__setitem__(0, "lookup_catalog_item")), "must be the tools")
        self.assertProblem(changed(lambda entry: entry["tools"].append("send_email")), "must be the tools")
        self.assertProblem(changed(lambda entry: entry.update(tools=["a-b"])), "tool names")

    def test_a_prompt_agent_has_no_tools(self):
        self.assertProblem(changed(lambda entry: entry.update(tools=["lookup_catalog_item"]), index=3), "must be the tools")

    def test_fixture_ids_in_data_sources_must_exist(self):
        self.assertProblem(
            changed(lambda entry: entry["data_sources"].append("Fictional account ACCT-DEMO-9999")), "ACCT-DEMO-9999"
        )

    def test_scorecard_and_recorded_answer_references_must_be_real_and_its_own(self):
        self.assertProblem(changed(lambda entry: entry.update(scorecard_ref="document-intake")), "scorecard_ref")
        self.assertProblem(changed(lambda entry: entry.update(scorecard_ref="no-such-agent")), "scorecard_ref")
        self.assertProblem(changed(lambda entry: entry.update(scorecard_ref=["x"])), "scorecard_ref")
        self.assertEqual(changed(lambda entry: entry.update(scorecard_ref=None)), [])
        self.assertProblem(changed(lambda entry: entry.update(recorded_answer_keys=["document-intake"])), "recorded answer")
        self.assertProblem(changed(lambda entry: entry.update(recorded_answer_keys=[{"a": 1}])), "recorded answer")
        self.assertEqual(changed(lambda entry: entry.update(recorded_answer_keys=[])), [])

    def test_dataset_refs_are_only_checked_for_shape(self):
        self.assertEqual(changed(lambda entry: entry.update(dataset_refs=["support-escalation-v1"])), [])
        self.assertProblem(changed(lambda entry: entry.update(dataset_refs=["Not A Dataset"])), "dataset ids")
        self.assertProblem(changed(lambda entry: entry.update(dataset_refs=["a", "a"])), "repeats a dataset")

    def test_web_addresses_are_rejected_in_every_text_field(self):
        for field in ("title", "category", "problem", "who_asks"):
            self.assertProblem(
                changed(lambda entry, f=field: entry.update({f: "See https://example.com/page"})), "web address"
            )
        self.assertProblem(changed(lambda entry: entry["what_to_notice"].__setitem__(0, "Go to www.example.com")), "web address")
        self.assertProblem(changed(lambda entry: entry["caveats"].__setitem__(0, "Read ftp://host/file")), "web address")
        self.assertEqual(changed(lambda entry: entry["caveats"].append("See docs/use-case-library.md")), [])

    def test_secrets_and_ids_are_rejected(self):
        for text in (
            "Tenant 3f2504e0-4f89-11d3-9a0c-0305e82c3301 owns it",
            "Resource /subscriptions/abc/resourceGroups/rg",
            "Key " + "a" * 40,
            "Hash " + "0123456789abcdef" * 2,
            "Authorization Bearer token",
        ):
            self.assertProblem(changed(lambda entry, t=text: entry["caveats"].append(t)), "secret or an ID")

    def test_text_must_be_plain_short_and_in_range(self):
        self.assertProblem(changed(lambda entry: entry.update(title="x" * (TEXT_LIMITS["title"] + 1))), "longer than")
        self.assertProblem(changed(lambda entry: entry.update(title=" padded ")), "spaces")
        self.assertProblem(changed(lambda entry: entry.update(title="two\nlines")), "one line")
        self.assertProblem(changed(lambda entry: entry.update(title="")), "plain text")
        self.assertProblem(changed(lambda entry: entry.update(problem="One. Two. Three.")), "one or two sentences")
        self.assertEqual(changed(lambda entry: entry.update(problem="It costs $10,272.50 in total. Check it.")), [])

    def test_list_sizes_are_enforced(self):
        self.assertProblem(changed(lambda entry: entry.update(caveats=[])), "caveats needs 1 to 4")
        self.assertProblem(changed(lambda entry: entry.update(what_to_notice=["only one"])), "what_to_notice needs 2 to 4")
        self.assertProblem(changed(lambda entry: entry["what_to_notice"].extend(["a", "b", "c"])), "what_to_notice needs 2 to 4")
        self.assertProblem(changed(lambda entry: entry.update(example_prompts=entry["example_prompts"][:1])), "example_prompts needs 2 to 4")
        self.assertProblem(changed(lambda entry: entry.update(caveats=["same", "same"])), "repeats an item")
        self.assertProblem(changed(lambda entry: entry.update(caveats="not a list")), "caveats needs")


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads((WORKBENCH / "use_case_library.schema.json").read_text(encoding="utf-8"))
        self.entry = self.schema["$defs"]["entry"]

    def test_the_schema_lists_the_same_fields_as_the_validator(self):
        self.assertEqual(set(self.entry["properties"]), set(ENTRY_KEYS))
        self.assertEqual(set(self.entry["required"]), set(ENTRY_KEYS))
        self.assertIs(self.entry["additionalProperties"], False)

    def test_the_schema_lists_the_same_features_as_the_validator(self):
        self.assertEqual(tuple(self.entry["properties"]["features_shown"]["items"]["enum"]), FEATURES)

    def test_the_schema_repeats_the_validator_limits(self):
        properties = self.entry["properties"]
        for key, (low, high) in LIST_SIZES.items():
            self.assertEqual((properties[key]["minItems"], properties[key]["maxItems"]), (low, high), key)
        for key, limit in TEXT_LIMITS.items():
            node = properties[key]
            node = node["items"] if "items" in node else node
            self.assertEqual(node["maxLength"], limit, key)

    def test_the_shipped_file_declares_the_schema_version(self):
        self.assertEqual(self.schema["properties"]["schema_version"], {"const": shipped()["schema_version"]})


class ImageTests(unittest.TestCase):
    def test_the_image_ships_the_library_and_the_loader_but_not_the_schema(self):
        rules = [line.strip() for line in (WORKBENCH / ".dockerignore").read_text(encoding="utf-8").splitlines()]
        self.assertIn("!use_case_library.json", rules)
        self.assertIn("!*.py", rules)
        self.assertNotIn("!use_case_library.schema.json", rules)
        self.assertTrue(PATH.is_file())
        self.assertIn("COPY *.py *.json ./", (WORKBENCH / "Dockerfile").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
