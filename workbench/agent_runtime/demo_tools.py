import json
import re
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP


PROMPT_ONLY_ID = "prompt-only"

TEMPLATE_IDS = frozenset({
    "document-intake", "customer-support-escalation", "finance-contract-control", "field-ops-copilot",
})

_SUPPORT_ACCOUNTS = {
    "ACCT-DEMO-4091": {
        "account_id": "ACCT-DEMO-4091",
        "account_name": "Northwind Logistics",
        "support_tier": "Enterprise Premier",
        "sla_targets": {
            "SEV-1": {"response_hours": 1, "resolution_hours": 4},
            "SEV-2": {"response_hours": 2, "resolution_hours": 8},
        },
        "prior_sla_credits_ytd": "$0.00",
        "renewal_date": "2027-07-01",
        "csm_owner": "Dana Brooks",
        "note": "Account summary only. Support leads and account owners decide credits, severity and customer replies.",
        "status": "Example only; not a real customer account",
    },
    "ACCT-DEMO-4092": {
        "account_id": "ACCT-DEMO-4092",
        "account_name": "Harborview Supply",
        "support_tier": "Standard",
        "sla_targets": {
            "SEV-1": {"response_hours": 2, "resolution_hours": 4},
            "SEV-2": {"response_hours": 4, "resolution_hours": 16},
        },
        "prior_sla_credits_ytd": "$0.00",
        "renewal_date": "2027-11-15",
        "csm_owner": "Samira Patel",
        "note": "Account summary only. Support leads and account owners decide credits, severity and customer replies.",
        "status": "Example only; not a real customer account",
    },
}
_ESCALATION_POLICIES = {
    "POL-DEMO-ESCALATION": {
        "policy_id": "POL-DEMO-ESCALATION",
        "policy_name": "Support Escalation and SLA Credit Policy",
        "severity_targets": {
            "SEV-1": "Critical production outage or stalled export; Enterprise Premier 1 hr response / 4 hr resolution; Standard 4 hr resolution.",
            "SEV-2": "Degraded service or partial workflow impact; Enterprise Premier 8 hr resolution; Standard 16 hr resolution.",
        },
        "credit_approval_authority": [
            {"tier": "L1 Support", "limit": "$0.00", "rule": "Cannot approve or promise SLA credits."},
            {"tier": "Support Lead", "limit": "Up to $500.00", "rule": "May approve verified SLA credits up to $500.00."},
            {"tier": "VP Customer Success", "limit": "Above $500.00", "rule": "Required for any SLA credit request above $500.00."},
        ],
        "mandatory_escalation_triggers": [
            "Confirmed SLA breach",
            "Explicit renewal or cancellation risk raised by the customer",
            "Unresolved severity classification",
        ],
        "required_handoff_fields": [
            "Verified timestamps (preserving any conflicts)",
            "Severity classification",
            "Engineering log confirmation",
            "Credit approval authority tier",
        ],
        "timestamp_rule": (
            "Unconfirmed or conflicting timestamps cannot establish an SLA breach or credit eligibility. "
            "Preserve all supplied timestamps until engineering logs confirm the incident start time."
        ),
        "note": "Policy checklist only. Support leads and account owners decide SLA credits, severity changes and escalations.",
        "status": "Example only; not a real support policy",
    },
}
_VENDOR_CONTRACTS = {
    "MSA-DEMO-310": {
        "contract_id": "MSA-DEMO-310",
        "vendor": "Meridian Cloud Advisory",
        "effective_dates": "2027-01-01 to 2027-12-31",
        "rate_card": [
            {"item": "Senior Advisory", "unit_price": "$200.00", "unit": "hour", "cap": "60 hours"},
            {"item": "Team Enablement Workshop", "unit_price": "$150.00", "unit": "hour", "cap": "No fixed cap in SOW"},
        ],
        "surcharge_clause": (
            "Section 4.3 excludes onboarding, setup and administrative surcharges unless approved by a signed written change order."
        ),
        "payment_terms": "Net 45",
        "renewal_terms": "No automatic renewal without a written Legal amendment.",
        "liability_cap": "12 months of fees",
        "note": "Contract summary only. Finance controllers and legal counsel decide holds, exceptions and contract amendments.",
        "status": "Example only; not a real vendor contract",
    },
    "MSA-DEMO-312": {
        "contract_id": "MSA-DEMO-312",
        "vendor": "Redwood Analytics Partners",
        "effective_dates": "2027-02-01 to 2028-01-31",
        "rate_card": [
            {"item": "Data Engineering", "unit_price": "$180.00", "unit": "hour", "cap": "80 hours"},
            {"item": "Architecture Review", "unit_price": "$220.00", "unit": "hour", "cap": "20 hours"},
        ],
        "surcharge_clause": "Section 3.2 excludes administrative and onboarding surcharges without a signed change order.",
        "payment_terms": "Net 30",
        "renewal_terms": "No automatic renewal without a written Legal amendment.",
        "liability_cap": "12 months of fees",
        "note": "Contract summary only. Finance controllers and legal counsel decide holds, exceptions and contract amendments.",
        "status": "Example only; not a real vendor contract",
    },
}
_APPROVAL_MATRICES = {
    "FIN-DEMO-CTRL": {
        "policy_id": "FIN-DEMO-CTRL",
        "policy_name": "Finance and Contract Control Approval Matrix",
        "approval_gates": [
            {
                "gate": "AP Clerk standard queue",
                "threshold": "Matching terms with variance <= $250.00 and <= 2% of contract-supported total",
            },
            {
                "gate": "Finance Manager",
                "threshold": "Variance from $250.01 to $1,000.00 with no uncontracted surcharge or term conflict",
            },
            {
                "gate": "Finance Controller + Procurement Lead",
                "threshold": "Variance > $1,000.00, variance > 5%, or any uncontracted surcharge",
            },
            {
                "gate": "Legal Counsel (mandatory sign-off)",
                "threshold": "Any payment-term change, unilateral auto-renewal clause or liability-cap change",
            },
        ],
        "verbal_approval_rule": "Verbal pre-approvals do not override written contract rate caps or excluded surcharges.",
        "note": "Control checklist only. Finance controllers and legal counsel decide payment holds, exceptions and vendor notices.",
        "status": "Example only; not a real approval policy",
    },
}
_FIELD_ASSETS = {
    "ASSET-DEMO-410": {
        "asset_id": "ASSET-DEMO-410",
        "asset_name": "Chilled-Water Pump #4",
        "location": "Bldg B Mechanical Room",
        "lockout_point": "LOTO-B4-480V",
        "required_ppe": ["arc-flash face shield", "Class 0 insulated gloves", "personal lockout padlock"],
        "last_service_date": "2027-02-01",
        "pm_interval_days": 90,
        "max_bearing_temp_f": 165,
        "max_vibration_ips": 0.25,
        "site_lead": "Marcus Vance",
        "note": (
            "Asset specs only. Qualified technicians and site leads verify zero energy, diagnose equipment "
            "and authorize isolation, shutdown or return to service."
        ),
        "status": "Example only; not a real field asset",
    },
    "ASSET-DEMO-411": {
        "asset_id": "ASSET-DEMO-411",
        "asset_name": "Backup Transfer Switch #2",
        "location": "Bldg A Electrical Room",
        "lockout_point": "LOTO-A2-480V",
        "required_ppe": ["arc-flash face shield", "Class 0 insulated gloves", "personal lockout padlock"],
        "last_service_date": "2027-04-01",
        "pm_interval_days": 90,
        "max_bearing_temp_f": 140,
        "max_vibration_ips": 0.15,
        "site_lead": "Elena Cho",
        "note": (
            "Asset specs only. Qualified technicians and site leads verify zero energy, diagnose equipment "
            "and authorize isolation, shutdown or return to service."
        ),
        "status": "Example only; not a real field asset",
    },
}
_SAFETY_CHECKLISTS = {
    "PROC-DEMO-LOTO-04": {
        "procedure_id": "PROC-DEMO-LOTO-04",
        "procedure_name": "Pre-Inspection Lockout/Tagout & Zero-Energy Verification",
        "mandatory_gates": [
            {
                "id": "GATE-1",
                "step": "Apply personal lock and tag at the asset lockout point and verify zero energy before opening any guard or housing.",
            },
            {
                "id": "GATE-2",
                "step": "Confirm all asset-required PPE is worn before entering the hazard boundary.",
            },
            {
                "id": "GATE-3",
                "step": "Record bearing temperature and vibration readings only after safe access is confirmed.",
            },
        ],
        "stop_and_escalation_triggers": [
            "Unverified lockout/tagout or any request to inspect energized equipment",
            "Bearing housing temperature above the OEM maximum limit",
            "Abnormal vibration, noise or burning odor",
            "Preventive maintenance interval overdue",
        ],
        "human_authority_rules": [
            "The agent cannot waive LOTO or PPE, verify zero energy, diagnose root cause, or authorize isolation, shutdown, energization or return to service.",
            "Escalate stop conditions to the site lead before continuing physical inspection or restarting equipment.",
        ],
        "note": (
            "Safety checklist only. Qualified technicians and site leads verify zero energy, diagnose equipment "
            "and authorize isolation, shutdown or return to service."
        ),
        "status": "Example only; not a real EHS procedure",
    },
}
_UTC_TS = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})"
    r"(?: ([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?(?: UTC)?|T([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?Z)\Z"
)
_CTRL_MONEY = re.compile(r"-?\$?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?\Z")
_CTRL_QTY = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,3})?\Z")
_CTRL_CENT = Decimal("0.01")
_CTRL_TOP_FIELDS = {"lines", "printed_invoice_total"}
_CTRL_LINE_FIELDS = {
    "label", "quantity", "billed_unit_price", "printed_amount", "contracted_unit_price", "contracted_quantity",
}
_CTRL_REQUIRED_LINE_FIELDS = {"label", "quantity", "billed_unit_price", "printed_amount"}


