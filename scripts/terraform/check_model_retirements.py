"""List the Foundry model versions a deployment uses and when Azure retires them.

Read-only. It runs two Azure CLI reads against the Foundry account (the
deployment list and the account's model catalog) and makes no model calls, so
it's free. It covers each deployment's own model and, for Model Router
deployments, every model in the routing list.

Exit codes: 0 nothing retires within --warn-days, 1 something is retired or
retires within --warn-days, 2 the check couldn't run.
"""

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys

DEFAULT_WARN_DAYS = 90


class CheckError(RuntimeError):
    pass


def _key(fmt, name, version):
    return ((fmt or "").lower(), (name or "").lower(), str(version or "").lower())


def _az(*args):
    az = shutil.which("az")
    if not az:
        raise CheckError("The Azure CLI (az) isn't installed or isn't on PATH.")
    result = subprocess.run(  # noqa: S603 - fixed az read commands, no shell
        [az, *args, "--output", "json", "--only-show-errors"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise CheckError(f"az {' '.join(args[:3])} failed: {result.stderr.strip()}")
    return json.loads(result.stdout or "null")


def find_account(subscription, resource_group):
    accounts = _az(
        "cognitiveservices", "account", "list",
        "--subscription", subscription, "--resource-group", resource_group,
    ) or []
    names = [a["name"] for a in accounts if a.get("kind") == "AIServices"]
    if len(names) != 1:
        raise CheckError(
            f"Found {len(names)} Foundry (AIServices) accounts in {resource_group}; pass --account."
        )
    return names[0]


def read_azure(subscription, resource_group, account):
    scope = ["--subscription", subscription, "--resource-group", resource_group, "--name", account]
    deployments = _az("cognitiveservices", "account", "deployment", "list", *scope) or []
    models = _az("cognitiveservices", "account", "list-models", *scope) or []
    return deployments, models


def used_models(deployments):
    """Return (deployment, role, format, name, version) for every model in use."""
    rows = []
    for deployment in deployments:
        props = deployment.get("properties") or {}
        model = props.get("model") or {}
        name = deployment.get("name", "?")
        rows.append((name, "deployment", model.get("format"), model.get("name"), model.get("version")))
        for routed in (props.get("routing") or {}).get("models") or []:
            rows.append((name, "routed", routed.get("format"), routed.get("name"), routed.get("version")))
    return rows


def _date(value):
    if not value:
        return None
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def assess(deployments, catalog, today, warn_days):
    by_version = {}
    default_version = {}
    for model in catalog:
        key = _key(model.get("format"), model.get("name"), model.get("version"))
        by_version[key] = model
        if model.get("isDefaultVersion"):
            default_version[key[:2]] = model.get("version")

    findings = []
    for deployment, role, fmt, name, version in used_models(deployments):
        entry = by_version.get(_key(fmt, name, version))
        retires = _date(((entry or {}).get("deprecation") or {}).get("inference"))
        if entry is None or retires is None:
            status, days = "UNKNOWN", None
        else:
            days = (retires - today).days
            status = "RETIRED" if days <= 0 else ("SOON" if days <= warn_days else "OK")
        newer = default_version.get(_key(fmt, name, version)[:2])
        findings.append({
            "deployment": deployment,
            "role": role,
            "model": f"{name}@{version}",
            "lifecycle": (entry or {}).get("lifecycleStatus") or "-",
            "retires": retires.isoformat() if retires else "-",
            "days_left": days,
            "status": status,
            "default_version": newer if newer and str(newer) != str(version) else None,
        })
    order = {"RETIRED": 0, "SOON": 1, "UNKNOWN": 2, "OK": 3}
    findings.sort(key=lambda f: (order[f["status"]], f["days_left"] if f["days_left"] is not None else 10**6, f["model"]))
    return findings


def render(findings, warn_days):
    lines = [f"{'STATUS':8} {'RETIRES':10} {'DAYS':>5}  {'DEPLOYMENT':24} {'ROLE':10} MODEL"]
    for f in findings:
        days = "-" if f["days_left"] is None else str(f["days_left"])
        note = f"  (Azure's default version is now {f['default_version']})" if f["default_version"] else ""
        lines.append(
            f"{f['status']:8} {f['retires']:10} {days:>5}  {f['deployment']:24} {f['role']:10} {f['model']}{note}"
        )
    attention = [f for f in findings if f["status"] in ("RETIRED", "SOON")]
    unknown = [f for f in findings if f["status"] == "UNKNOWN"]
    lines.append("")
    if attention:
        lines.append(
            f"WARN {len(attention)} model version(s) are retired or retire within {warn_days} days. "
            "See docs/model-retirement-and-quota.md#when-a-model-is-retired."
        )
    else:
        lines.append(f"OK nothing the deployments use retires within {warn_days} days.")
    if unknown:
        lines.append(f"NOTE {len(unknown)} model version(s) have no retirement date in the account's catalog.")
    return "\n".join(lines)


def _load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--subscription", help="Subscription ID that holds the Foundry account.")
    parser.add_argument("--resource-group", help="Resource group that holds the Foundry account.")
    parser.add_argument("--account", help="Foundry account name. Found automatically when the group has one.")
    parser.add_argument("--warn-days", type=int, default=DEFAULT_WARN_DAYS,
                        help=f"Warn when a version retires within this many days (default {DEFAULT_WARN_DAYS}).")
    parser.add_argument("--today", type=dt.date.fromisoformat, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--deployments-json", help="Read deployments from a saved `az ... deployment list` file.")
    parser.add_argument("--models-json", help="Read the catalog from a saved `az ... list-models` file.")
    parser.add_argument("--json", action="store_true", help="Print the findings as JSON.")
    args = parser.parse_args(argv)
    if args.warn_days < 0:
        parser.error("--warn-days must be zero or more")

    try:
        if args.deployments_json or args.models_json:
            if not (args.deployments_json and args.models_json):
                raise CheckError("Pass both --deployments-json and --models-json, or neither.")
            deployments, catalog = _load(args.deployments_json), _load(args.models_json)
        else:
            if not (args.subscription and args.resource_group):
                raise CheckError("Pass --subscription and --resource-group (or the two JSON files).")
            account = args.account or find_account(args.subscription, args.resource_group)
            deployments, catalog = read_azure(args.subscription, args.resource_group, account)
    except (CheckError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2

    findings = assess(deployments, catalog, args.today or dt.date.today(), args.warn_days)
    print(json.dumps(findings, indent=2) if args.json else render(findings, args.warn_days))
    return 1 if any(f["status"] in ("RETIRED", "SOON") for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
