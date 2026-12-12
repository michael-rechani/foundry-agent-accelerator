import json
import unittest

from reviews import ReviewInput, review_prompt, validate_result


class ReviewContractTests(unittest.TestCase):
    def setUp(self):
        self.review = ReviewInput(title="Synthetic application", agent_id="customer-support-escalation",
                                  criteria=["Budget supplied"], evidence=[{"id": "SRC-1", "text": "Budget: $100."}])
        self.result = {"summary": "Budget supplied", "findings": [{"criterion_id": "CRIT-1",
                       "assessment": "supported", "explanation": "A budget is stated.",
                       "citations": [{"source_id": "SRC-1", "quote": "Budget: $100."}]}], "questions": []}

    def test_exact_citation_and_full_coverage(self):
        self.assertEqual(validate_result(json.dumps(self.result), self.review), self.result)
        self.assertIn("appropriate configured specialist", review_prompt(self.review))

    def test_resume_prompt_bounds_questions_to_unresolved_criteria(self):
        review = ReviewInput(
            title="Synthetic rollout verification", agent_id="customer-support-escalation",
            criteria=["The workshop must last twelve weeks.", "An explicit total budget in USD must be supplied."],
            evidence=[
                {"id": "SRC-1", "text": "The proposed workshop lasts twelve weeks. No total budget has been supplied."},
                {"id": "SRC-2", "text": "The total workshop budget is USD 12000."},
            ],
        )
        prompt = review_prompt(review)
        instructions, material = prompt.split("\nSupplied material:\n", 1)
        self.assertIn("only to resolve a gap or conflict in a supplied criterion", instructions)
        self.assertIn("do not add documentation, verification, or approval requirements", instructions)
        self.assertIn("including later clarifications", instructions)
        self.assertIn("If every finding is supported, return an empty questions array", instructions)
        self.assertIn("A human review notice is not a request for additional evidence", instructions)
        self.assertEqual(json.loads(material)["evidence"], review.model_dump()["evidence"])
        self.assertEqual([criterion["text"] for criterion in json.loads(material)["criteria"]], review.criteria)

    def test_validation_does_not_discard_agent_questions(self):
        self.result["questions"] = ["Can the supplied budget be verified?"]
        self.assertEqual(validate_result(json.dumps(self.result), self.review), self.result)

    def test_fabricated_source_or_quote_rejected(self):
        for citation in [{"source_id": "SRC-2", "quote": "Budget: $100."}, {"source_id": "SRC-1", "quote": "$500"}]:
            self.result["findings"][0]["citations"] = [citation]
            with self.assertRaises(ValueError):
                validate_result(json.dumps(self.result), self.review)

    def test_missing_duplicate_and_unknown_criteria_rejected(self):
        for findings in [[], self.result["findings"] * 2, [{**self.result["findings"][0], "criterion_id": "CRIT-2"}]]:
            with self.assertRaises(ValueError):
                validate_result(json.dumps({**self.result, "findings": findings}), self.review)

    def test_only_gaps_allow_no_citation(self):
        self.result["findings"][0]["citations"] = []
        with self.assertRaises(ValueError):
            validate_result(json.dumps(self.result), self.review)
        self.result["findings"][0]["assessment"] = "gap"
        validate_result(json.dumps(self.result), self.review)

    def test_input_bounds_and_unique_sources(self):
        for changes in [{"criteria": [" "]}, {"criteria": ["x" * 1001]},
                        {"evidence": [{"id": "SRC-1", "text": "one"}, {"id": "SRC-1", "text": "two"}]}]:
            with self.assertRaises(ValueError):
                ReviewInput.model_validate({**self.review.model_dump(), **changes})

    def test_model_cannot_set_execution_or_workflow_flags(self):
        with self.assertRaises(ValueError):
            validate_result(json.dumps({**self.result, "verified": True}), self.review)

    def test_proposal_demo_reuses_review_contract_and_exact_citations(self):
        review = ReviewInput(
            title="Synthetic requirements review",
            agent_id="customer-support-escalation",
            criteria=[
                "The product exports service-request records as CSV.",
                "Audit records must be retained for at least seven years.",
                "SSO protocol support must be documented.",
            ],
            evidence=[
                {"id": "SRC-1", "text": "Product note: exports service-request records as CSV and retains audit records for seven years."},
                {"id": "SRC-2", "text": "Security addendum: audit records are deleted after thirty days."},
                {"id": "SRC-3", "text": "Brochure: Enterprise-ready sign-in available."},
            ],
        )
        result = {
            "summary": "CSV export is described; retention conflicts and SSO evidence needs human review.",
            "findings": [
                {"criterion_id": "CRIT-1", "assessment": "supported",
                 "explanation": "The supplied product statement describes CSV export, not a live test.",
                 "citations": [{"source_id": "SRC-1", "quote": "exports service-request records as CSV"}]},
                {"criterion_id": "CRIT-2", "assessment": "conflict",
                 "explanation": "The supplied retention statements conflict.",
                 "citations": [{"source_id": "SRC-1", "quote": "retains audit records for seven years"},
                               {"source_id": "SRC-2", "quote": "audit records are deleted after thirty days"}]},
                {"criterion_id": "CRIT-3", "assessment": "gap",
                 "explanation": "Enterprise-ready is not protocol evidence; absence is not noncompliance.",
                 "citations": []},
            ],
            "questions": ["Which retention statement is authoritative?", "What SSO protocols are documented?"],
        }
        self.assertEqual(validate_result(json.dumps(result), review), result)
        self.assertEqual(review.agent_id, "customer-support-escalation")
        prompt = review_prompt(review)
        self.assertIn("CRIT-3", prompt)
        self.assertIn("Brochure:", prompt)
        result["findings"][2]["citations"] = [{"source_id": "SRC-3", "quote": "Supports SAML and OIDC."}]
        with self.assertRaisesRegex(ValueError, "Citation does not match evidence"):
            validate_result(json.dumps(result), review)