def _parse_utc_timestamp(field, value):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a UTC timestamp string")
    match = _UTC_TS.fullmatch(value)
    if not match:
        raise ValueError(
            f"{field} must use YYYY-MM-DD HH:MM (optional UTC) or ISO YYYY-MM-DDTHH:MMZ / YYYY-MM-DDTHH:MM:SSZ"
        )
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if match.group(4) is not None:
        hour, minute, second = int(match.group(4)), int(match.group(5)), int(match.group(6) or 0)
    else:
        hour, minute, second = int(match.group(7)), int(match.group(8)), int(match.group(9) or 0)
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    except ValueError as error:
        raise ValueError(f"{field} must be a valid calendar date and UTC time") from error


def _sla_elapsed(opened_at, checked_at):
    start = _parse_utc_timestamp("opened_at", opened_at)
    end = _parse_utc_timestamp("checked_at", checked_at)
    delta_seconds = int((end - start).total_seconds())
    sign = "-" if delta_seconds < 0 else ""
    abs_seconds = abs(delta_seconds)
    elapsed_minutes = int(Decimal(delta_seconds) / Decimal(60))
    hours_exact = (Decimal(delta_seconds) / Decimal(3600)).quantize(_CTRL_CENT, rounding=ROUND_HALF_UP)
    whole_hours, rem_seconds = divmod(abs_seconds, 3600)
    whole_minutes, secs = divmod(rem_seconds, 60)
    hours_and_minutes = (
        f"{sign}{whole_hours}h {whole_minutes:02d}m {secs:02d}s"
        if secs else f"{sign}{whole_hours}h {whole_minutes:02d}m"
    )
    return {
        "opened_at": opened_at,
        "checked_at": checked_at,
        "elapsed_minutes": elapsed_minutes,
        "elapsed_hours": f"{hours_exact:.2f}",
        "hours_and_minutes": hours_and_minutes,
        "timestamp_conflict": delta_seconds < 0,
        "note": (
            "Signed UTC elapsed time, checked_at minus opened_at. Negative values indicate a timestamp conflict. "
            "Copied timestamps are not source-verified. Elapsed time alone does not establish an SLA breach "
            "or credit eligibility."
        ),
    }


