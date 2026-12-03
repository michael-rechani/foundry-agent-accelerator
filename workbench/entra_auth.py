import base64
import binascii
import json
import os
import re
from dataclasses import dataclass

GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
SHARED_WORKSPACE = "shared"
MAX_PRINCIPAL_HEADER_BYTES = 32768
MAX_CLAIMS = 500
MAX_ALLOWLIST_ENTRIES = 50
MAX_PRINCIPAL_NAME_CHARS = 256
MAX_DISPLAY_NAME_CHARS = 120

OID_CLAIM_TYPES = frozenset({
    "oid",
    "http://schemas.microsoft.com/identity/claims/objectidentifier",
})
SUB_CLAIM_TYPES = frozenset({
    "sub",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier",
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

    if raw_principal is None:
        if any(item is not None and item.strip() for item in (header_id, header_name, header_idp)):
            return EasyAuthResult(principal=None, malformed=True)
        return EasyAuthResult(principal=None, malformed=False)

    if not isinstance(raw_principal, str):
        return EasyAuthResult(principal=None, malformed=True)
    trimmed = raw_principal.strip()
    if not trimmed or len(trimmed) > MAX_PRINCIPAL_HEADER_BYTES or not trimmed.isascii():
        return EasyAuthResult(principal=None, malformed=True)

    try:
        decoded_bytes = base64.b64decode(trimmed, validate=True)
        payload = json.loads(decoded_bytes.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return EasyAuthResult(principal=None, malformed=True)

    if not isinstance(payload, dict):
        return EasyAuthResult(principal=None, malformed=True)

    auth_typ = payload.get("auth_typ")
    if auth_typ is not None:
        if not isinstance(auth_typ, str) or auth_typ.strip().lower() != "aad":
            return EasyAuthResult(principal=None, malformed=True)
    if header_idp is not None and header_idp.strip().lower() != "aad":
        return EasyAuthResult(principal=None, malformed=True)

    raw_claims = payload.get("claims")
    if not isinstance(raw_claims, list) or len(raw_claims) > MAX_CLAIMS:
        return EasyAuthResult(principal=None, malformed=True)

    claims: list[tuple[str, str]] = []
    for entry in raw_claims:
        if not isinstance(entry, dict):
            return EasyAuthResult(principal=None, malformed=True)
        typ = entry.get("typ")
        val = entry.get("val")
        if not isinstance(typ, str) or not isinstance(val, str):
            return EasyAuthResult(principal=None, malformed=True)
        claims.append((typ.strip().lower(), val))

    oids = set()
    subs = set()
    groups = set()
    by_type: dict[str, list[str]] = {}
    for typ, val in claims:
        by_type.setdefault(typ, []).append(val)
        if typ in OID_CLAIM_TYPES:
            normalized = val.strip().lower()
            if not GUID.fullmatch(normalized):
                return EasyAuthResult(principal=None, malformed=True)
            oids.add(normalized)
        elif typ in SUB_CLAIM_TYPES:
            cleaned_sub = _clean_text(val, MAX_PRINCIPAL_NAME_CHARS)
            if cleaned_sub:
                subs.add(cleaned_sub)
        elif typ in GROUP_CLAIM_TYPES:
            normalized = val.strip().lower()
            if not GUID.fullmatch(normalized):
                return EasyAuthResult(principal=None, malformed=True)
            groups.add(normalized)

    if len(oids) != 1:
        return EasyAuthResult(principal=None, malformed=True)
    principal_id = next(iter(oids))

    if header_id is not None and header_id.strip():
        cleaned_header_id = _clean_text(header_id, MAX_PRINCIPAL_NAME_CHARS)
        if not cleaned_header_id:
            return EasyAuthResult(principal=None, malformed=True)
        if GUID.fullmatch(cleaned_header_id.lower()):
            if cleaned_header_id.lower() != principal_id:
                return EasyAuthResult(principal=None, malformed=True)
        elif cleaned_header_id not in subs:
            return EasyAuthResult(principal=None, malformed=True)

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
        return parse_easyauth_headers(request.headers)

    def authenticated_principal(self, request) -> EntraPrincipal | None:
        inspection = self.inspect(request)
        if inspection.malformed:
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
