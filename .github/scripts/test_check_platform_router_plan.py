import contextlib
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import check_lab_terraform_plan as lab
import check_platform_router_plan as diagnostic
import reconcile_runner_state as reconcile
from test_check_lab_terraform_plan import SUBSCRIPTION, archive, environment, protected_config

ACCOUNT = (
    f"/subscriptions/{SUBSCRIPTION}/resourceGroups/rg-private"
    "/providers/Microsoft.CognitiveServices/accounts/foundry-private"
)
PRINCIPAL = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
INPUT_NAME = "platform/private.tfvars"


def state_object():
    return {
        "version": 4,
        "serial": 12,
        "lineage": "private-lineage",
        "outputs": {"foundry_account_id": {"value": ACCOUNT}},
        "resources": [{
            "mode": "managed", "type": "azurerm_role_assignment", "name": "deployer_foundry_user",
            "instances": [{"attributes": {"principal_id": PRINCIPAL}}],
        }],
    }


def values():
    return {
        "subscription_id": SUBSCRIPTION,
        "deployment_principal_id": PRINCIPAL,
        "model_router_deployment": deepcopy(diagnostic.ROUTER_INPUT),
        "jumpbox_secret_required": False,
    }


def rai_policy_change(action="create"):
    after = {
        "type": diagnostic.RAI_POLICY_TYPE,
        "name": diagnostic.RAI_POLICY_NAME,
        "parent_id": ACCOUNT,
        "tags": {"environment": "dev", "managed-by": "terraform", "workload": "azure-ai-foundry"},
        "body": diagnostic.rai_policy_body(),
    }
    if action == "no-op":
        after = {**after, "id": ACCOUNT + "/raiPolicies/" + diagnostic.RAI_POLICY_NAME, "output": {}}
        return {
            "address": diagnostic.RAI_POLICY, "mode": "managed",
            "change": {"actions": ["no-op"], "before": deepcopy(after), "after": after, "after_unknown": {}},
        }
    return {
        "address": diagnostic.RAI_POLICY, "mode": "managed",
        "change": {
            "actions": [action], "before": None, "after": after,
            "after_unknown": {
                "id": True, "output": True, "location": True, "tags": {},
                "body": {"properties": {"contentFilters": [{} for _ in range(9)]}},
            },
        },
    }


def fixed_deployment_change(
    key="primary",
    name="gpt-4.1",
    model=None,
    *,
    action="update",
    before_policy=diagnostic.RAI_POLICY_BASE_NAME,
):
    model = model or {"format": "OpenAI", "name": "gpt-4.1", "version": "2025-04-14"}
    base_props = {
        "model": deepcopy(model),
        "versionUpgradeOption": "OnceNewDefaultVersionAvailable",
    }
    before_props = dict(base_props)
    if before_policy is not None:
        before_props["raiPolicyName"] = before_policy
    after_props = {**base_props, "raiPolicyName": diagnostic.RAI_POLICY_NAME}
    common = {
        "type": "Microsoft.CognitiveServices/accounts/deployments@2025-06-01",
        "name": name,
        "parent_id": ACCOUNT,
        "id": f"{ACCOUNT}/deployments/{name}",
        "schema_validation_enabled": False,
        "tags": None,
        "location": None,
    }
    sku = {"name": "GlobalStandard", "capacity": 10}
    if action == "no-op":
        state = {**common, "body": {"sku": sku, "properties": after_props}, "output": {"id": common["id"]}}
        return {
            "address": f'{diagnostic.FIXED_DEPLOYMENT_PREFIX}"{key}"]', "mode": "managed",
            "change": {"actions": ["no-op"], "before": deepcopy(state), "after": state, "after_unknown": {}},
        }
    before = {**common, "body": {"sku": deepcopy(sku), "properties": before_props}, "output": {"id": common["id"]}}
    after = {**common, "body": {"sku": sku, "properties": after_props}, "output": None}
    return {
        "address": f'{diagnostic.FIXED_DEPLOYMENT_PREFIX}"{key}"]', "mode": "managed",
        "change": {
            "actions": [action], "before": before, "after": after,
            "after_unknown": {"output": True, "body": {"properties": {"model": {}}, "sku": {}}},
        },
    }


def plan():
    body = diagnostic.router_body()
    variables = {key: {"value": value} for key, value in values().items() if key != "jumpbox_secret_required"}
    variables.update({
        "model_deployment": {"value": {
            "deployment_name": "gpt-4.1", "format": "OpenAI", "name": "gpt-4.1", "version": "2025-04-14",
        }},
        "additional_model_deployments": {"value": {}},
    })
    return {
        "format_version": "1.0", "errored": False, "complete": True,
        "variables": variables,
        "resource_changes": [
            {
                "address": diagnostic.DEPLOYMENT, "mode": "managed",
                "change": {
                    "actions": ["create"], "before": None,
                    "after": {
                        "type": "Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview",
                        "name": "model-router", "parent_id": ACCOUNT, "body": body,
                    },
                    "after_unknown": {"body": {"properties": {
                        "model": {}, "routing": {"models": [{} for _ in diagnostic.ROUTER_MODELS]},
                    }}},
                },
            },
            {
                "address": diagnostic.READBACK, "mode": "data", "type": "azapi_resource",
                "change": {
                    "actions": ["read"], "before": None,
                    "after": {
                        "type": "Microsoft.CognitiveServices/accounts/deployments@2025-12-01",
                        "response_export_values": ["properties.routing"],
                    },
                    "after_unknown": {"output": True, "resource_id": True},
                },
            },
            rai_policy_change("create"),
            fixed_deployment_change("primary", "gpt-4.1", action="update"),
            {
                "address": "azapi_resource.jumpbox[0]", "mode": "managed",
                "change": {"actions": ["no-op"], "before": {}, "after": {}, "after_unknown": {}},
            },
        ],
        "output_changes": {
            "model_router_deployment_name": {"actions": ["create"], "after_unknown": True},
            "model_deployment_names": {
                "actions": ["update"], "before": ["gpt-4.1"],
                "after": ["gpt-4.1", None], "after_unknown": [False, True],
            },
            "model_preview_encrypted_reasoning": {
                "actions": ["create"], "before": None,
                "after": {"gpt-4.1": False}, "after_unknown": False,
            },
            "foundry_account_id": {"actions": ["no-op"]},
        },
        "checks": [{
            "address": {
                "kind": "resource", "mode": "data", "type": "azapi_resource",
                "name": "model_router_routing", "module": "module.model_router",
                "to_display": "module.model_router.data.azapi_resource.model_router_routing",
            },
            "status": "unknown",
            "instances": [{
                "address": {"module": "module.model_router", "instance_key": 0, "to_display": diagnostic.READBACK},
                "status": "unknown",
            }],
        }],
    }