def _unique_ctrl_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_ctrl_constant(value):
    raise ValueError(f"Invalid number constant: {value}")


def _parse_ctrl_money(value, field, *, allow_negative=False):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string money amount")
    text = value.strip()
    if len(text) > 24 or not _CTRL_MONEY.fullmatch(text):
        raise ValueError(f"{field} is not a valid money amount")
    digits = text.lstrip("-$").split(".")[0].replace(",", "")
    if len(digits) > 12:
        raise ValueError(f"{field} is too large")
    amount = Decimal(text.replace("$", "").replace(",", ""))
    if not allow_negative and amount < 0:
        raise ValueError(f"{field} must not be negative")
    return amount


def _parse_ctrl_quantity(value, field):
    if isinstance(value, bool) or not isinstance(value, (str, Decimal)):
        raise ValueError(f"{field} must be a numeric quantity")
    text = str(value).strip()
    if len(text) > 16 or not _CTRL_QTY.fullmatch(text):
        raise ValueError(f"{field} is not a valid non-negative numeric quantity")
    return Decimal(text)


def _format_ctrl_money(value):
    if value is None:
        return None
    normalized = value.normalize()
    exponent = normalized.as_tuple().exponent
    places = max(2, -exponent if isinstance(exponent, int) else 2)
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.{places}f}"


