import base64
import binascii
import json
import logging
import os
import re
from dataclasses import dataclass

LOGGER = logging.getLogger("uvicorn.error")

GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
HEX32 = re.compile(r"[0-9a-f]{32}\Z")
SID_HEX32 = re.compile(r"sid:([0-9a-f]{32})\Z")
SAFE_AUTH_TYPE = re.compile(r"[A-Za-z0-9_.:/ -]{1,120}\Z")
SAFE_DIAGNOSTIC_PROVIDER_LABEL = re.compile(r"[A-Za-z0-9_.:/-]{1,64}\Z")
SAFE_DIAGNOSTIC_CLAIM_TYPE = re.compile(r"[A-Za-z0-9_.:/-]{1,120}\Z")
SHARED_WORKSPACE = "shared"
MAX_PRINCIPAL_HEADER_BYTES = 32768
MAX_CLAIMS = 500
MAX_ALLOWLIST_ENTRIES = 50
MAX_PRINCIPAL_NAME_CHARS = 256
MAX_DISPLAY_NAME_CHARS = 120
MAX_DIAGNOSTIC_CLAIM_TYPES = 32

OID_CLAIM_TYPES = frozenset({
    "oid",
    "http://schemas.microsoft.com/identity/claims/objectidentifier",
})
TID_CLAIM_TYPES = frozenset({
    "tid",
    "http://schemas.microsoft.com/identity/claims/tenantid",
})
SUB_CLAIM_TYPES = frozenset({
    "sub",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier",
})
STABLE_SID_CLAIM_TYPES = frozenset({
    "stable_sid",
    "http://schemas.microsoft.com/identity/claims/stable_sid",
})
IDP_CLAIM_TYPES = frozenset({
    "idp",
    "http://schemas.microsoft.com/identity/claims/identityprovider",
})
FEDERATION_AUTH_TYPES = frozenset({
    "authenticationtypes.federation",
    "federation",
})
NON_ENTRA_PROVIDERS = frozenset({
    "github",
    "google",
    "facebook",
    "twitter",
    "microsoftaccount",
    "apple",
})
NON_ENTRA_PROVIDER_PREFIXES = ("b2c", "github", "google", "facebook", "twitter", "apple")
KNOWN_PROVIDER_LABELS = frozenset({
    "aad",
    "azureactivedirectory",
    *FEDERATION_AUTH_TYPES,
    *NON_ENTRA_PROVIDERS,
})
GROUP_CLAIM_TYPES = frozenset({
    "groups",
    "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups",
})
PRINCIPAL_NAME_CLAIM_TYPES = (
    "preferred_username",
    "upn",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/upn",
    "email",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name",
)
DISPLAY_NAME_CLAIM_TYPES = (
    "name",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name",
)


def _clean_text(value, limit):
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > limit or any(ord(char) < 32 or ord(char) == 127 for char in cleaned):
        return None
    return cleaned


def _parse_guid_list(raw, env_name):
    if not raw or not raw.strip():
        return ()
    items = []
    seen = set()
    for part in raw.split(","):
        candidate = part.strip().lower()
        if not candidate:
            continue
        if not GUID.fullmatch(candidate):
            raise ValueError(f"{env_name} must contain comma-separated Entra GUIDs")
        if candidate not in seen:
            seen.add(candidate)
            items.append(candidate)
    return tuple(items)


def _validate_guid_tuple(values, label):
    if not isinstance(values, tuple) or len(values) > MAX_ALLOWLIST_ENTRIES:
        raise ValueError(f"{label} must contain up to {MAX_ALLOWLIST_ENTRIES} Entra GUIDs")
    for item in values:
        if not isinstance(item, str) or not GUID.fullmatch(item.lower()):
            raise ValueError(f"{label} must contain valid Entra GUIDs")


@dataclass(frozen=True)
class EntraPrincipal:
    principal_id: str
    principal_name: str
    display_name: str
    groups: frozenset[str] = frozenset()
    auth_provider: str = "aad"

    def created_by_record(self):
        return {
            "display_name": self.display_name,
            "principal_name": self.principal_name,
            "principal_id": self.principal_id,
        }