class ConfigurationAndStateTests(unittest.TestCase):
    def test_only_a_protected_tfvars_blob_under_the_state_prefix_is_accepted(self):
        with patch.object(diagnostic, "lab_configuration", return_value=protected_config()):
            runtime = diagnostic.configuration({"TF_PLATFORM_INPUT_BLOB": INPUT_NAME})
            self.assertEqual(runtime["PLATFORM_INPUT_BLOB"], INPUT_NAME)
            for name in ("", "../escape.tfvars", "/private.tfvars", "one//two.tfvars", "one\\two.tfvars",
                         "file.tfstate", "one/two/three/four.tfvars", "private.tfvars?x=1"):
                with self.subTest(name=name), self.assertRaises(diagnostic.CheckError):
                    diagnostic.configuration({"TF_PLATFORM_INPUT_BLOB": name})

    def test_platform_state_and_inputs_preserve_existing_principal(self):
        platform = diagnostic.platform_state(json.dumps(state_object()).encode(), SUBSCRIPTION)
        self.assertEqual(platform, {"account": ACCOUNT, "principal": PRINCIPAL})
        diagnostic.validate_inputs(values(), platform, SUBSCRIPTION)
        for change in (
            lambda item: item.update(deployment_principal_id=None),
            lambda item: item.update(deployment_principal_id=SUBSCRIPTION),
            lambda item: item.update(subscription_id=PRINCIPAL),
            lambda item: item["model_router_deployment"].update(routing_mode="quality"),
            lambda item: item.update(jumpbox_secret_required=True),
            lambda item: item.update(jumpbox_secret_required=None),
        ):
            item = values()
            change(item)
            with self.subTest(item=item), self.assertRaises(diagnostic.CheckError):
                diagnostic.validate_inputs(item, platform, SUBSCRIPTION)

    def test_invalid_or_wrong_platform_state_is_rejected_without_values(self):
        for change in (
            lambda item: item.update(version=3),
            lambda item: item["outputs"].update(foundry_account_id="not-an-output"),
            lambda item: item["outputs"]["foundry_account_id"].update(value=ACCOUNT.replace(SUBSCRIPTION, PRINCIPAL)),
            lambda item: item["resources"].clear(),
            lambda item: item["resources"].append(deepcopy(item["resources"][0])),
            lambda item: item["resources"][0]["instances"][0]["attributes"].update(principal_id="private-invalid"),
        ):
            item = state_object()
            change(item)
            with self.subTest(item=item), self.assertRaises(diagnostic.CheckError) as raised:
                diagnostic.platform_state(json.dumps(item).encode(), SUBSCRIPTION)
            self.assertNotIn("private-invalid", str(raised.exception))
            self.assertNotIn(ACCOUNT, str(raised.exception))

    def test_state_snapshot_ignores_only_lock_etag_changes(self):
        old = (b"private-state", "etag-a", {"x-ms-meta-test": "private"})
        self.assertTrue(diagnostic.snapshot_unchanged(diagnostic.PLATFORM_STATE, old, (old[0], "etag-b", old[2])))
        self.assertFalse(diagnostic.snapshot_unchanged(diagnostic.PLATFORM_STATE, old, (b"other", old[1], old[2])))
        self.assertFalse(diagnostic.snapshot_unchanged(diagnostic.PLATFORM_STATE, old, (old[0], old[1], {})))
        self.assertFalse(diagnostic.snapshot_unchanged(INPUT_NAME, old, (old[0], "etag-b", old[2])))