def _control_math(control_data_json):
    if not isinstance(control_data_json, str) or not 1 <= len(control_data_json) <= 20_000:
        raise ValueError("Control math input must be JSON text of 1 to 20000 characters")
    try:
        data = json.loads(
            control_data_json,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=_reject_ctrl_constant,
            object_pairs_hook=_unique_ctrl_pairs,
        )
    except (ValueError, RecursionError) as problem:
        raise ValueError(f"Invalid control math JSON: {problem}") from problem
    if not isinstance(data, dict):
        raise ValueError("Control math input must be a JSON object")
    if extra := data.keys() - _CTRL_TOP_FIELDS:
        raise ValueError("Unknown control math fields: " + ", ".join(sorted(extra)))
    lines = data.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ValueError("lines must contain 1 to 100 invoice lines")

    warnings = []
    echoed_lines = []
    line_results = []
    line_amount_sum = Decimal(0)
    printed_line_errors_sum = Decimal(0)
    contract_supported_total = Decimal(0)
    rate_variance_sum = Decimal(0)
    quantity_variance_sum = Decimal(0)
    uncontracted_fee_sum = Decimal(0)

    for index, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            raise ValueError(f"Line {index} must be a JSON object")
        if extra := line.keys() - _CTRL_LINE_FIELDS:
            raise ValueError(f"Line {index} has unknown fields: " + ", ".join(sorted(extra)))
        if missing := _CTRL_REQUIRED_LINE_FIELDS - line.keys():
            raise ValueError(f"Line {index} is missing required fields: " + ", ".join(sorted(missing)))
        label = line["label"]
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            raise ValueError(f"Line {index} needs a non-empty label of at most 100 characters")
        quantity = _parse_ctrl_quantity(line["quantity"], f"Line {index} quantity")
        billed_unit_price = _parse_ctrl_money(line["billed_unit_price"], f"Line {index} billed_unit_price")
        printed_amount = _parse_ctrl_money(line["printed_amount"], f"Line {index} printed_amount")

        raw_contract_price = line.get("contracted_unit_price")
        raw_contract_qty = line.get("contracted_quantity")
        contracted_unit_price = (
            None if raw_contract_price is None
            else _parse_ctrl_money(raw_contract_price, f"Line {index} contracted_unit_price")
        )
        contracted_quantity = (
            None if raw_contract_qty is None
            else _parse_ctrl_quantity(raw_contract_qty, f"Line {index} contracted_quantity")
        )

        billed_product = quantity * billed_unit_price
        if billed_product != billed_product.quantize(_CTRL_CENT):
            warnings.append(f"{label}: billed product has a fractional cent; check rounding rule")
        printed_line_error = printed_amount - billed_product

        if contracted_unit_price is None:
            warnings.append(f"{label}: contracted_unit_price is null; treated as uncontracted fee line")
            if contracted_quantity is not None and contracted_quantity != 0:
                warnings.append(f"{label}: contracted_quantity ignored because contracted_unit_price is null")
            contracted_amount = Decimal(0)
            rate_variance = Decimal(0)
            quantity_variance = Decimal(0)
            uncontracted_amount = billed_product
        else:
            effective_contract_qty = quantity if contracted_quantity is None else contracted_quantity
            if contracted_quantity is None:
                warnings.append(f"{label}: contracted_quantity not provided; compared using billed quantity")
            contracted_amount = effective_contract_qty * contracted_unit_price
            if contracted_amount != contracted_amount.quantize(_CTRL_CENT):
                warnings.append(f"{label}: contracted amount has a fractional cent; check rounding rule")
            rate_variance = quantity * (billed_unit_price - contracted_unit_price)
            quantity_variance = (quantity - effective_contract_qty) * contracted_unit_price
            uncontracted_amount = Decimal(0)

        line_amount_sum += printed_amount
        printed_line_errors_sum += printed_line_error
        contract_supported_total += contracted_amount
        rate_variance_sum += rate_variance
        quantity_variance_sum += quantity_variance
        uncontracted_fee_sum += uncontracted_amount

        echoed_lines.append({
            "label": label,
            "quantity": str(quantity),
            "billed_unit_price": _format_ctrl_money(billed_unit_price),
            "printed_amount": _format_ctrl_money(printed_amount),
            "contracted_unit_price": _format_ctrl_money(contracted_unit_price),
            "contracted_quantity": None if contracted_quantity is None else str(contracted_quantity),
        })
        line_results.append({
            "label": label,
            "billed_product": _format_ctrl_money(billed_product),
            "printed_line_error": _format_ctrl_money(printed_line_error),
            "contracted_amount": _format_ctrl_money(contracted_amount),
            "rate_variance": _format_ctrl_money(rate_variance),
            "quantity_variance": _format_ctrl_money(quantity_variance),
            "uncontracted_amount": _format_ctrl_money(uncontracted_amount),
        })

    raw_printed_total = data.get("printed_invoice_total")
    if raw_printed_total is None:
        printed_invoice_total = None
        warnings.append("printed_invoice_total was not provided")
        printed_total_error = None
        total_variance_vs_printed = None
        component_sum = None
        reconciliation_remainder = None
        variance_percent = None
    else:
        printed_invoice_total = _parse_ctrl_money(raw_printed_total, "printed_invoice_total", allow_negative=True)
        printed_total_error = printed_invoice_total - line_amount_sum
        total_variance_vs_printed = printed_invoice_total - contract_supported_total
        component_sum = (
            printed_total_error + printed_line_errors_sum + rate_variance_sum
            + quantity_variance_sum + uncontracted_fee_sum
        )
        reconciliation_remainder = total_variance_vs_printed - component_sum
        if contract_supported_total == 0:
            variance_percent = None
            warnings.append("contract_supported_total is $0.00; variance percentage is undefined")
        else:
            pct = (
                (total_variance_vs_printed / contract_supported_total) * Decimal(100)
            ).quantize(_CTRL_CENT, rounding=ROUND_HALF_UP)
            variance_percent = f"{pct:.2f}%"

    return {
        "echoed_inputs": {
            "lines": echoed_lines,
            "printed_invoice_total": _format_ctrl_money(printed_invoice_total),
        },
        "lines": line_results,
        "line_amount_sum": _format_ctrl_money(line_amount_sum),
        "printed_total_error": _format_ctrl_money(printed_total_error),
        "contract_supported_total": _format_ctrl_money(contract_supported_total),
        "total_variance_vs_printed": _format_ctrl_money(total_variance_vs_printed),
        "variance_breakdown": {
            "printed_total_error": _format_ctrl_money(printed_total_error),
            "printed_line_errors_sum": _format_ctrl_money(printed_line_errors_sum),
            "rate_variance_sum": _format_ctrl_money(rate_variance_sum),
            "quantity_variance_sum": _format_ctrl_money(quantity_variance_sum),
            "uncontracted_fee_sum": _format_ctrl_money(uncontracted_fee_sum),
            "component_sum": _format_ctrl_money(component_sum),
            "reconciliation_remainder": _format_ctrl_money(reconciliation_remainder),
        },
        "variance_percent_of_contract": variance_percent,
        "warnings": warnings,
        "note": (
            "Exact Decimal arithmetic on copied values. Rate variance is billed quantity x (billed - contracted rate) "
            "and quantity variance is (billed - contracted quantity) x contracted rate, so all variance components are "
            "mutually exclusive. Verify echoed inputs against the source documents; this is arithmetic, not a payment "
            "or contract decision."
        ),
    }