@dataclass(frozen=True)
class EasyAuthResult:
    principal: EntraPrincipal | None = None
    malformed: bool = False
    reason: str | None = None
    diagnostics: dict[str, object] | None = None


def _extract_sid_hex(value: str) -> str | None:
    lowered = value.strip().lower()
    if HEX32.fullmatch(lowered):
        return lowered
    match = SID_HEX32.fullmatch(lowered)
    return match.group(1) if match else None


def _header_id_kind(header_id) -> str:
    if not isinstance(header_id, str) or not header_id.strip():
        return "absent"
    lowered = header_id.strip().lower()
    if GUID.fullmatch(lowered):
        return "guid"
    if HEX32.fullmatch(lowered):
        return "hex32"
    if SID_HEX32.fullmatch(lowered):
        return "sid_hex32"
    return "other"


def _is_non_entra_provider(normalized: str) -> bool:
    return normalized in NON_ENTRA_PROVIDERS or normalized.startswith(NON_ENTRA_PROVIDER_PREFIXES)


def _sanitize_provider_label(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return "invalid_type"
    cleaned = value.strip()
    lowered = cleaned.lower()
    if not lowered:
        return "empty"
    if lowered in KNOWN_PROVIDER_LABELS:
        return lowered
    if (
        SAFE_DIAGNOSTIC_PROVIDER_LABEL.fullmatch(cleaned)
        and not GUID.fullmatch(lowered)
        and not HEX32.fullmatch(lowered)
        and not SID_HEX32.fullmatch(lowered)
    ):
        return lowered
    return "other"


def _sanitize_claim_types(claims: list[tuple[str, str]]) -> list[str]:
    names: list[str] = []
    seen = set()
    for typ, _ in claims:
        if GUID.fullmatch(typ) or not SAFE_DIAGNOSTIC_CLAIM_TYPE.fullmatch(typ):
            label = "other"
        else:
            label = typ
        if label not in seen:
            seen.add(label)
            names.append(label)
            if len(names) >= MAX_DIAGNOSTIC_CLAIM_TYPES:
                break
    return sorted(names)


def _rejected(reason: str, diagnostics: dict[str, object], *, malformed: bool = True) -> EasyAuthResult:
    return EasyAuthResult(principal=None, malformed=malformed, reason=reason, diagnostics=dict(diagnostics))


def _log_easyauth_rejection(request, result: EasyAuthResult) -> None:
    state = getattr(request, "state", None)
    if state is not None and getattr(state, "_easyauth_rejection_logged", False):
        return
    if state is not None:
        state._easyauth_rejection_logged = True
    route = getattr(request.scope.get("route"), "path", None) if hasattr(request, "scope") else None
    path = route or (request.url.path if hasattr(request, "url") else "unknown")
    LOGGER.warning(json.dumps({
        "event": "workbench_easyauth_rejected",
        "request_id": getattr(state, "request_id", None),
        "route": path,
        "method": getattr(request, "method", None),
        "reason": result.reason or "unknown",
        "malformed": result.malformed,
        **(result.diagnostics or {}),
    }))


def sanitize_created_by(value):
    if not isinstance(value, dict):
        return None
    principal_id = value.get("principal_id")
    if not isinstance(principal_id, str) or not GUID.fullmatch(principal_id.lower()):
        return None
    display_name = _clean_text(value.get("display_name"), MAX_DISPLAY_NAME_CHARS)
    principal_name = _clean_text(value.get("principal_name"), MAX_PRINCIPAL_NAME_CHARS)
    if not display_name and not principal_name:
        return None
    resolved_principal_name = principal_name or display_name
    resolved_display_name = display_name or resolved_principal_name[:MAX_DISPLAY_NAME_CHARS]
    return {
        "display_name": resolved_display_name,
        "principal_name": resolved_principal_name,
        "principal_id": principal_id.lower(),
    }


def owner_workspace(principal_id: str) -> str:
    if not isinstance(principal_id, str):
        raise ValueError("Owner principal_id must be a valid Entra GUID")
    normalized = principal_id.strip().lower()
    if not GUID.fullmatch(normalized):
        raise ValueError("Owner principal_id must be a valid Entra GUID")
    return f"owner:{normalized}"


def document_owned_by(document, principal_id: str) -> bool:
    """Return True only when a persisted record explicitly belongs to principal_id."""
    if not isinstance(document, dict) or not isinstance(principal_id, str):
        return False
    expected_owner = principal_id.strip().lower()
    if not GUID.fullmatch(expected_owner):
        return False
    raw_owner = document.get("owner_id")
    if not isinstance(raw_owner, str) or raw_owner.strip().lower() != expected_owner:
        return False
    if document.get("workspace") != owner_workspace(expected_owner):
        return False
    created_by = document.get("created_by")
    if created_by is not None:
        sanitized = sanitize_created_by(created_by)
        if sanitized is None or sanitized["principal_id"] != expected_owner:
            return False
    return True


def parse_easyauth_headers(headers) -> EasyAuthResult:
    """Decode and strictly validate Azure Container Apps EasyAuth Entra headers.

    Fails closed (malformed=True, principal=None) whenever EasyAuth headers are present
    but incomplete, non-base64, non-JSON, non-Entra, missing an object ID, or inconsistent.
    """
    raw_principal = headers.get("x-ms-client-principal")
    header_id = headers.get("x-ms-client-principal-id")
    header_name = headers.get("x-ms-client-principal-name")
    header_idp = headers.get("x-ms-client-principal-idp")

    diag: dict[str, object] = {
        "has_principal": isinstance(raw_principal, str) and bool(raw_principal.strip()),
        "has_principal_id": isinstance(header_id, str) and bool(header_id.strip()),
        "has_principal_name": isinstance(header_name, str) and bool(header_name.strip()),
        "has_principal_idp": isinstance(header_idp, str) and bool(header_idp.strip()),
        "header_id_kind": _header_id_kind(header_id),
        "idp": _sanitize_provider_label(header_idp),
    }

    if raw_principal is None:
        if any(item is not None and item.strip() for item in (header_id, header_name, header_idp)):
            return _rejected("missing_principal_header", diag)
        return _rejected("missing_headers", diag, malformed=False)

    if not isinstance(raw_principal, str):
        return _rejected("invalid_principal_header", diag)
    trimmed = raw_principal.strip()
    if not trimmed or len(trimmed) > MAX_PRINCIPAL_HEADER_BYTES or not trimmed.isascii():
        return _rejected("invalid_principal_header", diag)

    try:
        decoded_bytes = base64.b64decode(trimmed, validate=True)
    except (binascii.Error, ValueError):
        return _rejected("invalid_base64", diag)
    try:
        payload = json.loads(decoded_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _rejected("invalid_json", diag)

    if not isinstance(payload, dict):
        return _rejected("invalid_payload", diag)

    auth_typ = payload.get("auth_typ")
    diag["auth_typ"] = _sanitize_provider_label(auth_typ)
    if header_idp is not None and header_idp.strip().lower() != "aad":
        return _rejected("unsupported_idp", diag)

    raw_claims = payload.get("claims")
    if not isinstance(raw_claims, list) or len(raw_claims) > MAX_CLAIMS:
        return _rejected("invalid_claims", diag)

    claims: list[tuple[str, str]] = []
    for entry in raw_claims:
        if not isinstance(entry, dict):
            return _rejected("invalid_claims", diag)
        typ = entry.get("typ")
        val = entry.get("val")
        if not isinstance(typ, str) or not isinstance(val, str):
            return _rejected("invalid_claims", diag)
        claims.append((typ.strip().lower(), val))

    diag["claim_types"] = _sanitize_claim_types(claims)

    idp_claims = {
        val.strip().lower()
        for typ, val in claims
        if typ in IDP_CLAIM_TYPES and val.strip()
    }
    oids = set()
    tids = set()
    subs = set()
    stable_sids = set()
    groups = set()
    by_type: dict[str, list[str]] = {}
    for typ, val in claims:
        by_type.setdefault(typ, []).append(val)
        if typ in OID_CLAIM_TYPES:
            normalized = val.strip().lower()
            if not GUID.fullmatch(normalized):
                return _rejected("invalid_oid", diag)
            oids.add(normalized)
        elif typ in TID_CLAIM_TYPES:
            normalized = val.strip().lower()
            if not GUID.fullmatch(normalized):
                return _rejected("invalid_tid", diag)
            tids.add(normalized)
        elif typ in SUB_CLAIM_TYPES:
            cleaned_sub = _clean_text(val, MAX_PRINCIPAL_NAME_CHARS)
            if cleaned_sub:
                subs.add(cleaned_sub)
                sid_hex = _extract_sid_hex(cleaned_sub)
                if sid_hex:
                    stable_sids.add(sid_hex)
        elif typ in STABLE_SID_CLAIM_TYPES:
            cleaned_sid = _clean_text(val, MAX_PRINCIPAL_NAME_CHARS)
            if cleaned_sid:
                subs.add(cleaned_sid)
                sid_hex = _extract_sid_hex(cleaned_sid)
                if sid_hex:
                    stable_sids.add(sid_hex)
        elif typ in GROUP_CLAIM_TYPES:
            normalized = val.strip().lower()
            if not GUID.fullmatch(normalized):
                return _rejected("invalid_group", diag)
            groups.add(normalized)

    if len(tids) > 1:
        return _rejected("multiple_tids", diag)

    header_confirms_aad = isinstance(header_idp, str) and header_idp.strip().lower() == "aad"
    if auth_typ is not None:
        if not isinstance(auth_typ, str):
            return _rejected("unsupported_auth_type", diag)
        cleaned_auth_typ = auth_typ.strip()
        normalized_auth_typ = cleaned_auth_typ.lower()
        if not normalized_auth_typ or _is_non_entra_provider(normalized_auth_typ):
            return _rejected("unsupported_auth_type", diag)
        if normalized_auth_typ == "aad":
            pass
        elif normalized_auth_typ in FEDERATION_AUTH_TYPES:
            if not (header_confirms_aad or "aad" in idp_claims):
                return _rejected("unsupported_auth_type", diag)
        elif (
            header_confirms_aad
            and SAFE_AUTH_TYPE.fullmatch(cleaned_auth_typ)
            and len(tids) == 1
        ):
            pass
        else:
            return _rejected("unsupported_auth_type", diag)

    diag["oid_count"] = len(oids)
    if len(oids) == 0:
        return _rejected("missing_oid", diag)
    if len(oids) > 1:
        return _rejected("multiple_oids", diag)
    principal_id = next(iter(oids))

    if header_id is not None and header_id.strip():
        cleaned_header_id = _clean_text(header_id, MAX_PRINCIPAL_NAME_CHARS)
        if not cleaned_header_id:
            return _rejected("invalid_header_id", diag)
        lowered_header_id = cleaned_header_id.lower()
        if GUID.fullmatch(lowered_header_id):
            if lowered_header_id != principal_id:
                return _rejected("principal_id_mismatch", diag)
        elif cleaned_header_id in subs or lowered_header_id == principal_id.replace("-", ""):
            pass
        else:
            # Container Apps EasyAuth emits a 32-hex UserHash or sid:<32-hex> when WEBSITE_AUTH_HIDE_DEPRECATED_SID=False.
            header_sid_hex = _extract_sid_hex(cleaned_header_id)
            if header_sid_hex is None:
                return _rejected("principal_id_mismatch", diag)
            if stable_sids and header_sid_hex not in stable_sids:
                return _rejected("principal_id_mismatch", diag)

    principal_name = None
    for claim_type in PRINCIPAL_NAME_CLAIM_TYPES:
        for candidate in by_type.get(claim_type, ()):
            cleaned = _clean_text(candidate, MAX_PRINCIPAL_NAME_CHARS)
            if cleaned:
                principal_name = cleaned
                break
        if principal_name:
            break
    if not principal_name and header_name is not None:
        principal_name = _clean_text(header_name, MAX_PRINCIPAL_NAME_CHARS)

    display_name = None
    for claim_type in DISPLAY_NAME_CLAIM_TYPES:
        for candidate in by_type.get(claim_type, ()):
            cleaned = _clean_text(candidate, MAX_DISPLAY_NAME_CHARS)
            if cleaned:
                display_name = cleaned
                break
        if display_name:
            break

    resolved_principal_name = principal_name or display_name or principal_id
    resolved_display_name = display_name or resolved_principal_name[:MAX_DISPLAY_NAME_CHARS]

    return EasyAuthResult(
        principal=EntraPrincipal(
            principal_id=principal_id,
            principal_name=resolved_principal_name,
            display_name=resolved_display_name,
            groups=frozenset(groups),
            auth_provider="aad",
        ),
        malformed=False,
    )


@dataclass(frozen=True)
class EntraAuthSettings:
    enabled: bool = False
    allowed_creator_group_ids: tuple[str, ...] = ()
    allowed_creator_principal_ids: tuple[str, ...] = ()
    creation_key_break_glass: bool = False

    @classmethod
    def from_env(cls):
        enabled = os.getenv("WORKBENCH_ENTRA_AUTH_ENABLED", "false")
        if enabled not in {"true", "false"}:
            raise ValueError("WORKBENCH_ENTRA_AUTH_ENABLED must be true or false")
        break_glass = os.getenv("WORKBENCH_CREATION_KEY_BREAK_GLASS", "false")
        if break_glass not in {"true", "false"}:
            raise ValueError("WORKBENCH_CREATION_KEY_BREAK_GLASS must be true or false")
        return cls(
            enabled=enabled == "true",
            allowed_creator_group_ids=_parse_guid_list(
                os.getenv("WORKBENCH_ALLOWED_CREATOR_GROUP_IDS", ""),
                "WORKBENCH_ALLOWED_CREATOR_GROUP_IDS",
            ),
            allowed_creator_principal_ids=_parse_guid_list(
                os.getenv("WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS", ""),
                "WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS",
            ),
            creation_key_break_glass=break_glass == "true",
        )

    def validate(self, mode, *, key_sha256="", private_presenter_mode=False):
        if type(self.enabled) is not bool:
            raise ValueError("Entra authentication enablement must be a boolean")
        if type(self.creation_key_break_glass) is not bool:
            raise ValueError("Creation key break-glass setting must be a boolean")
        _validate_guid_tuple(self.allowed_creator_group_ids, "WORKBENCH_ALLOWED_CREATOR_GROUP_IDS")
        _validate_guid_tuple(self.allowed_creator_principal_ids, "WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS")
        if self.enabled and mode != "private":
            raise ValueError("Microsoft Entra sign-in requires a private Lab")
        if self.enabled and private_presenter_mode:
            raise ValueError("Microsoft Entra sign-in cannot be combined with private presenter mode")
        if self.creation_key_break_glass:
            if not self.enabled:
                raise ValueError("WORKBENCH_CREATION_KEY_BREAK_GLASS requires WORKBENCH_ENTRA_AUTH_ENABLED=true")
            if not re.fullmatch(r"[a-f0-9]{64}", key_sha256):
                raise ValueError("WORKBENCH_CREATION_KEY_BREAK_GLASS requires a SHA-256 operator-key verifier")

    def inspect(self, request) -> EasyAuthResult:
        if not self.enabled or request is None:
            return EasyAuthResult(principal=None, malformed=False)
        state = getattr(request, "state", None)
        cached = getattr(state, "_easyauth_result", None) if state is not None else None
        if cached is not None:
            return cached
        result = parse_easyauth_headers(request.headers)
        if state is not None:
            state._easyauth_result = result
        if result.malformed:
            _log_easyauth_rejection(request, result)
        return result

    def log_rejection(self, request, result: EasyAuthResult | None = None) -> None:
        if not self.enabled or request is None:
            return
        inspection = result if result is not None else self.inspect(request)
        if inspection.malformed or inspection.principal is None:
            _log_easyauth_rejection(request, inspection)

    def authenticated_principal(self, request) -> EntraPrincipal | None:
        inspection = self.inspect(request)
        if inspection.malformed or inspection.principal is None:
            self.log_rejection(request, inspection)
            return None
        return inspection.principal

    def is_allowed_creator(self, principal: EntraPrincipal | None) -> bool:
        if not self.enabled or principal is None:
            return False
        allowed_principals = {item.lower() for item in self.allowed_creator_principal_ids}
        if principal.principal_id.lower() in allowed_principals:
            return True
        allowed_groups = {item.lower() for item in self.allowed_creator_group_ids}
        return bool(allowed_groups and (principal.groups & allowed_groups))