class SourceAndTerraformTests(unittest.TestCase):
    def test_platform_source_stages_only_the_checked_revision_without_automatic_inputs(self):
        files = [("terraform/main.tf", b"terraform {}"), ("terraform/variables.tf", b"variable \"x\" {}")]
        completed = subprocess.CompletedProcess([], 0, stdout=archive(files), stderr=b"")
        with tempfile.TemporaryDirectory() as folder:
            with (patch.object(lab.shutil, "which", return_value="git"),
                  patch.object(lab.subprocess, "run", return_value=completed) as process):
                root = lab.stage_sources(Path(folder), environment(), kind="platform")
            self.assertEqual((root / "main.tf").read_bytes(), b"terraform {}")
            self.assertEqual(process.call_args.args[0][-1], "terraform")
            self.assertNotIn("ACTIONS_ID_TOKEN_REQUEST_TOKEN", process.call_args.kwargs["env"])
        for extra in (
            ("terraform/private.auto.tfvars", b"private"),
            ("terraform/terraform.tfvars.json", b"private"),
            ("terraform/../../escape", b"private"),
            ("terraform/..\\..\\escape", b"private"),
            ("workbench/infra/main.tf", b"private"),
            ("terraform/link", None),
        ):
            completed = subprocess.CompletedProcess([], 0, stdout=archive(files + [extra]), stderr=b"")
            with tempfile.TemporaryDirectory() as folder:
                with (patch.object(lab.shutil, "which", return_value="git"),
                      patch.object(lab.subprocess, "run", return_value=completed),
                      self.assertRaises(diagnostic.CheckError)):
                    lab.stage_sources(Path(folder), environment(), kind="platform")

    @unittest.skipUnless(shutil.which("git"), "Git is not installed")
    def test_real_git_archive_stages_the_existing_committed_platform_source(self):
        executable = shutil.which("git")
        revision = subprocess.run(
            [executable, "-C", str(lab.ROOT), "rev-parse", "HEAD"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
        ).stdout.decode().strip()
        with tempfile.TemporaryDirectory() as folder:
            root = lab.stage_sources(Path(folder), {**environment(), "GITHUB_SHA": revision}, kind="platform")
            self.assertTrue((root / "main.tf").is_file())
            self.assertTrue((root / "variables.tf").is_file())
            self.assertFalse((root / "terraform.tfvars").exists())

    def test_private_backend_overlay_and_command_allowlist_never_apply_or_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            diagnostic.write_backend(root)
            overlay = (root / "runner-diagnostic.tf").read_text()
            self.assertIn('backend "azurerm" {}', overlay)
            self.assertIn('source = "azure/modtm"', overlay)
            self.assertIn("enabled = false", overlay)
            with self.assertRaises(diagnostic.CheckError):
                diagnostic.write_backend(root)
            instance = object.__new__(diagnostic.PlatformTerraform)
            instance.scratch = root
            instance.inputs = root / "inputs.tfvars"
            with patch.object(reconcile.Terraform, "command", return_value=b"ok") as command:
                instance.command("plan", "-input=false", "-detailed-exitcode", "-refresh=true", "-lock=true",
                                 "-lock-timeout=5m", f"-var-file={instance.inputs}",
                                 f"-out={root / diagnostic.SAVED_PLAN}", allowed=(0, 2))
                self.assertEqual(command.call_count, 1)
                for args in (
                    ("apply", str(root / diagnostic.SAVED_PLAN)),
                    ("plan", "-target=module.model_router"),
                    ("plan", "-refresh=false"),
                    ("state", "push", "private"),
                ):
                    with self.subTest(args=args), self.assertRaises(diagnostic.CheckError):
                        instance.command(*args)
                self.assertEqual(command.call_count, 1)

    @unittest.skipUnless(shutil.which("terraform"), "Terraform is not installed")
    def test_console_secret_preflight_evaluates_without_reading_a_vault(self):
        executable = shutil.which("terraform")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "main.tf").write_text(
                'variable "subscription_id" { default = "fixture" }\n'
                'variable "deployment_principal_id" { default = "fixture" }\n'
                'variable "model_router_deployment" { default = null }\n'
                'variable "enable_jumpbox" { type = bool }\n'
                'variable "jumpbox_admin_secret" { type = object({ name = string }) }\n',
                encoding="utf-8",
            )
            env = {
                key: value for key, value in os.environ.items()
                if not key.startswith(("TF_", "ARM_", "AZURE_", "MODTM_"))
            }
            env.update({"TF_IN_AUTOMATION": "true", "TF_INPUT": "0"})
            for enabled, secret, expected in (
                ("false", '{name="fixture"}', False), ("true", "null", False),
                ("true", '{name="fixture"}', True),
            ):
                with self.subTest(enabled=enabled, secret=secret):
                    result = subprocess.run(
                        [executable, f"-chdir={root}", "console", "-no-color",
                         f"-var=enable_jumpbox={enabled}", f"-var=jumpbox_admin_secret={secret}"],
                        env=env, input=diagnostic.CONSOLE_INPUT, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    decoded = json.loads(json.loads(result.stdout))
                    self.assertIs(decoded["jumpbox_secret_required"], expected)

    def test_backend_overlay_resolves_the_existing_azure_telemetry_provider_offline(self):
        executable = shutil.which("terraform")
        providers = lab.ROOT / "terraform" / ".terraform" / "providers"
        if not executable or not (providers / "registry.terraform.io" / "azure" / "modtm").is_dir():
            self.skipTest("Terraform and the local Azure telemetry provider cache are required")
        folder = tempfile.TemporaryDirectory()
        try:
            root = Path(folder.name)
            diagnostic.write_backend(root)
            (root / "main.tf").write_text('module "dependent" {\n  source = "./dependent"\n}\n', encoding="utf-8")
            child = root / "dependent"
            child.mkdir()
            (child / "main.tf").write_text(
                'terraform {\n  required_providers {\n    modtm = {\n      source = "azure/modtm"\n    }\n  }\n}\n',
                encoding="utf-8",
            )
            config = root / "terraform.rc"
            config.write_text("disable_checkpoint = true\n", encoding="utf-8")
            env = {
                key: value for key, value in os.environ.items()
                if not key.startswith(("TF_", "ARM_", "AZURE_", "MODTM_"))
            }
            env.update({"TF_CLI_CONFIG_FILE": str(config), "TF_IN_AUTOMATION": "true", "TF_INPUT": "0"})
            for args in (
                ("init", "-backend=false", f"-plugin-dir={providers}", "-no-color"),
                ("validate", "-no-color"),
            ):
                result = subprocess.run(
                    [executable, f"-chdir={root}", *args], env=env, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, check=False,
                )
                self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))
        finally:
            # Windows may briefly retain the provider executable after Terraform exits.
            for attempt in range(20):
                try:
                    folder.cleanup()
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.1)