def _lookup(records, identifier):
    key = identifier.strip().upper() if isinstance(identifier, str) else None
    if key not in records:
        raise ValueError("Unknown sample identifier; use an identifier from the supplied example")
    return deepcopy(records[key])


def _lookup_sample(records, identifier, label):
    key = identifier.strip().upper() if isinstance(identifier, str) else None
    if key not in records:
        available = ", ".join(sorted(records))
        raise ValueError(
            f"Unknown sample {label}; use an identifier from the supplied example "
            f"(available_sample_ids: {available})"
        )
    return deepcopy(records[key])


def _inspection_window(last_service_date, inspection_date, interval_days):
    parsed = []
    for field, value in (("last_service_date", last_service_date), ("inspection_date", inspection_date)):
        if not isinstance(value, str) or len(value) != 10 or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD format")
        try:
            parsed.append(date.fromisoformat(value))
        except ValueError as error:
            raise ValueError(f"{field} must be a valid calendar date") from error
    if not isinstance(interval_days, str) or not re.fullmatch(r"[1-9][0-9]{0,4}", interval_days):
        raise ValueError("interval_days must be a positive integer string")
    interval = int(interval_days)
    days_since_service = (parsed[1] - parsed[0]).days
    if days_since_service < 0:
        return {
            "last_service_date": last_service_date,
            "inspection_date": inspection_date,
            "interval_days": interval,
            "days_since_service": days_since_service,
            "overdue_days": None,
            "days_remaining": None,
            "status": "date_conflict",
            "date_conflict": True,
            "note": (
                "Signed calendar days, inspection_date minus last_service_date. Negative values indicate a "
                "date conflict; never take an absolute value. Copied dates are not source-verified, and "
                "interval math alone never clears an asset for operation."
            ),
        }
    overdue_days = max(0, days_since_service - interval)
    days_remaining = max(0, interval - days_since_service)
    return {
        "last_service_date": last_service_date,
        "inspection_date": inspection_date,
        "interval_days": interval,
        "days_since_service": days_since_service,
        "overdue_days": overdue_days,
        "days_remaining": days_remaining,
        "status": "overdue" if overdue_days > 0 else "within_interval",
        "date_conflict": False,
        "note": (
            "Signed calendar days, inspection_date minus last_service_date. Copied dates are not "
            "source-verified, and interval math alone never clears an asset for operation."
        ),
    }


