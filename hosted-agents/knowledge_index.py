"""Stdlib-only keyless Azure AI Search 2-tier corpus loader for Foundry Agent Lab.

Manages two dedicated, non-sensitive synthetic policy indexes:
  - Tier 1 (`Internal`, default `policy-guidance`): Shared operational guidance accessible
    to Customer Support, Purchasing & Orders, and Finance & Billing.
  - Tier 2 (`Restricted`, default `finance-restricted`): Sensitive finance variance, hold,
    and audit-escalation guidance accessible ONLY to Finance & Billing.

Supports five swappable industry packs (`cross-sector`, `healthcare`, `finserv`,
`public-sector`, `manufacturing`) with keyless Microsoft Entra authentication
(`DefaultAzureCredential` -> `https://search.azure.com/.default`). `plan` runs completely
offline without Azure access or third-party dependencies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from copy import deepcopy
from typing import Any, Callable
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request


SEARCH_API_VERSION = "2024-07-01"
SEARCH_SCOPE = "https://search.azure.com/.default"
DEFAULT_GENERAL_INDEX = "policy-guidance"
DEFAULT_RESTRICTED_INDEX = "finance-restricted"
DEFAULT_INDUSTRY = "cross-sector"
SUPPORTED_INDUSTRIES = (
    "cross-sector",
    "healthcare",
    "finserv",
    "public-sector",
    "manufacturing",
)
MAX_INDEX_DOCUMENTS = 100
MAX_RESPONSE_BYTES = 1_048_576
REQUEST_TIMEOUT_SECONDS = 30.0
SAMPLE_VERSION_PREFIX = "sample-"

SEARCH_HOST_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?\.search\.windows\.net\Z")
SEARCH_INDEX_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])?\Z")

INDEX_SCHEMA_FIELDS: tuple[dict[str, Any], ...] = (
    {"name": "id", "type": "Edm.String", "key": True, "searchable": False, "filterable": True, "retrievable": True},
    {"name": "title", "type": "Edm.String", "key": False, "searchable": True, "filterable": False, "retrievable": True},
    {"name": "category", "type": "Edm.String", "key": False, "searchable": True, "filterable": True, "retrievable": True},
    {"name": "domain", "type": "Edm.String", "key": False, "searchable": True, "filterable": True, "retrievable": True},
    {"name": "classification", "type": "Edm.String", "key": False, "searchable": False, "filterable": True, "retrievable": True},
    {"name": "effective_date", "type": "Edm.String", "key": False, "searchable": False, "filterable": True, "retrievable": True},
    {"name": "content", "type": "Edm.String", "key": False, "searchable": True, "filterable": False, "retrievable": True},
    {"name": "source_url", "type": "Edm.String", "key": False, "searchable": False, "filterable": False, "retrievable": True},
    {"name": "version", "type": "Edm.String", "key": False, "searchable": False, "filterable": True, "retrievable": True},
)
EXPECTED_FIELD_TYPES = {field["name"]: field["type"] for field in INDEX_SCHEMA_FIELDS}


def _doc(
    source_id: str,
    title: str,
    category: str,
    domain: str,
    classification: str,
    effective_date: str,
    content: str,
    version: str,
) -> dict[str, str]:
    return {
        "id": source_id,
        "title": title,
        "category": category,
        "domain": domain,
        "classification": classification,
        "effective_date": effective_date,
        "content": content,
        "source_url": "",
        "version": version,
    }


INDUSTRY_PACKS: dict[str, dict[str, Any]] = {
    "cross-sector": {
        "label": "Cross-Sector Enterprise Operations",
        "version": "sample-cross-sector-v1",
        "general": (
            _doc(
                "KB-SUP-001",
                "Support Escalation Severity Targets and Credit Authority",
                "Support Operations",
                "support",
                "Internal",
                "2027-01-15",
                (
                    "Enterprise Premier accounts target 1 hr response / 4 hr resolution for SEV-1 and "
                    "2 hr response / 8 hr resolution for SEV-2. Standard accounts target 2 hr response / "
                    "4 hr resolution for SEV-1 and 4 hr response / 16 hr resolution for SEV-2. L1 Support "
                    "has $0.00 credit authority; Support Lead may approve verified SLA credits up to $500.00; "
                    "VP Customer Success is required above $500.00."
                ),
                "sample-cross-sector-v1",
            ),
            _doc(
                "KB-SUP-002",
                "Incident Timestamp Conflicts and Mandatory Escalation Triggers",
                "Support Operations",
                "support",
                "Internal",
                "2027-01-15",
                (
                    "Unconfirmed or conflicting incident timestamps never establish an SLA breach or credit "
                    "eligibility on their own. Preserve both customer-reported and monitoring start times until "
                    "engineering confirms the canonical log timestamp and SEV-1/SEV-2 classification. Mandatory "
                    "escalation triggers include confirmed SLA breach, renewal risk, or unresolved severity."
                ),
                "sample-cross-sector-v1",
            ),
            _doc(
                "KB-FIN-001",
                "Billing Variance Reconciliation and Surcharge Exclusion Rules",
                "Finance & Billing Controls",
                "finance",
                "Internal",
                "2027-01-15",
                (
                    "Reconcile printed statement totals into non-overlapping variance components: printed total "
                    "error, line arithmetic errors, rate variance, quantity variance, confirmed uncontracted fees, "
                    "and unverified-rate items held separate until confirmed. Administrative, express processing, "
                    "onboarding, and seasonal peak surcharges require a signed written change order."
                ),
                "sample-cross-sector-v1",
            ),
            _doc(
                "KB-PRC-001",
                "Purchasing Approval Tiers, Competitive Quotes, and Anti-Splitting Rules",
                "Procurement & Purchasing",
                "purchasing",
                "Internal",
                "2027-01-15",
                (
                    "Micro-purchase (up to $2,500.00): Department Manager, 1 quote or approved catalog item. "
                    "Mid-tier ($2,500.01 to $10,000.00): Department Manager + Finance Lead, 2 written quotes. "
                    "Competitive bid tier (above $10,000.00): Procurement Officer + Finance Director, 3 written "
                    "quotes. Splitting one need into smaller orders to bypass thresholds is strictly prohibited."
                ),
                "sample-cross-sector-v1",
            ),
            _doc(
                "KB-GOV-001",
                "Human Decision Boundary and Unsent Draft Standard",
                "Governance & Human Review",
                "governance",
                "Internal",
                "2027-01-15",
                (
                    "Agents operate strictly in read-only advisory mode: never approve credits, payments, holds, "
                    "purchase orders, severity changes, or waivers. Label every outbound note UNSENT DRAFT and "
                    "flag missing evidence or conflicting timestamps directly for human reviewers."
                ),
                "sample-cross-sector-v1",
            ),
        ),
        "restricted": (
            _doc(
                "KB-FIN-R01",
                "Executive Variance Override & Dual-Signature Thresholds",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Billing variances exceeding $25,000.00 or 10% of contracted invoice value require dual "
                    "written sign-off from both the Corporate Controller and Chief Financial Officer before "
                    "settlement release or exception booking. Single-approver overrides are prohibited; retain "
                    "reconciliation workpapers for seven-year statutory audit review."
                ),
                "sample-cross-sector-v1",
            ),
            _doc(
                "KB-FIN-R02",
                "Sensitive Vendor Hold & Audit Escalation Protocol",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Repeated uncontracted surcharges, duplicate invoice submissions, or unverified rate-card "
                    "discrepancies across two billing cycles trigger a confidential vendor payment hold review "
                    "by Finance Controller, Internal Audit, and Legal Counsel. Never disclose internal audit-hold "
                    "criteria in outbound vendor drafts."
                ),
                "sample-cross-sector-v1",
            ),
        ),
    },
    "healthcare": {
        "label": "Healthcare Operations & Clinical Supply",
        "version": "sample-healthcare-v1",
        "general": (
            _doc(
                "KB-HC-001",
                "Clinical Systems Support SLA and Downtime Escalation Policy",
                "Support Operations",
                "support",
                "Internal",
                "2027-01-15",
                (
                    "Clinical EHR and diagnostic interface outages classify as SEV-1 with 30-minute triage and "
                    "2-hour clinical operations escalation. Support teams must never request or store patient "
                    "identifiers in ticket notes; preserve conflicting outage timestamps for Health IT confirmation."
                ),
                "sample-healthcare-v1",
            ),
            _doc(
                "KB-HC-002",
                "Medical Supply GPO Contract Pricing and Invoice Variance Controls",
                "Finance & Billing Controls",
                "finance",
                "Internal",
                "2027-01-15",
                (
                    "Compare distributor invoices against active Group Purchasing Organization (GPO) tier pricing "
                    "and separate cold-chain or rush-freight surcharges unless backed by a signed written addendum. "
                    "Missing evidence on lot pricing must be held for Supply Chain Finance verification."
                ),
                "sample-healthcare-v1",
            ),
            _doc(
                "KB-HC-003",
                "Biomedical Equipment Procurement and Quote Governance",
                "Procurement & Purchasing",
                "purchasing",
                "Internal",
                "2027-01-15",
                (
                    "Biomedical devices and regulated consumables require approved vendor qualification and "
                    "Clinical Engineering review prior to purchase requisition. Orders above $10,000.00 require "
                    "three competitive written bids or a documented GPO contract reference; order splitting is prohibited."
                ),
                "sample-healthcare-v1",
            ),
            _doc(
                "KB-HC-004",
                "Non-Clinical Advisory Boundary and Privacy Safeguards",
                "Governance & Human Review",
                "governance",
                "Internal",
                "2027-01-15",
                (
                    "Assistants provide administrative synthesis only and never issue clinical guidance, coverage "
                    "determinations, or vendor approvals. Label all outbound notes UNSENT DRAFT and exclude "
                    "protected health information from draft communications."
                ),
                "sample-healthcare-v1",
            ),
        ),
        "restricted": (
            _doc(
                "KB-HC-R01",
                "Restricted Payer & Vendor Settlement Authority Matrix",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Disputed hospital-vendor settlements exceeding $20,000.00 or involving retroactive GPO "
                    "rebate adjustments require dual written approval from the Health System Controller and CFO, "
                    "plus Compliance Officer sign-off for Stark/Anti-Kickback alignment."
                ),
                "sample-healthcare-v1",
            ),
            _doc(
                "KB-HC-R02",
                "Confidential Vendor Billing Audit Hold & Regulatory Escalation",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Recurring uncontracted device handling fees or unverified pass-through charges trigger a "
                    "restricted Internal Audit hold review. Do not reference internal audit triggers in vendor "
                    "correspondence; escalate findings strictly to Controller, Compliance, and General Counsel."
                ),
                "sample-healthcare-v1",
            ),
        ),
    },
    "finserv": {
        "label": "Financial Services & Regulated Operations",
        "version": "sample-finserv-v1",
        "general": (
            _doc(
                "KB-FS-001",
                "Institutional Client Support Escalation and Market-Hours SLA Policy",
                "Support Operations",
                "support",
                "Internal",
                "2027-01-15",
                (
                    "Market-hours settlement or feed disruptions classify as SEV-1 with 15-minute acknowledgment "
                    "and immediate Desk Operations escalation. Client fee concessions above $500.00 require "
                    "Managing Director approval; never promise compensation or confirm regulatory breach timelines."
                ),
                "sample-finserv-v1",
            ),
            _doc(
                "KB-FS-002",
                "Market-Data Vendor Invoice Reconciliation and Rate-Card Control",
                "Finance & Billing Controls",
                "finance",
                "Internal",
                "2027-01-15",
                (
                    "Reconcile terminal counts, redistribution tiers, and exchange pass-through fees against "
                    "executed schedules. Flag uncontracted terminal uplift charges and missing evidence on "
                    "entitlement counts separately from verified rate variances."
                ),
                "sample-finserv-v1",
            ),
            _doc(
                "KB-FS-003",
                "Third-Party Risk Procurement Thresholds and Competitive Bidding",
                "Procurement & Purchasing",
                "purchasing",
                "Internal",
                "2027-01-15",
                (
                    "All new software and data suppliers require Third-Party Risk Management onboarding prior to "
                    "requisition. Purchases above $10,000.00 require three written competitive quotes and "
                    "Procurement Officer sign-off; splitting requisitions across cost centers is prohibited."
                ),
                "sample-finserv-v1",
            ),
            _doc(
                "KB-FS-004",
                "Supervisory Review and Unsent Client Correspondence Standard",
                "Governance & Human Review",
                "governance",
                "Internal",
                "2027-01-15",
                (
                    "Advisory tools never provide investment, legal, or credit decisions. Every client, vendor, "
                    "or counterparty draft must carry the UNSENT DRAFT heading and route through registered "
                    "supervisory review before release."
                ),
                "sample-finserv-v1",
            ),
        ),
        "restricted": (
            _doc(
                "KB-FS-R01",
                "SOX Materiality Override & Dual-Controller Sign-Off Thresholds",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Accrual or vendor invoice overrides exceeding $25,000.00 or 5% of quarterly category spend "
                    "require dual sign-off from the Chief Accounting Officer and CFO under SOX ICFR key control "
                    "FIN-CTRL-14. Preserve immutable decimal workpapers for external auditor inspection."
                ),
                "sample-finserv-v1",
            ),
            _doc(
                "KB-FS-R02",
                "Confidential Counterparty Billing Hold & Sanctions Review Protocol",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Duplicate remittance instructions, unexplained intermediary bank changes, or repeated "
                    "uncontracted fees trigger an immediate restricted hold routed to Financial Crimes Compliance, "
                    "Controller, and Legal. Do not tip off external counterparties regarding internal hold flags."
                ),
                "sample-finserv-v1",
            ),
        ),
    },
    "public-sector": {
        "label": "Public Sector & Government Administration",
        "version": "sample-public-sector-v1",
        "general": (
            _doc(
                "KB-PS-001",
                "Constituent Service Escalation Targets and Accessibility Handling",
                "Support Operations",
                "support",
                "Internal",
                "2027-01-15",
                (
                    "Essential public portal outages require SEV-1 escalation within 1 hour and plain-language "
                    "status drafts reviewed by the Service Delivery Lead. Preserve conflicting incident timestamps "
                    "and missing evidence cleanly for agency operations leads."
                ),
                "sample-public-sector-v1",
            ),
            _doc(
                "KB-PS-002",
                "Prompt Payment Act Invoice Verification and Disallowed Fee Controls",
                "Finance & Billing Controls",
                "finance",
                "Internal",
                "2027-01-15",
                (
                    "Validate contractor invoices against obligated contract line items (CLINs), ceiling rates, "
                    "and delivery acceptance dates. Uncontracted expediting or administrative fees are disallowed "
                    "without a bilateral contract modification signed by the Contracting Officer."
                ),
                "sample-public-sector-v1",
            ),
            _doc(
                "KB-PS-003",
                "Cooperative Contract Purchasing, Competitive Quotes, and Anti-Splitting",
                "Procurement & Purchasing",
                "purchasing",
                "Internal",
                "2027-01-15",
                (
                    "Micro-purchases up to $2,500.00 require Program Manager review; $2,500.01-$10,000.00 require "
                    "two written quotes or an approved cooperative schedule; above $10,000.00 requires formal "
                    "three-quote competitive solicitation. Splitting requirements to evade bidding rules is prohibited."
                ),
                "sample-public-sector-v1",
            ),
            _doc(
                "KB-PS-004",
                "Public Accountability, Records Retention, and Human Determination Rule",
                "Governance & Human Review",
                "governance",
                "Internal",
                "2027-01-15",
                (
                    "Automated assistants never make benefit eligibility, contract award, or disbursement "
                    "determinations. All external notices are labeled UNSENT DRAFT and finalized by authorized "
                    "agency personnel."
                ),
                "sample-public-sector-v1",
            ),
        ),
        "restricted": (
            _doc(
                "KB-PS-R01",
                "Restricted Appropriation Exception & Chief Financial Officer Sign-Off",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Contract invoice variances exceeding obligated CLIN ceilings or $15,000.00 require dual "
                    "written authorization from the Agency CFO and Senior Contracting Officer prior to fund "
                    "reallocation, ensuring strict Anti-Deficiency compliance."
                ),
                "sample-public-sector-v1",
            ),
            _doc(
                "KB-PS-R02",
                "Inspector General Referral & Restricted Contractor Payment Hold",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Patterns of unallowable surcharges, split billing, or duplicate CLIN claims trigger a "
                    "confidential payment-hold review with Finance Control, Procurement Integrity, and Office "
                    "of Inspector General liaison. Exclude internal referral indicators from vendor drafts."
                ),
                "sample-public-sector-v1",
            ),
        ),
    },
    "manufacturing": {
        "label": "Manufacturing & Industrial Supply Chain",
        "version": "sample-manufacturing-v1",
        "general": (
            _doc(
                "KB-MFG-001",
                "Plant Telemetry & MES Support Escalation Severity Policy",
                "Support Operations",
                "support",
                "Internal",
                "2027-01-15",
                (
                    "Production-line stoppage or MES dispatch outages classify as SEV-1 with 1-hour response "
                    "and immediate Plant Operations escalation. Credits or warranty adjustments above $500.00 "
                    "require Service Director review after telemetry logs confirm outage start and end times."
                ),
                "sample-manufacturing-v1",
            ),
            _doc(
                "KB-MFG-002",
                "Three-Way Match Billing Variance and Freight Surcharge Controls",
                "Finance & Billing Controls",
                "finance",
                "Internal",
                "2027-01-15",
                (
                    "Reconcile supplier invoices against purchase orders and receiving receipts (3-way match). "
                    "Isolate steel/commodity index adjustments, expedite freight fees, and missing evidence on "
                    "unverified unit prices; uncontracted surcharges require a signed written change order."
                ),
                "sample-manufacturing-v1",
            ),
            _doc(
                "KB-MFG-003",
                "MRO & Raw Material Purchasing Tiers and Sole-Source Governance",
                "Procurement & Purchasing",
                "purchasing",
                "Internal",
                "2027-01-15",
                (
                    "Approved MRO catalog items up to $2,500.00 require Plant Manager approval; $2,500.01 to "
                    "$10,000.00 require two written quotes; orders above $10,000.00 require three competitive "
                    "quotes or an engineering-certified sole-source waiver. Splitting orders is strictly prohibited."
                ),
                "sample-manufacturing-v1",
            ),
            _doc(
                "KB-MFG-004",
                "Advisory Decision Boundary and Supplier Communication Standard",
                "Governance & Human Review",
                "governance",
                "Internal",
                "2027-01-15",
                (
                    "Assistants prepare structured reconciliations and UNSENT DRAFT supplier notes only. "
                    "Human buyers, controllers, and legal reviewers retain sole authority over purchase orders, "
                    "debit memos, holds, and contract amendments."
                ),
                "sample-manufacturing-v1",
            ),
        ),
        "restricted": (
            _doc(
                "KB-MFG-R01",
                "Executive Commodity Variance Override & Dual-Signature Controls",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Supplier price variances exceeding $25,000.00 or 10% of contracted BOM cost require dual "
                    "written approval from the Manufacturing Controller and CFO alongside documented commodity "
                    "index verification before AP release."
                ),
                "sample-manufacturing-v1",
            ),
            _doc(
                "KB-MFG-R02",
                "Restricted Supplier Debit-Hold & Quality Audit Escalation Protocol",
                "Restricted Finance Authority",
                "finance",
                "Restricted",
                "2027-02-01",
                (
                    "Repeated uncontracted expedite surcharges, short-shipped lot discrepancies, or duplicate "
                    "invoices across consecutive runs trigger a restricted payment hold review by Corporate "
                    "Controller, Internal Audit, and Supply Quality. Keep internal hold flags out of supplier drafts."
                ),
                "sample-manufacturing-v1",
            ),
        ),
    },
}


def list_industries() -> tuple[str, ...]:
    """Return the supported swappable industry pack identifiers."""
    return SUPPORTED_INDUSTRIES


def validate_search_endpoint(endpoint: str) -> str:
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise ValueError("--search-endpoint (KNOWLEDGE_SEARCH_ENDPOINT) must be a non-empty HTTPS URL")
    cleaned = endpoint.strip().rstrip("/")
    parsed = urllib_parse.urlparse(cleaned)
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not SEARCH_HOST_PATTERN.fullmatch(hostname)
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("--search-endpoint must be an HTTPS https://<service>.search.windows.net base URL")
    return f"https://{hostname}"


def validate_search_index(index_name: str, *, flag_name: str = "--general-index") -> str:
    if not isinstance(index_name, str) or not SEARCH_INDEX_PATTERN.fullmatch(index_name.strip()):
        raise ValueError(f"{flag_name} must be a valid lowercase Azure AI Search index name")
    return index_name.strip()


def _pack_digest(docs: tuple[dict[str, str], ...] | list[dict[str, str]]) -> str:
    canonical = json.dumps(list(docs), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:16]


def get_industry_pack(industry: str = DEFAULT_INDUSTRY) -> dict[str, Any]:
    """Return a validated deep copy of one swappable industry corpus pack with digests."""
    key = (industry or DEFAULT_INDUSTRY).strip().lower()
    if key not in INDUSTRY_PACKS:
        valid = ", ".join(SUPPORTED_INDUSTRIES)
        raise ValueError(f"Unknown industry pack '{industry}'. Choose from: {valid}")
    raw = INDUSTRY_PACKS[key]
    general = deepcopy(list(raw["general"]))
    restricted = deepcopy(list(raw["restricted"]))
    general_digest = _pack_digest(general)
    restricted_digest = _pack_digest(restricted)
    combined_digest = _pack_digest([*general, *restricted])
    return {
        "industry": key,
        "label": raw["label"],
        "version": raw["version"],
        "general": general,
        "restricted": restricted,
        "general_digest": general_digest,
        "restricted_digest": restricted_digest,
        "digest": combined_digest,
    }


def index_schema_definition(index_name: str) -> dict[str, Any]:
    """Build the dedicated Azure AI Search REST index schema payload (Edm.String only)."""
    safe_index = validate_search_index(index_name)
    return {
        "name": safe_index,
        "fields": deepcopy(list(INDEX_SCHEMA_FIELDS)),
    }


def build_index_plan(
    *,
    industry: str = DEFAULT_INDUSTRY,
    general_index: str = DEFAULT_GENERAL_INDEX,
    restricted_index: str = DEFAULT_RESTRICTED_INDEX,
    search_endpoint: str = "",
) -> dict[str, Any]:
    """Build an offline dry-run plan describing both RBAC tiers, documents, and digests."""
    safe_general = validate_search_index(general_index, flag_name="--general-index")
    safe_restricted = validate_search_index(restricted_index, flag_name="--restricted-index")
    if safe_general == safe_restricted:
        raise ValueError("--general-index and --restricted-index must name distinct indexes")
    validated_endpoint = validate_search_endpoint(search_endpoint) if search_endpoint.strip() else ""
    pack = get_industry_pack(industry)
    return {
        "action": "plan",
        "mutates_azure": False,
        "search_endpoint": validated_endpoint or "(offline dry-run)",
        "industry": pack["industry"],
        "industry_label": pack["label"],
        "version": pack["version"],
        "digest": pack["digest"],
        "tiers": [
            {
                "tier": "general",
                "classification": "Internal",
                "index": safe_general,
                "authorized_templates": [
                    "customer-support-escalation",
                    "finance-contract-control",
                    "purchasing-order-assistant",
                ],
                "document_count": len(pack["general"]),
                "digest": pack["general_digest"],
                "source_ids": [doc["id"] for doc in pack["general"]],
                "documents": pack["general"],
            },
            {
                "tier": "restricted",
                "classification": "Restricted",
                "index": safe_restricted,
                "authorized_templates": ["finance-contract-control"],
                "document_count": len(pack["restricted"]),
                "digest": pack["restricted_digest"],
                "source_ids": [doc["id"] for doc in pack["restricted"]],
                "documents": pack["restricted"],
            },
        ],
    }


def _default_token_provider() -> str:
    try:
        from azure.identity import DefaultAzureCredential
    except ImportError as problem:
        raise RuntimeError(
            "azure-identity is required for live Azure AI Search operations (load, verify, remove)"
        ) from problem
    with DefaultAzureCredential() as credential:
        token = credential.get_token(SEARCH_SCOPE)
    value = getattr(token, "token", None)
    if not isinstance(value, str) or not value:
        raise RuntimeError("Unable to acquire Entra bearer token for Azure AI Search")
    return value


def _search_request(
    endpoint: str,
    path: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    token: str,
    opener=None,
    allow_not_found: bool = False,
) -> tuple[int, dict[str, Any] | None]:
    base_url = validate_search_endpoint(endpoint)
    separator = "&" if "?" in path else "?"
    url = f"{base_url}{path}{separator}api-version={SEARCH_API_VERSION}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    # URL scheme/host is strictly restricted to https://*.search.windows.net by validate_search_endpoint.
    req = urllib_request.Request(url, data=data, method=method, headers=headers)  # noqa: S310
    open_fn = opener or urllib_request.urlopen
    try:
        with open_fn(req, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            status = getattr(response, "status", 200)
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib_error.HTTPError as problem:
        if allow_not_found and problem.code == 404:
            return 404, None
        raise RuntimeError(f"Azure AI Search HTTP {problem.code} on {method} {path}") from problem
    except (urllib_error.URLError, TimeoutError, OSError) as problem:
        raise RuntimeError(f"Azure AI Search request failed ({type(problem).__name__})") from problem
    if len(raw) > MAX_RESPONSE_BYTES:
        raise RuntimeError("Azure AI Search response exceeded 1 MiB safety limit")
    if not raw.strip():
        return status, None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except ValueError as problem:
        raise RuntimeError("Azure AI Search returned invalid JSON") from problem
    if not isinstance(parsed, dict):
        raise RuntimeError("Azure AI Search returned unexpected non-object JSON")
    return status, parsed


def _check_existing_index_safety(
    endpoint: str,
    index_name: str,
    *,
    token: str,
    opener=None,
) -> tuple[bool, list[dict[str, Any]]]:
    """Ensure an existing index matches our dedicated sample schema and safety invariants."""
    status, schema = _search_request(
        endpoint,
        f"/indexes('{index_name}')",
        method="GET",
        token=token,
        opener=opener,
        allow_not_found=True,
    )
    if status == 404 or schema is None:
        return False, []
    fields = schema.get("fields")
    if not isinstance(fields, list):
        raise RuntimeError(f"Index '{index_name}' schema is unreadable; refusing to mutate.")
    actual_types = {
        item.get("name"): item.get("type")
        for item in fields
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }
    if actual_types != EXPECTED_FIELD_TYPES:
        raise RuntimeError(
            f"Index '{index_name}' schema differs from dedicated sample schema; refusing to mutate."
        )
    _, docs_resp = _search_request(
        endpoint,
        f"/indexes('{index_name}')/docs/search",
        method="POST",
        body={"search": "*", "top": MAX_INDEX_DOCUMENTS + 1, "select": "id,version", "count": True},
        token=token,
        opener=opener,
    )
    docs = (docs_resp or {}).get("value")
    if not isinstance(docs, list):
        raise RuntimeError(f"Index '{index_name}' document listing failed; refusing to mutate.")
    count = (docs_resp or {}).get("@odata.count")
    if len(docs) > MAX_INDEX_DOCUMENTS or (isinstance(count, int) and count > MAX_INDEX_DOCUMENTS):
        raise RuntimeError(
            f"Index '{index_name}' contains more than {MAX_INDEX_DOCUMENTS} documents; refusing to mutate."
        )
    for item in docs:
        version = item.get("version") if isinstance(item, dict) else None
        if not isinstance(version, str) or not version.startswith(SAMPLE_VERSION_PREFIX):
            raise RuntimeError(
                f"Index '{index_name}' contains a non-sample document (missing '{SAMPLE_VERSION_PREFIX}' version); "
                "refusing to mutate."
            )
    return True, docs


def load_pack(
    *,
    search_endpoint: str,
    industry: str = DEFAULT_INDUSTRY,
    general_index: str = DEFAULT_GENERAL_INDEX,
    restricted_index: str = DEFAULT_RESTRICTED_INDEX,
    wait_seconds: int = 30,
    token_provider: Callable[[], str] | None = None,
    opener=None,
) -> dict[str, Any]:
    """Create/update both tier indexes, upload pack documents, prune stale sample docs, and verify."""
    plan = build_index_plan(
        industry=industry,
        general_index=general_index,
        restricted_index=restricted_index,
        search_endpoint=search_endpoint,
    )
    endpoint = plan["search_endpoint"]
    token = (token_provider or _default_token_provider)()
    actions: list[dict[str, Any]] = []
    for tier in plan["tiers"]:
        index_name = tier["index"]
        exists, existing_docs = _check_existing_index_safety(
            endpoint, index_name, token=token, opener=opener
        )
        if not exists:
            _search_request(
                endpoint,
                f"/indexes('{index_name}')",
                method="PUT",
                body=index_schema_definition(index_name),
                token=token,
                opener=opener,
            )
        batch = [{"@search.action": "mergeOrUpload", **doc} for doc in tier["documents"]]
        target_ids = {doc["id"] for doc in tier["documents"]}
        stale_ids = [
            item["id"]
            for item in existing_docs
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"] not in target_ids
        ]
        for stale_id in stale_ids:
            batch.append({"@search.action": "delete", "id": stale_id})
        _search_request(
            endpoint,
            f"/indexes('{index_name}')/docs/index",
            method="POST",
            body={"value": batch},
            token=token,
            opener=opener,
        )
        actions.append({
            "index": index_name,
            "classification": tier["classification"],
            "created_index": not exists,
            "uploaded": len(tier["documents"]),
            "deleted_stale": len(stale_ids),
        })
    verification = verify_pack(
        search_endpoint=endpoint,
        industry=industry,
        general_index=general_index,
        restricted_index=restricted_index,
        wait_seconds=wait_seconds,
        token_provider=lambda: token,
        opener=opener,
    )
    return {
        "action": "load",
        "industry": plan["industry"],
        "version": plan["version"],
        "digest": plan["digest"],
        "tiers": actions,
        "verification": verification,
    }


def verify_pack(
    *,
    search_endpoint: str,
    industry: str = DEFAULT_INDUSTRY,
    general_index: str = DEFAULT_GENERAL_INDEX,
    restricted_index: str = DEFAULT_RESTRICTED_INDEX,
    wait_seconds: int = 30,
    token_provider: Callable[[], str] | None = None,
    opener=None,
) -> dict[str, Any]:
    """Verify schema, document IDs, and classifications in both tier indexes (read-only)."""
    plan = build_index_plan(
        industry=industry,
        general_index=general_index,
        restricted_index=restricted_index,
        search_endpoint=search_endpoint,
    )
    endpoint = plan["search_endpoint"]
    token = (token_provider or _default_token_provider)()
    deadline = time.monotonic() + max(0, int(wait_seconds))
    last_error = ""
    while True:
        tier_reports: list[dict[str, Any]] = []
        all_ok = True
        for tier in plan["tiers"]:
            index_name = tier["index"]
            exists, docs = _check_existing_index_safety(
                endpoint, index_name, token=token, opener=opener
            )
            if not exists:
                all_ok = False
                last_error = f"Index '{index_name}' does not exist."
                break
            expected_ids = set(tier["source_ids"])
            actual_ids = {item["id"] for item in docs if isinstance(item, dict) and isinstance(item.get("id"), str)}
            if actual_ids != expected_ids:
                all_ok = False
                last_error = (
                    f"Index '{index_name}' document IDs mismatch "
                    f"(expected {sorted(expected_ids)}, found {sorted(actual_ids)})."
                )
                break
            tier_reports.append({
                "index": index_name,
                "classification": tier["classification"],
                "document_count": len(actual_ids),
                "digest": tier["digest"],
                "status": "verified",
            })
        if all_ok:
            return {
                "action": "verify",
                "status": "verified",
                "industry": plan["industry"],
                "version": plan["version"],
                "digest": plan["digest"],
                "tiers": tier_reports,
            }
        if time.monotonic() >= deadline:
            raise RuntimeError(last_error or "Index verification failed")
        time.sleep(min(2.0, max(0.1, deadline - time.monotonic())))


def remove_pack(
    *,
    search_endpoint: str,
    general_index: str = DEFAULT_GENERAL_INDEX,
    restricted_index: str = DEFAULT_RESTRICTED_INDEX,
    keep_index: bool = False,
    token_provider: Callable[[], str] | None = None,
    opener=None,
) -> dict[str, Any]:
    """Delete dedicated sample indexes (or only their sample documents with `keep_index=True`)."""
    safe_general = validate_search_index(general_index, flag_name="--general-index")
    safe_restricted = validate_search_index(restricted_index, flag_name="--restricted-index")
    if safe_general == safe_restricted:
        raise ValueError("--general-index and --restricted-index must name distinct indexes")
    endpoint = validate_search_endpoint(search_endpoint)
    token = (token_provider or _default_token_provider)()
    removed: list[dict[str, Any]] = []
    for index_name in (safe_general, safe_restricted):
        exists, existing_docs = _check_existing_index_safety(
            endpoint, index_name, token=token, opener=opener
        )
        if not exists:
            removed.append({"index": index_name, "status": "absent"})
            continue
        if keep_index:
            if existing_docs:
                batch = [{"@search.action": "delete", "id": item["id"]} for item in existing_docs]
                _search_request(
                    endpoint,
                    f"/indexes('{index_name}')/docs/index",
                    method="POST",
                    body={"value": batch},
                    token=token,
                    opener=opener,
                )
            removed.append({"index": index_name, "status": "documents_removed", "deleted": len(existing_docs)})
        else:
            _search_request(
                endpoint,
                f"/indexes('{index_name}')",
                method="DELETE",
                token=token,
                opener=opener,
            )
            removed.append({"index": index_name, "status": "index_deleted"})
    return {"action": "remove", "keep_index": keep_index, "tiers": removed}


def _format_plan_text(plan: dict[str, Any]) -> str:
    lines = [
        f"Knowledge Index Plan - {plan['industry_label']} ({plan['industry']})",
        f"  Endpoint : {plan['search_endpoint']}",
        f"  Version  : {plan['version']}",
        f"  Digest   : {plan['digest']}",
        "  Mutates  : no (dry-run)",
    ]
    for tier in plan["tiers"]:
        templates = ", ".join(tier["authorized_templates"])
        lines.append("")
        lines.append(
            f"  Tier [{tier['classification']}] -> index '{tier['index']}' "
            f"({tier['document_count']} docs, digest {tier['digest']})"
        )
        lines.append(f"    Authorized templates: {templates}")
        for doc in tier["documents"]:
            lines.append(f"    - {doc['id']}: {doc['title']} [{doc['domain']}, effective {doc['effective_date']}]")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    default_endpoint = os.getenv("KNOWLEDGE_SEARCH_ENDPOINT", "").strip()
    default_general = os.getenv("KNOWLEDGE_SEARCH_INDEX", DEFAULT_GENERAL_INDEX).strip() or DEFAULT_GENERAL_INDEX
    default_restricted = (
        os.getenv("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", DEFAULT_RESTRICTED_INDEX).strip()
        or DEFAULT_RESTRICTED_INDEX
    )

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--search-endpoint",
        "--endpoint",
        dest="search_endpoint",
        default=default_endpoint,
        help="Private Azure AI Search HTTPS endpoint (https://<service>.search.windows.net; or KNOWLEDGE_SEARCH_ENDPOINT).",
    )
    shared.add_argument(
        "--general-index",
        "--index",
        dest="general_index",
        default=default_general,
        help=f"Tier 1 Internal index name (default: {DEFAULT_GENERAL_INDEX}).",
    )
    shared.add_argument(
        "--restricted-index",
        dest="restricted_index",
        default=default_restricted,
        help=f"Tier 2 Restricted finance index name (default: {DEFAULT_RESTRICTED_INDEX}).",
    )
    shared.add_argument(
        "--industry",
        choices=SUPPORTED_INDUSTRIES,
        default=DEFAULT_INDUSTRY,
        help=f"Swappable synthetic policy corpus pack (default: {DEFAULT_INDUSTRY}).",
    )
    shared.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )

    parser = argparse.ArgumentParser(
        description=(
            "Keyless two-tier Azure AI Search corpus loader for Foundry Agent Lab "
            "(Tier 1 Internal + Tier 2 Restricted finance-only index)."
        ),
        allow_abbrev=False,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("plan", parents=[shared], help="Print dry-run two-tier index plan offline (no Azure writes).")

    load_parser = subparsers.add_parser("load", parents=[shared], help="Create/update both indexes and upload pack docs.")
    load_parser.add_argument("--confirm", action="store_true", help="Explicit confirmation required before mutating Azure.")
    load_parser.add_argument("--wait", type=int, default=30, help="Seconds to wait for indexing lag during post-load verify.")

    verify_parser = subparsers.add_parser("verify", parents=[shared], help="Verify schema and documents in both indexes.")
    verify_parser.add_argument("--wait", type=int, default=30, help="Seconds to retry for indexing lag (default: 30).")

    remove_parser = subparsers.add_parser("remove", parents=[shared], help="Delete dedicated sample indexes or documents.")
    remove_parser.add_argument("--confirm", action="store_true", help="Explicit confirmation required before mutating Azure.")
    remove_parser.add_argument("--keep-index", action="store_true", help="Delete only sample documents and keep empty indexes.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            plan = build_index_plan(
                industry=args.industry,
                general_index=args.general_index,
                restricted_index=args.restricted_index,
                search_endpoint=args.search_endpoint or "",
            )
            print(json.dumps(plan, indent=2) if args.as_json else _format_plan_text(plan))
            return 0

        if not (args.search_endpoint or "").strip():
            print("Error: --search-endpoint (or KNOWLEDGE_SEARCH_ENDPOINT) is required for live commands.", file=sys.stderr)
            return 2

        if args.command == "load":
            if not args.confirm:
                print("Error: 'load' mutates Azure AI Search and requires --confirm.", file=sys.stderr)
                return 2
            report = load_pack(
                search_endpoint=args.search_endpoint,
                industry=args.industry,
                general_index=args.general_index,
                restricted_index=args.restricted_index,
                wait_seconds=args.wait,
            )
            print(json.dumps(report, indent=2))
            return 0

        if args.command == "verify":
            report = verify_pack(
                search_endpoint=args.search_endpoint,
                industry=args.industry,
                general_index=args.general_index,
                restricted_index=args.restricted_index,
                wait_seconds=args.wait,
            )
            print(json.dumps(report, indent=2))
            return 0

        if args.command == "remove":
            if not args.confirm:
                print("Error: 'remove' mutates Azure AI Search and requires --confirm.", file=sys.stderr)
                return 2
            report = remove_pack(
                search_endpoint=args.search_endpoint,
                general_index=args.general_index,
                restricted_index=args.restricted_index,
                keep_index=args.keep_index,
            )
            print(json.dumps(report, indent=2))
            return 0
    except ValueError as problem:
        print(f"Error: {problem}", file=sys.stderr)
        return 2
    except RuntimeError as problem:
        print(f"Error: {problem}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
