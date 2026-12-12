"""Offline Terraform contract tests for review API input validation and policy XML rendering."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM_DIR = REPO_ROOT / "terraform"
TERRAFORM_VARIABLES = TERRAFORM_DIR / "variables.tf"
REVIEW_POLICY_TEMPLATE = TERRAFORM_DIR / "policies" / "review.xml.tftpl"
AI_GATEWAY_MODELS_POLICY_TEMPLATE = TERRAFORM_DIR / "policies" / "ai-gateway-models.xml.tftpl"
AI_GATEWAY_MCP_POLICY_TEMPLATE = TERRAFORM_DIR / "policies" / "ai-gateway-mcp.xml.tftpl"

GUID = "11111111-1111-1111-1111-111111111111"
SECOND_CLIENT_GUID = "22222222-2222-2222-2222-222222222222"

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT"}

REVIEW_API_TFTEST_HCL = f"""\
variables {{
  subscription_id                = "00000000-0000-0000-0000-000000000000"
  api_management_publisher_email = "owner@example.com"
  approve_public_api_management  = true
}}

run "unpublished_by_default" {{
  command = plan

  variables {{
    enable_api_management = false
    review_api            = null
  }}
}}

run "apim_disabled" {{
  command = plan

  variables {{
    enable_api_management = false
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}

  expect_failures = [var.review_api]
}}

run "valid_dedicated_audience" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}
}}

run "valid_v2_audience" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}
}}

run "general_azure_audience_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "https://management.azure.com/"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}

  expect_failures = [var.review_api]
}}

run "empty_caller_allowlist" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = []
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}

  expect_failures = [var.review_api]
}}

run "empty_client_allowlist" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = []
    }}
  }}

  expect_failures = [var.review_api]
}}

run "invalid_caller_id" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["*"]
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}

  expect_failures = [var.review_api]
}}

run "invalid_client_id" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["*"]
    }}
  }}

  expect_failures = [var.review_api]
}}

run "swapped_coordinator" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      agent_name                = "finance-contract-control-agent"
    }}
  }}
}}

run "arbitrary_backend_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      agent_name                = "https://other.example"
    }}
  }}

  expect_failures = [var.review_api]
}}

run "review_api_token_limit_valid" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      tokens_per_minute         = 25000
      enable_streaming          = true
    }}
  }}
}}

run "review_api_token_limit_too_small_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    review_api = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      tokens_per_minute         = 50
    }}
  }}

  expect_failures = [var.review_api]
}}

run "ai_gateway_unpublished_by_default" {{
  command = plan

  variables {{
    enable_api_management = false
    ai_gateway            = null
  }}
}}

run "ai_gateway_requires_apim" {{
  command = plan

  variables {{
    enable_api_management = false
    ai_gateway = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
    }}
  }}

  expect_failures = [var.ai_gateway]
}}

run "ai_gateway_valid_full_config" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                      = "api://{GUID}"
      allowed_caller_object_ids     = ["{GUID}"]
      allowed_client_app_ids        = ["{GUID}", "{SECOND_CLIENT_GUID}"]
      tokens_per_minute             = 90000
      requests_per_minute           = 45
      mcp_calls_per_minute          = 120
      secondary_openai_endpoints    = ["https://backup-foundry.services.ai.azure.com/openai"]
      content_safety_endpoint       = "https://contoso-safety.cognitiveservices.azure.com"
      content_safety_resource_id    = "/subscriptions/{GUID}/resourceGroups/rg-safety/providers/Microsoft.CognitiveServices/accounts/contoso-safety"
      content_safety_threshold      = 4
      mcp_backend_url               = "https://foundry-workbench.internal.eastus.azurecontainerapps.io/api/mcp"
      mcp_backend_token_secret_id   = "https://kv-foundry-lab.vault.azure.net/secrets/mcp-backend-token"
      enable_streaming              = true
      circuit_breaker_failure_count = 5
      circuit_breaker_trip_duration = "PT2M"
    }}
  }}
}}

run "ai_gateway_content_safety_missing_resource_id_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      content_safety_endpoint   = "https://contoso-safety.cognitiveservices.azure.com"
    }}
  }}

  expect_failures = [var.ai_gateway]
}}