class DiagnosticRunTests(unittest.TestCase):
    def run_fixture(self, failure=None):
        state = json.dumps(state_object()).encode()
        private_inputs = b'{"value": "private-input-content"}'
        calls = []

        class FakeBlobs:
            def __init__(self, environ):
                self.counts = {}
                self.asserted_name = environ["PLATFORM_INPUT_BLOB"]

            def snapshot(self, name):
                calls.append(("snapshot", name))
                self.counts[name] = self.counts.get(name, 0) + 1
                later = self.counts[name] > 1
                if name == diagnostic.PLATFORM_STATE:
                    if failure == "state" and later:
                        return b"changed", "new-etag", {}
                    return state, "new-etag" if later else "old-etag", {}
                if name != self.asserted_name:
                    raise AssertionError("Unexpected blob access")
                if failure == "inputs" and later:
                    return private_inputs, "new-etag", {}
                return private_inputs, "input-etag", {}

        class FakeTerraform:
            def __init__(self, root, scratch, environ, inputs):
                calls.append(("terraform-init",))
                if inputs != private_inputs or not (root / "runner-diagnostic.tf").is_file():
                    raise AssertionError("The reviewed source and protected inputs are required")

            def inputs_resolved(self):
                calls.append(("console",))
                result = values()
                if failure == "principal":
                    result["deployment_principal_id"] = SUBSCRIPTION
                if failure == "secret":
                    result["jumpbox_secret_required"] = True
                return result

            def full_plan(self):
                calls.append(("plan",))
                result = plan()
                if failure == "drift":
                    result["resource_changes"][-1]["change"]["actions"] = ["update"]
                if failure == "plan":
                    result["complete"] = False
                return result, 2

        def fake_stage(scratch, runtime, *, kind):
            self.assertEqual(kind, "platform")
            root = scratch / "staged"
            (root / "modules" / "model-router").mkdir(parents=True)
            if failure != "source":
                (root / "guardrails.tf").write_text("", encoding="utf-8")
                (root / "model-router.tf").write_text("", encoding="utf-8")
            (root / "modules" / "model-router" / "main.tf").write_text("", encoding="utf-8")
            return root

        with tempfile.TemporaryDirectory() as folder:
            environ = environment(folder)
            environ["TF_PLATFORM_INPUT_BLOB"] = INPUT_NAME
            with (patch.object(lab, "validate_backend"),
                  patch.object(diagnostic, "PlatformBlobs", FakeBlobs),
                  patch.object(diagnostic, "PlatformTerraform", FakeTerraform),
                  patch.object(diagnostic, "stage_sources", side_effect=fake_stage),
                  contextlib.redirect_stdout(io.StringIO()) as output):
                if failure:
                    with self.assertRaises(diagnostic.CheckError):
                        diagnostic.run(environ)
                else:
                    diagnostic.run(environ)
            self.assertEqual(list(Path(folder).iterdir()), [])
        for value in (ACCOUNT, PRINCIPAL, "private-input-content", INPUT_NAME, "private-lineage"):
            self.assertNotIn(value, output.getvalue())
        self.assertNotIn(("apply",), calls)
        if failure in ("principal", "secret", "source"):
            self.assertNotIn(("plan",), calls)
        elif not failure:
            self.assertIn(("plan",), calls)
            self.assertIn('"rai_policy": "create"', output.getvalue())
            self.assertIn('"fixed_deployment_rai_updates": 1', output.getvalue())
            self.assertIn('"router_deployment": "create"', output.getvalue())
            self.assertIn("no infrastructure apply ran", output.getvalue())
            self.assertEqual(
                [item for item in calls if item[0] == "snapshot"],
                [("snapshot", diagnostic.PLATFORM_STATE), ("snapshot", INPUT_NAME),
                 ("snapshot", diagnostic.PLATFORM_STATE), ("snapshot", INPUT_NAME)],
            )
        elif failure != "drift":
            self.assertEqual(output.getvalue(), "")
        else:
            self.assertIn('"known_unrelated_changes": [', output.getvalue())

    def test_full_diagnostic_is_redacted_plan_only_and_cleans_scratch(self):
        self.run_fixture()

    def test_input_state_and_plan_failures_stop_without_applying(self):
        for failure in ("state", "inputs", "principal", "secret", "source", "plan", "drift"):
            with self.subTest(failure=failure):
                self.run_fixture(failure)

    def test_protected_workflow_is_manual_main_only_and_has_no_apply(self):
        workflow = (lab.ROOT / ".github" / "workflows" / "check-platform-router-plan.yml").read_text()
        for required in (
            "workflow_dispatch:", "github.ref == 'refs/heads/main'", "terraform-state-access",
            "cancel-in-progress: false", "[self-hosted, linux, lab-runner]", "environment: terraform-state",
            "id-token: write", "persist-credentials: false", "terraform_wrapper: false",
            "secrets.TF_LAB_PLAN_CONFIG", "secrets.TF_PLATFORM_INPUT_BLOB", "if: always()", "--cleanup",
        ):
            self.assertIn(required, workflow)
        for forbidden in ("pull_request:", "upload-artifact", "terraform apply", "-target", "-refresh=false",
                          "-lock=false"):
            self.assertNotIn(forbidden, workflow)