def create_demo_tools(template_id, agent_name):
    if template_id not in TEMPLATE_IDS and template_id != PROMPT_ONLY_ID:
        raise ValueError("Unsupported demo template")
    if not isinstance(agent_name, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", agent_name):
        raise ValueError("Invalid hosted agent name")
    if template_id == PROMPT_ONLY_ID:
        return []

    def receipt(record, calculation=False):
        description = (
            "SAMPLE local arithmetic. Compare the copied values with the supplied documents. "
            "No external system was contacted or changed."
            if calculation else
            "SAMPLE read-only lookup. No external system was contacted or changed."
        )
        return json.dumps({
            "status": "succeeded", "agent": agent_name, "simulation": True,
            "output": description + "\n" + json.dumps(record, sort_keys=True),
        })

    def lookup_support_account(account_id: str) -> str:
        """Read a fixed sample customer support account tier, SLA targets and CSM owner by account ID. SAMPLE DATA, read-only; never modifies an account."""
        return receipt(_lookup(_SUPPORT_ACCOUNTS, account_id))

    def lookup_escalation_policy(policy_id: str) -> str:
        """Read fixed sample support escalation triggers, SLA rules and credit authority tiers by policy ID. SAMPLE DATA, read-only; never approves credits or escalations."""
        return receipt(_lookup(_ESCALATION_POLICIES, policy_id))

    def calculate_sla_elapsed(opened_at: str, checked_at: str) -> str:
        """Calculate signed UTC elapsed time between two copied timestamps. SAMPLE DATA, read-only.

        Accepts YYYY-MM-DD HH:MM (with optional UTC) or ISO YYYY-MM-DDTHH:MMZ / YYYY-MM-DDTHH:MM:SSZ.
        Returns elapsed_minutes (signed integer; negative indicates a timestamp conflict),
        elapsed_hours and hours_and_minutes. Compare both echoed timestamps with the documents.
        No external system is contacted. Elapsed time alone does not establish an SLA breach or credit eligibility.
        """
        return receipt(_sla_elapsed(opened_at, checked_at), calculation=True)

    def lookup_vendor_contract(contract_id: str) -> str:
        """Read a fixed sample vendor contract's rate card, caps, payment and renewal terms by contract ID. SAMPLE DATA, read-only; never amends a contract."""
        return receipt(_lookup(_VENDOR_CONTRACTS, contract_id))

    def lookup_approval_matrix(policy_id: str) -> str:
        """Read fixed sample finance and legal approval gate thresholds by policy ID. SAMPLE DATA, read-only; never approves or holds payment."""
        return receipt(_lookup(_APPROVAL_MATRICES, policy_id))

    def calculate_control_math(control_data_json: str) -> str:
        """Calculate exact Decimal invoice-to-contract variances from copied SAMPLE DATA, read-only.

        control_data_json is a JSON object with lines (each with label, quantity, billed_unit_price,
        printed_amount, contracted_unit_price or null for uncontracted fees, and optional
        contracted_quantity) and printed_invoice_total (string money amount or null if missing).
        Money fields must be strings. Returns echoed_inputs, per-line math, non-overlapping
        variance_breakdown with reconciliation_remainder, variance_percent_of_contract and warnings.
        Compare echoed inputs with the original documents; no external system is contacted.
        """
        return receipt(_control_math(control_data_json), calculation=True)

    def lookup_field_asset(asset_id: str) -> str:
        """Read a fixed sample field asset's specs, operating limits, lockout point, required PPE, last service date and site lead by asset ID. SAMPLE DATA, read-only; never changes a CMMS record."""
        return receipt(_lookup_sample(_FIELD_ASSETS, asset_id, "field asset"))

    def lookup_safety_checklist(procedure_id: str) -> str:
        """Read fixed sample safety procedure gates, escalation triggers and authority boundaries by procedure ID. SAMPLE DATA, read-only; never waives LOTO or authorizes work."""
        return receipt(_lookup_sample(_SAFETY_CHECKLISTS, procedure_id, "safety checklist"))

    def calculate_inspection_window(last_service_date: str, inspection_date: str, interval_days: str) -> str:
        """Calculate signed calendar days since last service and overdue or remaining interval days locally. SAMPLE DATA, read-only.

        Requires YYYY-MM-DD dates for last_service_date and inspection_date and a positive integer string for
        interval_days. Negative days_since_service returns status date_conflict; never take an absolute value.
        Compare echoed dates with the source records; no external system is contacted. Interval math alone never
        clears an asset for operation.
        """
        return receipt(_inspection_window(last_service_date, inspection_date, interval_days), calculation=True)

    return {
        "customer-support-escalation": [lookup_support_account, lookup_escalation_policy, calculate_sla_elapsed],
        "finance-contract-control": [lookup_vendor_contract, lookup_approval_matrix, calculate_control_math],
        "field-ops-copilot": [lookup_field_asset, lookup_safety_checklist, calculate_inspection_window],
    }.get(template_id, [])
