import unittest
from pathlib import Path
from unittest.mock import patch

from agent_templates import (
    ANSWER_LAYOUT,
    AVAILABILITY_LEVELS,
    INDUSTRIES,
    MODEL_PROFILES,
    READINESS_LEVELS,
    SECTORS,
    TASKS,
    TEMPLATES,
    TEMPLATE_METADATA,
    TOOL_MODES,
    LIBRARY_ORDER,
    RETIRED_TEMPLATES,
    TemplateRequiredError,
    catalog_facets,
    is_available,
    is_featured,
    list_templates,
    prepare_draft,
)
from agent_runtime.demo_tools import TEMPLATE_IDS, create_demo_tools


LOOKUP_JOBS = {
    "customer-support-escalation",
    "finance-contract-control",
    "purchasing-order-assistant",
}
CUSTOMER_TEXT = (
    "label", "description", "input", "output", "limits", "delegation", "example_request", "sample_input",
)
# Customer-facing text reads like a real request, not a test script.
TEST_SCRIPT_WORDING = r"(?i)fictional|made[- ]up|all (data|text) is|do not (certify|approve|infer)|\bcontoso\b"


class TemplateTests(unittest.TestCase):
    def test_purchasing_instructions_preserve_contract_and_price_trust_boundaries(self):
        instructions = TEMPLATES["purchasing-order-assistant"]["instructions"]
        for rule in (
            "Never send a user-supplied unit price to calculate_order_quote",
            "If no verified price exists for an active line, don't calculate or present a total",
            "identify the requested price as unverified, name the verified catalog price you used",
            "Set approved_catalog_contract to true only if the requester directly and explicitly confirms",
            "or an actual tool result confirms the contract applies to this purchase",
            "omit approved_catalog_contract or pass false: two written quotes are required for the mid-tier",
            "it never waives any approver",
            "the exact policy ID (POL-DEMO-PROCUREMENT) verbatim in both the answer and the UNSENT DRAFT",
            "'N written quotes required, M more needed'",
            "Always end the whole response with one focused direct question ending with a question mark (?)",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, instructions)

    def test_flagship_showcase_inputs_match_the_templates(self):
        demo_inputs = Path(__file__).resolve().parents[2] / "docs" / "demo-inputs"
        for filename, template_id in (
            ("customer-support-escalation.txt", "customer-support-escalation"),
            ("finance-contract-control.txt", "finance-contract-control"),
            ("document-intake.txt", "document-intake"),
            ("purchasing-order-assistant.txt", "purchasing-order-assistant"),
        ):
            with self.subTest(template_id=template_id):
                self.assertEqual(
                    (demo_inputs / filename).read_text(encoding="utf-8").strip(),
                    TEMPLATES[template_id]["sample_input"],
                )

    def test_all_jobs_have_complete_bounded_guidance_and_examples(self):
        # The hosted runtime keeps its own allowlist of ids it will build demo tools for. It is generated from
        # agent_templates/agents/, so a new agent file needs `python -m agent_templates.runtime_ids`.
        self.assertEqual(set(TEMPLATES), TEMPLATE_IDS,
                         "From the workbench directory run: python -m agent_templates.runtime_ids")
        fields = {
            "id",
            "category",
            "label",
            "description",
            "input",
            "output",
            "limits",
            "delegation",
            "instructions",
            "example_request",
            "sample_input",
            "tools",
            "model_profile",
        }
        for identifier, template in TEMPLATES.items():
            with self.subTest(identifier=identifier):
                self.assertEqual(set(template), fields)
                self.assertEqual(template["id"], identifier)
                for key in fields - {"tools"}:
                    self.assertIsInstance(template[key], str)
                    self.assertTrue(template[key].strip())
                self.assertLessEqual(len(template["instructions"]), 6000)
                self.assertLessEqual(len(template["sample_input"]), 4000)
                shown = " ".join(
                    [template[key] for key in CUSTOMER_TEXT]
                    + [tool["description"] for tool in template["tools"]]
                )
                if identifier not in RETIRED_TEMPLATES:
                    self.assertNotRegex(shown, TEST_SCRIPT_WORDING)
                self.assertEqual(
                    [tool["name"] for tool in template["tools"]],
                    [
                        tool.__name__
                        for tool in create_demo_tools(identifier, "test-demo-agent")
                    ],
                )

    def test_library_lists_the_four_flagship_agents_in_order(self):
        listed = [template["id"] for template in list_templates()]
        self.assertEqual(listed, list(LIBRARY_ORDER))
        self.assertEqual(set(listed), set(TEMPLATES) - RETIRED_TEMPLATES)
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(
            listed,
            ["customer-support-escalation", "finance-contract-control", "purchasing-order-assistant", "document-intake"],
        )
        self.assertEqual(RETIRED_TEMPLATES, set())
        self.assertEqual(sum(item["count"] for item in catalog_facets()["sectors"]), len(listed))

    def test_create_page_groups_use_the_library_sector_names(self):
        listed = list_templates()
        for item in listed:
            with self.subTest(identifier=item["id"]):
                self.assertEqual(item["category"], item["sector"]["label"])
        self.assertEqual(
            {item["category"] for item in listed},
            {sector["label"] for sector in catalog_facets()["sectors"]},
        )

    def test_create_page_lists_sectors_in_the_library_filter_order(self):
        groups = []
        for item in list_templates():
            if item["category"] not in groups:
                groups.append(item["category"])
        self.assertEqual(groups, [sector["label"] for sector in catalog_facets()["sectors"]])

    def test_each_job_names_the_kind_of_model_it_needs(self):
        expected = {
            "customer-support-escalation": "tool_calling",
            "finance-contract-control": "reasoning",
            "purchasing-order-assistant": "tool_calling",
            "document-intake": "extraction",
        }
        self.assertEqual(
            {key: template["model_profile"] for key, template in TEMPLATES.items()},
            expected,
        )
        self.assertEqual(set(expected.values()), set(MODEL_PROFILES))
        for profile in MODEL_PROFILES.values():
            self.assertEqual(set(profile), {"label", "reason"})
            self.assertTrue(
                all(isinstance(text, str) and text.strip() for text in profile.values())
            )
        for template in list_templates():
            with self.subTest(identifier=template["id"]):
                profile = template["model_profile"]
                self.assertEqual(
                    profile,
                    {"id": expected[template["id"]], **MODEL_PROFILES[profile["id"]]},
                )
        list_templates()[0]["model_profile"]["label"] = "Mutated"
        self.assertEqual(MODEL_PROFILES["reasoning"]["label"], "Reasoning")

    def test_public_metadata_is_an_independent_copy(self):
        data = list_templates()
        data[0]["label"] = "Mutated"
        data[-1]["tasks"].clear()
        finance = next(item for item in data if item["id"] == "finance-contract-control")
        finance["tools"].clear()
        self.assertNotEqual(TEMPLATES["customer-support-escalation"]["label"], "Mutated")
        self.assertTrue(TEMPLATE_METADATA[data[-1]["id"]]["tasks"])
        self.assertEqual(len(TEMPLATES["finance-contract-control"]["tools"]), 3)

    def test_catalog_metadata_uses_closed_taxonomy_and_complete_display_fields(self):
        sector_ids = {item["id"] for item in SECTORS}
        industry_ids = {item["id"] for item in INDUSTRIES}
        task_ids = {item["id"] for item in TASKS}
        readiness_ids = {item["id"] for item in READINESS_LEVELS}
        tool_mode_ids = {item["id"] for item in TOOL_MODES}
        templates = list_templates()
        self.assertEqual(len({item["id"] for item in templates}), len(templates))
        self.assertEqual(set(TEMPLATE_METADATA), set(TEMPLATES))
        for template in templates:
            with self.subTest(identifier=template["id"]):
                self.assertIn(template["sector"]["id"], sector_ids)
                self.assertIn(template["industry"]["id"], industry_ids)
                self.assertTrue(template["tasks"])
                self.assertTrue({item["id"] for item in template["tasks"]} <= task_ids)
                self.assertIn(template["readiness"]["id"], readiness_ids)
                self.assertIn(template["availability"]["id"], {item["id"] for item in AVAILABILITY_LEVELS})
                self.assertIn(template["tool_mode"]["id"], tool_mode_ids)
                self.assertLessEqual(len(template["summary"]), 140)
                for key in ("summary", "expected_behavior", "human_decision"):
                    self.assertIsInstance(template[key], str)
                    self.assertTrue(template[key].strip())
                self.assertIsInstance(template["keywords"], list)
                self.assertTrue(all(isinstance(value, str) and value.strip() for value in template["keywords"]))
                export = template["export"]
                self.assertEqual(export["exportable"], export["availability"] == "after_creation")
                if template["tool_mode"]["id"] == "connected-required":
                    self.assertTrue(any("connection" in item.lower() for item in template["prerequisites"]))

    def test_only_featured_or_signed_off_agents_are_offered_when_unfinished_ones_are_off(self):
        featured = [
            key for key in LIBRARY_ORDER
            if TEMPLATE_METADATA[key]["availability"] == "focus" or TEMPLATE_METADATA[key]["readiness"] == "reviewed"
        ]
        self.assertEqual(
            featured,
            [
                "customer-support-escalation",
                "finance-contract-control",
                "purchasing-order-assistant",
                "document-intake",
            ],
        )
        self.assertEqual([item["id"] for item in list_templates(False)], featured)
        self.assertEqual([item["id"] for item in list_templates()], list(LIBRARY_ORDER))
        self.assertTrue(all(is_available(key, False) for key in featured))
        self.assertTrue(is_featured("document-intake"))
        self.assertFalse(is_featured("no-such-agent"))
        with patch.dict(TEMPLATE_METADATA["document-intake"], {"availability": "preview"}):
            self.assertFalse(is_available("document-intake", False))
            self.assertTrue(is_available("document-intake"))
            self.assertFalse(is_featured("document-intake"))
            facets = catalog_facets(False)
            for name in ("sectors", "industries", "tasks", "readiness", "availability", "tool_modes"):
                self.assertLessEqual(
                    sum(item["count"] for item in facets[name]),
                    sum(item["count"] for item in catalog_facets()[name]),
                )
            self.assertEqual(sum(item["count"] for item in facets["sectors"]), len(featured) - 1)
            with self.assertRaisesRegex(ValueError, "Unknown prepared template"):
                prepare_draft("Summarize a fictional intake form.", "document-intake", include_unfinished=False)
        self.assertEqual(
            prepare_draft("Review a fictional intake form.", "document-intake", include_unfinished=False)["template_id"],
            "document-intake",
        )

    def test_facets_have_stable_order_and_counts_matching_templates(self):
        templates = list_templates()
        facets = catalog_facets()
        sources = {
            "sectors": (SECTORS, lambda item: [item["sector"]["id"]]),
            "industries": (INDUSTRIES, lambda item: [item["industry"]["id"]]),
            "tasks": (TASKS, lambda item: [task["id"] for task in item["tasks"]]),
            "readiness": (READINESS_LEVELS, lambda item: [item["readiness"]["id"]]),
            "availability": (AVAILABILITY_LEVELS, lambda item: [item["availability"]["id"]]),
            "tool_modes": (TOOL_MODES, lambda item: [item["tool_mode"]["id"]]),
        }
        for name, (definitions, identifiers) in sources.items():
            with self.subTest(facet=name):
                expected = [
                    {
                        **definition,
                        "count": sum(definition["id"] in identifiers(template) for template in templates),
                    }
                    for definition in definitions
                    if any(definition["id"] in identifiers(template) for template in templates)
                ]
                self.assertEqual(facets[name], expected)

    def test_examples_match_only_their_own_template(self):
        for identifier in LIBRARY_ORDER:
            template = TEMPLATES[identifier]
            with self.subTest(identifier=identifier):
                result = prepare_draft(template["example_request"])
                self.assertEqual(result["template_id"], identifier)
                self.assertEqual(result["source"], "template")
                self.assertIn(template["example_request"], result["instructions"])

    def test_ambiguous_and_unmatched_input_ask_instead_of_guessing(self):
        expected = {
            "Help me with this general review.": [],
            "Extract contract variance fields from this invoice.": [
                "finance-contract-control",
                "document-intake",
            ],
        }
        for goal, candidates in expected.items():
            with (
                self.subTest(goal=goal),
                self.assertRaises(TemplateRequiredError) as error,
            ):
                prepare_draft(goal)
            self.assertEqual(error.exception.candidates, candidates)

    def test_everyday_wording_finds_the_flagship_jobs(self):
        expected = {
            "Triage this SLA breach and escalation for an enterprise support account.": "customer-support-escalation",
            "Check contract variance and approval gates on this vendor MSA.": "finance-contract-control",
            "Check customer billing questions for overcharges and changed terms.": "finance-contract-control",
            "Check vendor invoices against contract prices and flag billing surprises.": "finance-contract-control",
            "Extract fields from this intake form into structured rows.": "document-intake",
            "Answer handbook Q&A with exact citations from pasted policies.": "document-intake",
            "Check catalog pricing, bulk discounts, and department budget for this purchase order.": "purchasing-order-assistant",
        }
        for goal, identifier in expected.items():
            with self.subTest(goal=goal):
                self.assertEqual(prepare_draft(goal)["template_id"], identifier)

    def test_trigger_words_outside_their_field_ask_instead_of_guessing(self):
        for goal in (
            "Help staff review business-license renewal paperwork.",
            "Find overcharges on my electricity statement.",
            "Check whether this mortgage pre-approval has the right paperwork.",
            "Check our car insurance pre-approval.",
            "Summarize supplier correspondence and draft follow-up questions.",
        ):
            with (
                self.subTest(goal=goal),
                self.assertRaises(TemplateRequiredError) as error,
            ):
                prepare_draft(goal)
            self.assertEqual(error.exception.candidates, [])

    def test_explicit_choice_allows_task_wording_without_matching_keywords(self):
        result = prepare_draft(
            "Help me with this general review.", "document-intake"
        )
        self.assertEqual(result["template_id"], "document-intake")
        self.assertIn("Task described by the user:", result["instructions"])

    def test_goal_bounds_and_invalid_template_fail_explicitly(self):
        for goal in ("short", " " * 10, "x" * 1201, "valid description\x00", None, 123):
            with self.subTest(goal=goal), self.assertRaises(ValueError):
                prepare_draft(goal, "document-intake")
        for identifier in ("", "unknown", [], 7):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                prepare_draft("A valid task description.", identifier)
        result = prepare_draft("\U0001f600" * 1200, "document-intake")
        self.assertEqual(len(result["goal"]), 1200)
        self.assertLessEqual(len(result["instructions"]), 6000)

    def test_every_listed_agent_answers_in_four_parts_without_disclaimer_spam_and_names_who_decides(self):
        for template in list_templates():
            with self.subTest(identifier=template["id"]):
                text = template["instructions"]
                self.assertIn(ANSWER_LAYOUT, text)
                self.assertIn("never repeat disclaimers", text.lower())
                self.assertTrue(text.endswith(template["human_decision"]))

    def test_only_tool_jobs_have_local_sample_tools(self):
        for identifier, template in TEMPLATES.items():
            with self.subTest(identifier=identifier):
                self.assertEqual(
                    len(template["tools"]),
                    3 if identifier in LOOKUP_JOBS else 0,
                )
                self.assertTrue(all(tool["simulated"] for tool in template["tools"]))
                for tool in template["tools"]:
                    self.assertIn(tool["name"], template["instructions"])
                    self.assertTrue(
                        tool["description"].endswith("no external call or update.")
                    )

    def test_cross_sector_flagship_agents_keep_human_decisions_and_unsent_drafts(self):
        for identifier, prohibited, owner in (
            ("customer-support-escalation", "never issue or promise credits", "support leads and account owners"),
            ("finance-contract-control", "never approve, pay, credit, hold, reject or amend an agreement", "billing managers, finance leaders, and legal counsel"),
            ("purchasing-order-assistant", "firmly refuse any request to split one need into multiple smaller orders", "procurement officers, department leads, and finance"),
        ):
            with self.subTest(identifier=identifier):
                template = TEMPLATES[identifier]
                meta = TEMPLATE_METADATA[identifier]
                self.assertEqual(meta["sector"], "cross-sector")
                self.assertEqual(meta["availability"], "focus")
                self.assertEqual(meta["readiness"], "sample")
                self.assertIn("UNSENT DRAFT", template["instructions"])
                self.assertNotIn("sample lookups", template["instructions"].lower())
                self.assertNotIn("fictional", template["instructions"].lower())
                self.assertIn("never lecture", template["instructions"].lower())
                self.assertIn(prohibited, template["instructions"].lower())
                self.assertIn(owner, meta["human_decision"].lower())

    def test_user_facing_catalog_fields_stay_free_of_sample_and_procurement_jargon(self):
        sample_jargon = r"(?i)\bsample (data|lookup|lookups|account|policy|arithmetic|content|catalog)\b|built-in sample|fictional"
        procurement_jargon = r"(?i)\b(rfp|rfq|erp)\b|cost-center encumbrance|delegated signature matrix"
        for template in list_templates():
            with self.subTest(identifier=template["id"]):
                visible = " ".join(
                    [template[key] for key in ("description", "input", "output", "limits", "delegation",
                                               "example_request", "summary", "expected_behavior")]
                    + [tool["description"] for tool in template["tools"]]
                )
                self.assertNotRegex(visible, sample_jargon)
                if template["id"] == "purchasing-order-assistant":
                    card_copy = " ".join(
                        template[key] for key in ("description", "output", "limits", "example_request",
                                                  "summary", "expected_behavior")
                    )
                    self.assertNotRegex(card_copy, procurement_jargon)

    def test_document_intake_preserves_extraction_boundaries(self):
        template = TEMPLATES["document-intake"]
        meta = TEMPLATE_METADATA["document-intake"]
        self.assertEqual(meta["sector"], "cross-sector")
        self.assertEqual(meta["availability"], "focus")
        self.assertEqual(template["tools"], [])
        self.assertIn("source", template["instructions"].lower())
        self.assertTrue(meta["human_decision"].strip())

if __name__ == "__main__":
    unittest.main()