class PlanTests(unittest.TestCase):
    def test_exact_router_create_and_deferred_readback_are_redacted(self):
        result = diagnostic.summarize_plan(plan(), 2, values(), ACCOUNT)
        self.assertEqual(result["rai_policy"], "create")
        self.assertEqual(result["fixed_deployment_rai_updates"], 1)
        self.assertEqual(result["router_deployment"], "create")
        self.assertNotIn("router_patch", result)
        self.assertEqual(result["deferred_router_readback"], 1)
        self.assertEqual(result["other_nonpassing_checks"], 0)
        self.assertEqual(result["other_managed_changes"], 0)
        rendered = json.dumps(result)
        for private in (ACCOUNT, PRINCIPAL, "rg-private", "foundry-private", "gpt-4.1"):
            self.assertNotIn(private, rendered)

    def test_existing_rai_policy_with_router_create_is_accepted(self):
        value = plan()
        value["resource_changes"][2] = rai_policy_change("no-op")
        value["resource_changes"][3] = fixed_deployment_change("primary", "gpt-4.1", action="no-op")
        result = diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        self.assertEqual(result["rai_policy"], "no-op")
        self.assertEqual(result["fixed_deployment_rai_updates"], 0)
        self.assertEqual(result["router_deployment"], "create")
        self.assertEqual(result["other_managed_changes"], 0)

    def test_existing_router_requires_unchanged_known_outputs(self):
        value = plan()
        value["resource_changes"][0]["change"]["actions"] = ["no-op"]
        value["resource_changes"][1]["change"]["actions"] = ["no-op"]
        value["resource_changes"][2] = rai_policy_change("no-op")
        value["resource_changes"][3] = fixed_deployment_change("primary", "gpt-4.1", action="no-op")
        value["output_changes"]["model_router_deployment_name"] = {
            "actions": ["no-op"], "before": "model-router", "after": "model-router", "after_unknown": False,
        }
        value["output_changes"]["model_deployment_names"] = {
            "actions": ["no-op"], "before": ["gpt-4.1", "model-router"],
            "after": ["gpt-4.1", "model-router"], "after_unknown": False,
        }
        capabilities = {"gpt-4.1": False}
        value["output_changes"]["model_preview_encrypted_reasoning"] = {
            "actions": ["no-op"], "before": capabilities, "after": dict(capabilities), "after_unknown": False,
        }
        value["checks"][0]["status"] = "pass"
        value["checks"][0]["instances"][0]["status"] = "pass"
        value["resource_changes"].pop(1)
        value["prior_state"] = {"values": {"root_module": {"child_modules": [{
            "address": "module.model_router",
            "resources": [{
                "address": diagnostic.READBACK, "mode": "data", "type": "azapi_resource",
                "values": {
                    "type": "Microsoft.CognitiveServices/accounts/deployments@2025-12-01",
                    "resource_id": ACCOUNT + "/deployments/model-router",
                    "response_export_values": ["properties.routing"],
                    "output": {"properties": {"routing": {
                        "mode": "balanced", "models": deepcopy(diagnostic.ROUTER_MODELS),
                    }}},
                },
            }],
        }]}}}
        result = diagnostic.summarize_plan(value, 0, values(), ACCOUNT)
        self.assertEqual(result["rai_policy"], "no-op")
        self.assertEqual(result["fixed_deployment_rai_updates"], 0)
        self.assertEqual(result["router_deployment"], "no-op")
        for change in (
            lambda item: item["output_changes"]["model_router_deployment_name"].update(after_unknown=True),
            lambda item: item["output_changes"]["model_deployment_names"].update(after=["gpt-4.1"]),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"]["after"].update(
                **{"model-router": False}),
            lambda item: item["output_changes"].pop("model_router_deployment_name"),
            lambda item: item.pop("prior_state"),
            lambda item: item.pop("checks"),
            lambda item: item.update(checks=[]),
            lambda item: item["checks"][0]["instances"][0].update(status="unknown"),
            lambda item: item["prior_state"]["values"]["root_module"]["child_modules"][0]["resources"][0][
                "values"]["output"]["properties"]["routing"]["models"].pop(),
            lambda item: item["prior_state"]["values"]["root_module"]["child_modules"][0]["resources"].append(
                deepcopy(item["prior_state"]["values"]["root_module"]["child_modules"][0]["resources"][0])),
            lambda item: item["resource_changes"].__setitem__(1, rai_policy_change("create")),
            lambda item: item["resource_changes"].__setitem__(
                2, fixed_deployment_change("primary", "gpt-4.1", action="update")),
        ):
            item = deepcopy(value)
            change(item)
            with self.subTest(item=item), self.assertRaises(diagnostic.CheckError):
                diagnostic.summarize_plan(item, 0, values(), ACCOUNT)

    def test_missing_duplicate_or_unchecked_router_readback_is_rejected(self):
        for mutate in (
            lambda value: value["resource_changes"].pop(1),
            lambda value: value["resource_changes"].append(deepcopy(value["resource_changes"][1])),
            lambda value: value.pop("checks"),
            lambda value: value.update(checks=[]),
            lambda value: value["checks"][0].pop("instances"),
            lambda value: value["checks"][0]["instances"][0].update(status="pass"),
        ):
            value = plan()
            mutate(value)
            with self.subTest(mutate=mutate), self.assertRaises(diagnostic.CheckError):
                diagnostic.summarize_plan(value, 2, values(), ACCOUNT)

    def test_partial_router_apply_requires_separate_recovery(self):
        value = plan()
        deployment = value["resource_changes"][0]["change"]
        deployment.update(actions=["no-op"], before=deepcopy(deployment["after"]))
        with self.assertRaisesRegex(diagnostic.CheckError, "verified Router no-op"):
            diagnostic.summarize_plan(value, 2, values(), ACCOUNT)

    def test_legacy_patch_state_and_router_updates_require_separate_recovery(self):
        for actions in (["no-op"], ["create"], ["update"], ["delete"], ["delete", "create"], ["forget"]):
            value = plan()
            value["resource_changes"].append({
                "address": diagnostic.LEGACY_PATCH, "mode": "managed",
                "change": {"actions": actions, "before": {}, "after": {}, "after_unknown": {}},
            })
            with self.subTest(actions=actions), self.assertRaisesRegex(
                    diagnostic.CheckError, "separately reviewed recovery"):
                diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        value = plan()
        value["resource_drift"] = [{
            "address": diagnostic.LEGACY_PATCH, "mode": "managed",
            "change": {"actions": ["no-op"], "before": {}, "after": {}, "after_unknown": {}},
        }]
        with self.assertRaisesRegex(diagnostic.CheckError, "separately reviewed recovery"):
            diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        for actions in (["update"], ["delete"], ["delete", "create"], ["create", "delete"], ["forget"]):
            value = plan()
            value["resource_changes"][0]["change"]["actions"] = actions
            with self.subTest(actions=actions), self.assertRaises(diagnostic.CheckError):
                diagnostic.summarize_plan(value, 2, values(), ACCOUNT)

    def test_preview_output_tracks_known_model_versions_and_deployment_aliases(self):
        value = plan()
        extra = {
            "known-alias": {"format": "OpenAI", "name": "gpt-4.1-mini", "version": "2025-04-14"},
            "reasoning-alias": {"format": "OpenAI", "name": "gpt-5-mini", "version": "2025-08-07"},
            "unknown-alias": {"format": "OpenAI", "name": "gpt-4.1", "version": "other"},
        }
        value["variables"]["additional_model_deployments"]["value"] = deepcopy(extra)
        value["resource_changes"][4:4] = [
            fixed_deployment_change("extra-known-alias", "known-alias", extra["known-alias"], before_policy=None),
            fixed_deployment_change(
                "extra-reasoning-alias", "reasoning-alias", extra["reasoning-alias"], action="no-op",
            ),
            fixed_deployment_change("extra-unknown-alias", "unknown-alias", extra["unknown-alias"], action="no-op"),
        ]
        names = ["gpt-4.1", "known-alias", "reasoning-alias", "unknown-alias"]
        value["output_changes"]["model_deployment_names"].update(
            before=names, after=names + [None], after_unknown=[False, False, False, False, True],
        )
        value["output_changes"]["model_preview_encrypted_reasoning"]["after"]["known-alias"] = False
        result = diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        self.assertEqual(result["preview_capability_output"], "create")
        self.assertEqual(result["fixed_deployment_rai_updates"], 2)
        self.assertEqual(result["other_managed_changes"], 0)
        updating = deepcopy(value)
        updating["output_changes"]["model_preview_encrypted_reasoning"].update(
            actions=["update"],
            before={"gpt-4.1": False, "known-alias": False, "model-router": False},
        )
        self.assertEqual(
            diagnostic.summarize_plan(updating, 2, values(), ACCOUNT)["preview_capability_output"],
            "update",
        )
        for change in (
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"]["after"].update(
                **{"model-router": False}),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"]["after"].update(
                **{"reasoning-alias": False}),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"]["after"].update(
                **{"unknown-alias": False}),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"]["after"].update(
                **{"known-alias": True}),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"]["after"].update(
                **{"known-alias": 0}),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"].update(after_unknown=True),
            lambda item: item["output_changes"]["model_preview_encrypted_reasoning"].update(actions=["delete"]),
            lambda item: item["output_changes"].pop("model_preview_encrypted_reasoning"),
            lambda item: item["variables"]["model_deployment"].update(value="invalid"),
            lambda item: item["variables"]["additional_model_deployments"].update(value="invalid"),
            lambda item: item["output_changes"]["model_deployment_names"].update(before=["gpt-4.1"]),
        ):
            item = deepcopy(value)
            change(item)
            with self.subTest(change=change), self.assertRaises(diagnostic.CheckError):
                diagnostic.summarize_plan(item, 2, values(), ACCOUNT)

        non_reasoning_only = [
            {"format": "OpenAI", "name": "gpt-4.1", "version": "2025-04-14"},
            {"format": "OpenAI", "name": "gpt-4.1-mini", "version": "2025-04-14"},
        ]
        with patch.object(diagnostic, "ROUTER_MODELS", non_reasoning_only):
            router_input = {**diagnostic.ROUTER_INPUT, "models": deepcopy(non_reasoning_only)}
            with patch.object(diagnostic, "ROUTER_INPUT", router_input):
                subset_plan = plan()
                subset_plan["output_changes"]["model_preview_encrypted_reasoning"]["after"] = {
                    "gpt-4.1": False, "model-router": False,
                }
                self.assertEqual(
                    diagnostic.summarize_plan(subset_plan, 2, values(), ACCOUNT)["preview_capability_output"],
                    "create",
                )
                subset_plan["output_changes"]["model_preview_encrypted_reasoning"]["after"] = {"gpt-4.1": False}
                with self.assertRaises(diagnostic.CheckError):
                    diagnostic.summarize_plan(subset_plan, 2, values(), ACCOUNT)

    def test_disabled_triage_router_output_is_allowed_while_enabled_is_flagged(self):
        value = plan()
        value["output_changes"]["model_router_triage_deployment_name"] = {
            "actions": ["create"], "before": None, "after": None, "after_unknown": False,
        }
        result = diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        self.assertEqual(result["other_output_changes"], 0)
        enabled = deepcopy(value)
        enabled["output_changes"]["model_router_triage_deployment_name"] = {
            "actions": ["create"], "before": None, "after": "model-router-triage", "after_unknown": False,
        }
        self.assertEqual(diagnostic.summarize_plan(enabled, 2, values(), ACCOUNT)["other_output_changes"], 1)

    def test_default_router_subset_matches_terraform_variables_and_has_21_unique_models(self):
        self.assertEqual(len(diagnostic.ROUTER_MODELS), 21)
        keys = [(item["format"], item["name"], item["version"]) for item in diagnostic.ROUTER_MODELS]
        self.assertEqual(len(set(keys)), 21)
        self.assertFalse(diagnostic.router_without_encrypted_reasoning())
        variables_tf = (lab.ROOT / "terraform" / "variables.tf").read_text(encoding="utf-8")
        marker = 'variable "model_router_deployment"'
        self.assertIn(marker, variables_tf)
        block = variables_tf.split(marker, 1)[1].split("validation {", 1)[0]
        parsed = []
        for line in block.splitlines():
            stripped = line.strip()
            if stripped.startswith("{ format ="):
                parts = {}
                for part in stripped.strip("{}, ").split(","):
                    key, val = part.split("=", 1)
                    parts[key.strip()] = val.strip().strip('"')
                parsed.append(parts)
        self.assertEqual(parsed, diagnostic.ROUTER_MODELS)

    def test_unrelated_jumpbox_and_role_changes_are_reported_but_not_approved(self):
        value = plan()
        value["resource_changes"][-1]["change"]["actions"] = ["update"]
        value["resource_changes"].append({
            "address": "azurerm_role_assignment.jumpbox_foundry_project_manager[0]", "mode": "managed",
            "change": {"actions": ["delete", "create"], "before": {}, "after": {}},
        })
        result = diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        self.assertEqual(result["other_managed_changes"], 2)
        self.assertEqual(result["known_unrelated_changes"], ["jumpbox", "jumpbox_role"])

    def test_router_configuration_mismatches_are_rejected(self):
        for change in (
            lambda item: item["resource_changes"][0]["change"]["after"].update(parent_id=ACCOUNT + "-other"),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"]["routing"].update(
                mode="quality"),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"]["routing"][
                "models"].pop(),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"]["routing"][
                "models"].append({"format": "OpenAI", "name": "gpt-4o", "version": "2024-11-20"}),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"]["routing"][
                "models"][0].update(version="2025-01-01"),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"]["routing"][
                "models"][-1].update(format="OpenAI"),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"].update(
                raiPolicyName=diagnostic.RAI_POLICY_BASE_NAME),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"].update(
                raiPolicyName="other-policy"),
            lambda item: item["resource_changes"][0]["change"]["after"]["body"]["properties"].pop("raiPolicyName"),
            lambda item: item["resource_changes"][0]["change"]["after_unknown"]["body"]["properties"].update(
                raiPolicyName=True),
            lambda item: item["resource_changes"][0]["change"]["after"].update(
                type="Microsoft.CognitiveServices/accounts/deployments@2025-12-01"),
            lambda item: item["resource_changes"][0]["change"]["after_unknown"].update(parent_id=True),
            lambda item: item["resource_changes"][0]["change"]["after_unknown"].update(name=True),
            lambda item: item["resource_changes"][0]["change"]["after_unknown"].update(type=True),
            lambda item: item["resource_changes"][0]["change"]["after_unknown"].update(body=True),
            lambda item: item["resource_changes"][0]["change"].update(actions=["delete", "create"]),
            lambda item: item["resource_changes"].append(deepcopy(item["resource_changes"][0])),
            lambda item: item["variables"]["deployment_principal_id"].update(value=SUBSCRIPTION),
        ):
            item = plan()
            change(item)
            with self.subTest(item=item), self.assertRaises(diagnostic.CheckError) as raised:
                diagnostic.summarize_plan(item, 2, values(), ACCOUNT)
            self.assertNotIn(ACCOUNT, str(raised.exception))

    def test_rai_policy_configuration_mismatches_are_rejected(self):
        reordered = plan()
        reordered["resource_changes"][2]["change"]["after"]["body"]["properties"]["contentFilters"].reverse()
        self.assertEqual(diagnostic.summarize_plan(reordered, 2, values(), ACCOUNT)["rai_policy"], "create")
        for change in (
            lambda item: item["resource_changes"].pop(2),
            lambda item: item["resource_changes"].append(deepcopy(item["resource_changes"][2])),
            lambda item: item["resource_changes"][2].update(mode="data"),
            lambda item: item["resource_changes"][2]["change"].update(actions=["update"], before={}),
            lambda item: item["resource_changes"][2]["change"].update(actions=["delete"], before={}),
            lambda item: item["resource_changes"][2]["change"].update(actions=["delete", "create"], before={}),
            lambda item: item["resource_changes"][2]["change"].update(before={}),
            lambda item: item["resource_changes"][2]["change"]["after"].update(name="other-policy"),
            lambda item: item["resource_changes"][2]["change"]["after"].update(
                type="Microsoft.CognitiveServices/accounts/raiPolicies@2025-06-01"),
            lambda item: item["resource_changes"][2]["change"]["after"].update(parent_id=ACCOUNT + "-other"),
            lambda item: item["resource_changes"][2]["change"]["after"]["tags"].pop("managed-by"),
            lambda item: item["resource_changes"][2]["change"]["after"]["tags"].update(workload="other"),
            lambda item: item["resource_changes"][2]["change"]["after"]["body"]["properties"].update(
                mode="Asynchronous_filter"),
            lambda item: item["resource_changes"][2]["change"]["after"]["body"]["properties"].update(
                basePolicyName="Microsoft.Default"),
            lambda item: item["resource_changes"][2]["change"]["after"]["body"]["properties"]["contentFilters"].pop(),
            lambda item: item["resource_changes"][2]["change"]["after"]["body"]["properties"]["contentFilters"][0].update(
                severityThreshold="High"),
            lambda item: item["resource_changes"][2]["change"]["after"]["body"]["properties"]["contentFilters"][0].update(
                blocking=1),
            lambda item: item["resource_changes"][2]["change"]["after"]["body"]["properties"].update(extra=True),
            lambda item: item["resource_changes"][2]["change"]["after_unknown"].update(body=True),
            lambda item: item["resource_changes"][2]["change"]["after_unknown"].update(name=True),
            lambda item: item["resource_changes"][2]["change"]["after_unknown"].update(parent_id=True),
            lambda item: item["resource_changes"][2]["change"]["after_unknown"].update(tags=True),
        ):
            item = plan()
            change(item)
            with self.subTest(change=change), self.assertRaises(diagnostic.CheckError) as raised:
                diagnostic.summarize_plan(item, 2, values(), ACCOUNT)
            self.assertNotIn(ACCOUNT, str(raised.exception))
        noop_bad = plan()
        noop_bad["resource_changes"][2] = rai_policy_change("no-op")
        for mutate in (
            lambda entry: entry["change"].update(before=None),
            lambda entry: entry["change"]["after_unknown"].update(output=True),
            lambda entry: entry["change"]["before"]["tags"].update(environment="other"),
        ):
            item = deepcopy(noop_bad)
            mutate(item["resource_changes"][2])
            with self.subTest(mutate=mutate), self.assertRaises(diagnostic.CheckError):
                diagnostic.summarize_plan(item, 2, values(), ACCOUNT)

    def test_fixed_deployment_changes_outside_rai_policy_binding_are_rejected(self):
        for change in (
            lambda item: item["resource_changes"].pop(3),
            lambda item: item["resource_changes"].append(deepcopy(item["resource_changes"][3])),
            lambda item: item["resource_changes"].append(
                fixed_deployment_change("extra-unconfigured", "extra-unconfigured", action="no-op")),
            lambda item: item["resource_changes"][3].update(mode="data"),
            lambda item: item["resource_changes"][3]["change"].update(actions=["create"], before=None),
            lambda item: item["resource_changes"][3]["change"].update(actions=["delete"]),
            lambda item: item["resource_changes"][3]["change"].update(actions=["delete", "create"]),
            lambda item: item["resource_changes"][3]["change"]["after"]["body"]["properties"].update(
                raiPolicyName=diagnostic.RAI_POLICY_BASE_NAME),
            lambda item: item["resource_changes"][3]["change"]["after"]["body"]["properties"].pop("raiPolicyName"),
            lambda item: item["resource_changes"][3]["change"]["before"]["body"]["properties"].update(
                raiPolicyName="custom-policy"),
            lambda item: item["resource_changes"][3]["change"]["before"]["body"]["properties"].update(
                raiPolicyName=diagnostic.RAI_POLICY_NAME),
            lambda item: item["resource_changes"][3]["change"]["after"]["body"]["sku"].update(capacity=20),
            lambda item: item["resource_changes"][3]["change"]["after"]["body"]["properties"]["model"].update(
                version="2025-05-01"),
            lambda item: item["resource_changes"][3]["change"]["after"]["body"]["properties"].update(
                versionUpgradeOption="NoAutoUpgrade"),
            lambda item: item["resource_changes"][3]["change"]["after"].update(name="other-deployment"),
            lambda item: item["resource_changes"][3]["change"]["after"].update(parent_id=ACCOUNT + "-other"),
            lambda item: item["resource_changes"][3]["change"]["after"].update(tags={"env": "dev"}),
            lambda item: item["resource_changes"][3]["change"]["after"].update(output={"changed": True}),
            lambda item: item["resource_changes"][3]["change"]["after_unknown"].update(body=True),
            lambda item: item["resource_changes"][3]["change"]["after_unknown"].update(location=True),
            lambda item: item["resource_changes"][3]["change"]["after_unknown"].update(output={"nested": True}),
            lambda item: item["resource_changes"][3]["change"].update(
                after={k: v for k, v in item["resource_changes"][3]["change"]["after"].items() if k != "output"},
                before={k: v for k, v in item["resource_changes"][3]["change"]["before"].items() if k != "output"},
                after_unknown={"output": {"nested": True}},
            ),
        ):
            item = plan()
            change(item)
            with self.subTest(change=change), self.assertRaises(diagnostic.CheckError) as raised:
                diagnostic.summarize_plan(item, 2, values(), ACCOUNT)
            self.assertNotIn(ACCOUNT, str(raised.exception))
            self.assertNotIn("gpt-4.1", str(raised.exception))

    def test_unrelated_outputs_reads_imports_drift_and_checks_are_visible(self):
        value = plan()
        value["resource_changes"].append({
            "address": "data.private", "mode": "data", "change": {"actions": ["read"], "before": None, "after": {}},
        })
        value["resource_changes"][0]["change"]["importing"] = {"id": "private-import"}
        value["resource_drift"] = [{
            "address": "azapi_resource.jumpbox[0]", "mode": "managed",
            "change": {"actions": ["update"], "before": {}, "after": {}},
        }]
        value["output_changes"]["private"] = {"actions": ["update"]}
        value["checks"].append({"address": {"to_display": "private"}, "status": "unknown"})
        result = diagnostic.summarize_plan(value, 2, values(), ACCOUNT)
        self.assertEqual(
            (result["other_deferred_reads"], result["imports"], result["refreshed_drift"],
             result["other_output_changes"], result["other_nonpassing_checks"]),
            (1, 1, 1, 1, 1),
        )
        self.assertNotIn("private-import", json.dumps(result))

    def test_incomplete_or_inconsistent_plans_are_rejected(self):
        for change in (
            lambda item: item.update(complete=False),
            lambda item: item.update(errored=True),
            lambda item: item.update(deferred_changes=[{}]),
            lambda item: item.update(action_invocations=[{}]),
            lambda item: item.update(format_version="2.0"),
            lambda item: item["output_changes"]["model_deployment_names"].update(actions=["delete"]),
            lambda item: item["output_changes"]["model_deployment_names"].update(after=["different", None]),
            lambda item: item["output_changes"]["model_router_deployment_name"].update(
                after="unexpected", after_unknown=False),
            lambda item: item["output_changes"].pop("model_router_deployment_name"),
            lambda item: item["checks"].append({"status": "unknown",
                                               "address": item["checks"][0]["address"]}),
        ):
            item = plan()
            change(item)
            with self.subTest(item=item), self.assertRaises(diagnostic.CheckError):
                diagnostic.summarize_plan(item, 2, values(), ACCOUNT)
        with self.assertRaises(diagnostic.CheckError):
            diagnostic.summarize_plan(plan(), 0, values(), ACCOUNT)


if __name__ == "__main__":
    unittest.main()