run "ai_gateway_mcp_token_without_backend_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                    = "api://{GUID}"
      allowed_caller_object_ids   = ["{GUID}"]
      allowed_client_app_ids      = ["{GUID}"]
      mcp_backend_token_secret_id = "https://kv-foundry-lab.vault.azure.net/secrets/mcp-backend-token"
    }}
  }}

  expect_failures = [var.ai_gateway]
}}

run "ai_gateway_bad_secondary_endpoint_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                   = "api://{GUID}"
      allowed_caller_object_ids  = ["{GUID}"]
      allowed_client_app_ids     = ["{GUID}"]
      secondary_openai_endpoints = ["https://evil.example.com/openai"]
    }}
  }}

  expect_failures = [var.ai_gateway]
}}

run "ai_gateway_bad_content_safety_endpoint_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      content_safety_endpoint   = "https://evil.example.com"
    }}
  }}

  expect_failures = [var.ai_gateway]
}}

run "ai_gateway_bad_mcp_backend_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                  = "api://{GUID}"
      allowed_caller_object_ids = ["{GUID}"]
      allowed_client_app_ids    = ["{GUID}"]
      mcp_backend_url           = "https://workbench.internal/other?a=1"
    }}
  }}

  expect_failures = [var.ai_gateway]
}}

run "ai_gateway_bad_trip_duration_rejected" {{
  command = plan

  variables {{
    enable_api_management = true
    ai_gateway = {{
      audience                      = "api://{GUID}"
      allowed_caller_object_ids     = ["{GUID}"]
      allowed_client_app_ids        = ["{GUID}"]
      circuit_breaker_trip_duration = "PT99H"
    }}
  }}

  expect_failures = [var.ai_gateway]
}}
"""

EXPECTED_RUNS = (
    "unpublished_by_default",
    "apim_disabled",
    "valid_dedicated_audience",
    "valid_v2_audience",
    "general_azure_audience_rejected",
    "empty_caller_allowlist",
    "empty_client_allowlist",
    "invalid_caller_id",
    "invalid_client_id",
    "swapped_coordinator",
    "arbitrary_backend_rejected",
    "review_api_token_limit_valid",
    "review_api_token_limit_too_small_rejected",
    "ai_gateway_unpublished_by_default",
    "ai_gateway_requires_apim",
    "ai_gateway_valid_full_config",
    "ai_gateway_content_safety_missing_resource_id_rejected",
    "ai_gateway_mcp_token_without_backend_rejected",
    "ai_gateway_bad_secondary_endpoint_rejected",
    "ai_gateway_bad_content_safety_endpoint_rejected",
    "ai_gateway_bad_mcp_backend_rejected",
    "ai_gateway_bad_trip_duration_rejected",
)

INVALID_MESSAGE_CASES = (
    (
        "APIM disabled",
        "false",
        {
            "audience": GUID,
            "allowed_caller_object_ids": [GUID],
            "allowed_client_app_ids": [GUID],
        },
        "review_api requires enable_api_management = true.",
    ),
    (
        "general Azure audience rejected",
        "true",
        {
            "audience": "https://management.azure.com/",
            "allowed_caller_object_ids": [GUID],
            "allowed_client_app_ids": [GUID],
        },
        "review_api requires",
    ),
    (
        "empty caller allowlist",
        "true",
        {
            "audience": GUID,
            "allowed_caller_object_ids": [],
            "allowed_client_app_ids": [GUID],
        },
        "review_api requires",
    ),
    (
        "empty client allowlist",
        "true",
        {
            "audience": GUID,
            "allowed_caller_object_ids": [GUID],
            "allowed_client_app_ids": [],
        },
        "review_api requires",
    ),
    (
        "invalid caller ID",
        "true",
        {
            "audience": GUID,
            "allowed_caller_object_ids": ["*"],
            "allowed_client_app_ids": [GUID],
        },
        "review_api requires",
    ),
    (
        "invalid client ID",
        "true",
        {
            "audience": GUID,
            "allowed_caller_object_ids": [GUID],
            "allowed_client_app_ids": ["*"],
        },
        "review_api requires",
    ),
    (
        "arbitrary backend rejected",
        "true",
        {
            "audience": GUID,
            "allowed_caller_object_ids": [GUID],
            "allowed_client_app_ids": [GUID],
            "agent_name": "https://other.example",
        },
        "review_api requires a valid named agent",
    ),
)


def _terraform_bin() -> str:
    return os.environ.get("TERRAFORM_BIN", "terraform")


def _isolated_env() -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(SCRUBBED_PREFIXES) and key not in SCRUBBED_EXACT
    }
    env["TF_INPUT"] = "0"
    return env


def _run_terraform(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_terraform_bin(), *args],
        cwd=str(cwd),
        env=env,
        input=stdin_text,
        capture_output=True,
        text=True,
        check=False,
    )


class ReviewApiValidationTests(unittest.TestCase):
    def test_review_api_input_validation_via_terraform_test(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="tf-review-api-validation-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_VARIABLES, work_dir / "variables.tf")
            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "review_api_validation.tftest.hcl").write_text(
                REVIEW_API_TFTEST_HCL,
                encoding="utf-8",
            )

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(
                init_result.returncode,
                0,
                f"Isolated initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir, env=env)
            self.assertEqual(
                test_result.returncode,
                0,
                f"Review API validation terraform test failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )

    def test_review_api_invalid_cases_report_expected_messages(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="tf-review-api-messages-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_VARIABLES, work_dir / "variables.tf")

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(
                init_result.returncode,
                0,
                f"Isolated initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            tfvars_path = work_dir / "review-api.tfvars.json"
            for name, enabled, config, expected_message in INVALID_MESSAGE_CASES:
                with self.subTest(case=name):
                    tfvars_path.write_text(
                        json.dumps({"review_api": config}),
                        encoding="utf-8",
                    )
                    result = _run_terraform(
                        [
                            "plan",
                            "-input=false",
                            "-refresh=false",
                            "-no-color",
                            "-var=subscription_id=00000000-0000-0000-0000-000000000000",
                            "-var=api_management_publisher_email=owner@example.com",
                            "-var=approve_public_api_management=true",
                            f"-var=enable_api_management={enabled}",
                            f"-var-file={tfvars_path}",
                        ],
                        cwd=work_dir,
                        env=env,
                    )
                    combined = f"{result.stdout}\n{result.stderr}"
                    self.assertNotEqual(
                        result.returncode,
                        0,
                        f"Expected validation failure for {name}, but plan succeeded:\n{combined}",
                    )
                    self.assertIn(
                        expected_message,
                        combined,
                        f"Unexpected validation failure for {name}:\n{combined}",
                    )

    def test_rendered_review_policy_xml_and_security_controls(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="tf-review-api-policy-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_VARIABLES, work_dir / "variables.tf")

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(
                init_result.returncode,
                0,
                f"Isolated initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            template_path = json.dumps(REVIEW_POLICY_TEMPLATE.as_posix())
            bindings = json.dumps(
                {
                    "tenant_id": GUID,
                    "audience": f"api://{GUID}",
                    "allowed_client_app_ids": [GUID, SECOND_CLIENT_GUID],
                    "caller_values": f"<value>{GUID}</value>",
                    "backend_url": "https://example.services.ai.azure.com/api/projects/test/agents/customer-support-escalation-agent/endpoint/protocols/openai",
                    "tokens_per_minute": 30000,
                    "emit_token_metrics": True,
                    "enable_streaming": False,
                }
            )
            expression = f"jsonencode(templatefile({template_path}, {bindings}))\n"
            rendered = _run_terraform(
                [
                    "console",
                    "-no-color",
                    "-var=subscription_id=00000000-0000-0000-0000-000000000000",
                ],
                cwd=work_dir,
                env=env,
                stdin_text=expression,
            )
            self.assertEqual(
                rendered.returncode,
                0,
                f"Policy rendering failed:\nSTDOUT:\n{rendered.stdout}\nSTDERR:\n{rendered.stderr}",
            )

            xml_text = json.loads(json.loads(rendered.stdout.strip()))
            policy = ET.fromstring(xml_text)

            inbound = policy.find("inbound")
            backend = policy.find("backend")
            on_error = policy.find("on-error")
            self.assertIsNotNone(inbound, "Policy missing <inbound> section.")
            self.assertIsNotNone(backend, "Policy missing <backend> section.")
            self.assertIsNotNone(on_error, "Policy missing <on-error> section.")
            assert inbound is not None and backend is not None and on_error is not None

            auth = inbound.find("validate-azure-ad-token")
            self.assertIsNotNone(auth, "Policy missing <validate-azure-ad-token>.")
            assert auth is not None
            self.assertEqual(auth.attrib.get("tenant-id"), GUID)
            self.assertEqual(auth.findtext("audiences/audience"), f"api://{GUID}")
            client_app_ids = [
                elem.text for elem in auth.findall("client-application-ids/application-id")
            ]
            self.assertEqual(client_app_ids, [GUID, SECOND_CLIENT_GUID])
            claim = auth.find("required-claims/claim")
            self.assertIsNotNone(claim, "Policy missing oid required-claims check.")
            assert claim is not None
            self.assertEqual(claim.attrib.get("name"), "oid")
            self.assertEqual(claim.findtext("value"), GUID)

            backend_service = inbound.find("set-backend-service")
            self.assertIsNotNone(backend_service)
            assert backend_service is not None
            self.assertRegex(
                backend_service.attrib.get("base-url", ""),
                r"/agents/customer-support-escalation-agent/endpoint/protocols/openai$",
            )

            managed_identity = inbound.find("authentication-managed-identity")
            self.assertIsNotNone(managed_identity)
            assert managed_identity is not None
            self.assertEqual(managed_identity.attrib.get("resource"), "https://ai.azure.com")

            rewrite_uri = inbound.find("rewrite-uri")
            self.assertIsNotNone(rewrite_uri)
            assert rewrite_uri is not None
            self.assertEqual(rewrite_uri.attrib.get("copy-unmatched-params"), "false")

            validate_content = inbound.find("validate-content")
            self.assertIsNotNone(validate_content)
            assert validate_content is not None
            self.assertEqual(validate_content.attrib.get("max-size"), "65536")

            rate_limit = inbound.find("rate-limit-by-key")
            self.assertIsNotNone(rate_limit)
            assert rate_limit is not None
            self.assertEqual(rate_limit.attrib.get("calls"), "10")

            token_limit = inbound.find("azure-openai-token-limit")
            self.assertIsNotNone(token_limit)
            assert token_limit is not None
            self.assertEqual(token_limit.attrib.get("tokens-per-minute"), "30000")

            token_metric = inbound.find("azure-openai-emit-token-metric")
            self.assertIsNotNone(token_metric)
            assert token_metric is not None
            self.assertEqual(token_metric.attrib.get("namespace"), "foundry-reviews")

            forward_request = backend.find("forward-request")
            self.assertIsNotNone(forward_request)
            assert forward_request is not None
            self.assertEqual(forward_request.attrib.get("timeout"), "180")

            inbound_set_body = inbound.findtext("set-body") or ""
            self.assertIn('JProperty("store", false)', inbound_set_body)
            self.assertIn('JProperty("stream", false)', inbound_set_body)

            error_set_body = on_error.findtext("return-response/set-body") or ""
            self.assertNotRegex(
                error_set_body,
                r"LastError\.(Message|Details)",
                "Error handler must not leak backend exception messages or details.",
            )

    def test_rendered_ai_gateway_policies_and_security_controls(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="tf-ai-gateway-policy-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_VARIABLES, work_dir / "variables.tf")

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(init_result.returncode, 0, init_result.stderr)

            models_template = json.dumps(AI_GATEWAY_MODELS_POLICY_TEMPLATE.as_posix())
            models_bindings = json.dumps(
                {
                    "tenant_id": GUID,
                    "audience": f"api://{GUID}",
                    "allowed_client_app_ids": [GUID, SECOND_CLIENT_GUID],
                    "caller_values": f"<value>{GUID}</value>",
                    "requests_per_minute": 40,
                    "tokens_per_minute": 80000,
                    "content_safety_backend_id": "foundry-content-safety",
                    "content_safety_threshold": 4,
                    "backend_id": "foundry-openai-pool",
                    "enable_streaming": True,
                }
            )
            models_rendered = _run_terraform(
                [
                    "console",
                    "-no-color",
                    "-var=subscription_id=00000000-0000-0000-0000-000000000000",
                ],
                cwd=work_dir,
                env=env,
                stdin_text=f"jsonencode(templatefile({models_template}, {models_bindings}))\n",
            )
            self.assertEqual(models_rendered.returncode, 0, models_rendered.stderr)

            models_policy = ET.fromstring(json.loads(json.loads(models_rendered.stdout.strip())))
            inbound = models_policy.find("inbound")
            backend = models_policy.find("backend")
            on_error = models_policy.find("on-error")
            assert inbound is not None and backend is not None and on_error is not None

            self.assertEqual(inbound.find("validate-azure-ad-token").attrib.get("tenant-id"), GUID)
            self.assertEqual(inbound.find("rate-limit-by-key").attrib.get("calls"), "40")
            self.assertEqual(
                inbound.find("azure-openai-token-limit").attrib.get("tokens-per-minute"),
                "80000",
            )
            models_validate = inbound.find("validate-content")
            self.assertIsNotNone(models_validate)
            assert models_validate is not None
            self.assertEqual(models_validate.attrib.get("max-size"), "65536")
            models_set_body = inbound.findtext("set-body") or ""
            self.assertIn('body["store"] = false;', models_set_body)
            safety = inbound.find("llm-content-safety")
            self.assertIsNotNone(safety)
            assert safety is not None
            self.assertEqual(safety.attrib.get("backend-id"), "foundry-content-safety")
            self.assertEqual(safety.attrib.get("shield-prompt"), "true")
            self.assertEqual(
                inbound.find("azure-openai-emit-token-metric").attrib.get("namespace"),
                "foundry-ai-gateway",
            )
            self.assertEqual(
                inbound.find("authentication-managed-identity").attrib.get("resource"),
                "https://cognitiveservices.azure.com",
            )
            self.assertEqual(
                inbound.find("set-backend-service").attrib.get("backend-id"),
                "foundry-openai-pool",
            )
            self.assertEqual(
                backend.find("forward-request").attrib.get("buffer-response"),
                "false",
            )
            self.assertNotRegex(
                on_error.findtext("return-response/set-body") or "",
                r"LastError\.(Message|Details)",
            )

            mcp_template = json.dumps(AI_GATEWAY_MCP_POLICY_TEMPLATE.as_posix())
            mcp_bindings = json.dumps(
                {
                    "tenant_id": GUID,
                    "audience": f"api://{GUID}",
                    "allowed_client_app_ids": [GUID],
                    "caller_values": f"<value>{GUID}</value>",
                    "mcp_calls_per_minute": 90,
                    "backend_id": "workbench-mcp",
                    "mcp_backend_token_named_value": "ai-gateway-mcp-backend-token",
                }
            )
            mcp_rendered = _run_terraform(
                [
                    "console",
                    "-no-color",
                    "-var=subscription_id=00000000-0000-0000-0000-000000000000",
                ],
                cwd=work_dir,
                env=env,
                stdin_text=f"jsonencode(templatefile({mcp_template}, {mcp_bindings}))\n",
            )
            self.assertEqual(mcp_rendered.returncode, 0, mcp_rendered.stderr)

            mcp_policy = ET.fromstring(json.loads(json.loads(mcp_rendered.stdout.strip())))
            mcp_inbound = mcp_policy.find("inbound")
            mcp_on_error = mcp_policy.find("on-error")
            assert mcp_inbound is not None and mcp_on_error is not None
            self.assertEqual(mcp_inbound.find("validate-azure-ad-token").attrib.get("tenant-id"), GUID)
            self.assertEqual(mcp_inbound.find("rate-limit-by-key").attrib.get("calls"), "90")
            mcp_rewrite = mcp_inbound.find("choose/when/rewrite-uri")
            self.assertIsNotNone(mcp_rewrite)
            assert mcp_rewrite is not None
            self.assertEqual(mcp_rewrite.attrib.get("template"), "")
            self.assertEqual(mcp_rewrite.attrib.get("copy-unmatched-params"), "false")
            mcp_headers = [(el.attrib.get("name"), el.attrib.get("exists-action"), el.findtext("value")) for el in mcp_inbound.findall("set-header")]
            self.assertIn(("Authorization", "delete", None), mcp_headers)
            self.assertIn(("X-Workbench-Request", "override", "1"), mcp_headers)
            self.assertIn(("Authorization", "override", "Bearer {{ai-gateway-mcp-backend-token}}"), mcp_headers)
            self.assertEqual(
                mcp_inbound.find("set-backend-service").attrib.get("backend-id"),
                "workbench-mcp",
            )
            self.assertNotRegex(
                mcp_on_error.findtext("return-response/set-body") or "",
                r"LastError\.(Message|Details)",
            )


if __name__ == "__main__":
    unittest.main()
