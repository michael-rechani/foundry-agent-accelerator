"""Saved benchmark suites: the questions a person imports, kept so the same suite can be run again and compared.

A suite is customer-owned test data, so saving one is opt-in twice over: a Lab admin turns saving on
(WORKBENCH_BENCHMARK_SUITES_ENABLED), and a person saves a suite only by naming it and choosing Save. Saved suites
belong to the Lab, like its saved runs: anyone who can use the Lab can list, export and run them. Only the person who
created a suite, or a Lab creator (WORKBENCH_ALLOWED_CREATOR_*, when Microsoft Entra sign-in is on), can add a version
or delete it. Saving needs Microsoft Entra sign-in (the Lab refuses to start with saving on and sign-in off), and every
route that reads or writes stored suites refuses a request without a signed-in person, so no suite is ever stored
or read as the shared anonymous caller. Each version expires after WORKBENCH_BENCHMARK_SUITE_TTL_DAYS. In Azure suites live in the Lab's existing private Cosmos DB
evaluation container, in one Lab partition; otherwise in files beside the Lab's saved runs. No new resource, endpoint
or outside service is involved.

Saving the same name again with different questions adds a version; the same questions keep the existing version.
Every version carries a content fingerprint, so a run names exactly which version it asked. A suite's ID comes from
its name, so a small counter record per suite (its ID and last version number, never its name or questions, kept
without expiry) makes version numbers keep rising after a suite is deleted or expires: `{id, version}` never names
two different sets of questions. A run also sends the fingerprint it expects and is refused if it differs.

Previewing a file stores nothing. Questions, expected points, suite names and file text are never logged: log
events carry IDs, versions and counts only, and problems are reported by line number without quoting the row.
"""
import asyncio
import datetime
import hashlib
import json
import logging
import re
import secrets
import threading
from pathlib import Path

from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from benchmark_core import suites
from request_guard import RateGate, RequestRejected, read_json_body, request_allowed

LOGGER = logging.getLogger("uvicorn.error")

ENABLED_ENV = "WORKBENCH_BENCHMARK_SUITES_ENABLED"
TTL_ENV = "WORKBENCH_BENCHMARK_SUITE_TTL_DAYS"
DEFAULT_TTL_DAYS = 30
MAX_TTL_DAYS = 365
MAX_SUITES = 50
MAX_VERSIONS_PER_SUITE = 10
MAX_BODY_BYTES = suites.MAX_SUITE_BYTES * 2 + 4096
PARTITION = "benchmark-suites"
SUITE_ID = re.compile(r"suite-[0-9a-f]{32}\Z")
DOCUMENT_ID = re.compile(r"suite-[0-9a-f]{32}-v[0-9]{1,6}\Z")
FINGERPRINT = re.compile(r"[0-9a-f]{16}\Z")
MAX_VERSION = 999_999
PERSON = re.compile(r"[0-9a-f]{32}\Z")
EXPORT_TYPES = {suites.JSONL: "application/x-ndjson; charset=utf-8", suites.CSV: "text/csv; charset=utf-8"}

MESSAGES = {
    "not_enabled": "Saving suites is not turned on in this Lab. A Lab admin can turn it on.",
    "invalid": "That request can't be used. Check the suite name, file and format.",
    "invalid_suite": "The file can't be used as a suite.",
    "not_found": "That suite was not found. It may have expired or been deleted.",
    "too_many_suites": (f"This Lab already has {MAX_SUITES} saved suites. Delete one you created, or ask a Lab "
                        "admin to delete one, before saving another."),
    "suite_not_yours": ("Only the person who created this suite, or a Lab admin, can change or delete it. Save it under "
                        "another name to keep your own copy."),
    "entra_signin_required": "Sign in to save or change suites.",
    "suite_changed": "The suite changed while it was being saved. Try again.",
    "suite_full": "This suite name has used every version number. Save it under another name.",
    "suites_unavailable": "Saved suites are temporarily unavailable. Try again later.",
    "busy": "Too many suite requests at once. Try again in a minute.",
    "request_not_allowed": "That request was not allowed.",
}


class SuitesUnavailable(Exception):
    """The suite store could not be read or written."""


class SignInRequired(Exception):
    """Stored suites need a signed-in person; the request had none."""


class SuiteConflict(Exception):
    """A version with this number was saved at the same time."""


def parse_ttl_days(raw):
    if raw is None or not raw.strip():
        return DEFAULT_TTL_DAYS
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{TTL_ENV} must be a whole number of days from 1 to {MAX_TTL_DAYS}") from None
    validate_ttl_days(value)
    return value


def validate_ttl_days(value):
    if type(value) is not int or not 1 <= value <= MAX_TTL_DAYS:
        raise ValueError(f"{TTL_ENV} must be a whole number of days from 1 to {MAX_TTL_DAYS}")


def person_key(principal_id):
    """Who created a suite, as a hash, so the store never holds the person's identifier itself."""
    return hashlib.sha256(f"benchmark-suites|entra:{principal_id.lower()}".encode()).hexdigest()[:32]


def suite_id_for(name):
    """A suite's ID, from its name without regard to case, so two first saves of one name at once conflict."""
    return "suite-" + hashlib.sha256(f"benchmark-suite|{name.casefold()}".encode()).hexdigest()[:32]


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def iso(moment):
    return moment.isoformat(timespec="seconds")


def expired(document, now):
    try:
        return datetime.datetime.fromisoformat(document["expiresAt"]) <= now
    except (KeyError, TypeError, ValueError):
        return True


def valid_document(document):
    try:
        return (DOCUMENT_ID.fullmatch(document["id"]) is not None and PERSON.fullmatch(document["createdBy"]) is not None
                and SUITE_ID.fullmatch(document["suiteId"]) is not None
                and document["suiteId"] == suite_id_for(document["name"])
                and document["id"] == f"{document['suiteId']}-v{document['version']}"
                and suites.clean_name(document["name"]) == document["name"]
                and suites.fingerprint(suites.check_cases(document["cases"])) == document["fingerprint"])
    except (KeyError, TypeError, suites.SuiteError):
        return False


class FileSuites:
    """Suites as files under the Lab's evaluation directory, one file per version."""

    def __init__(self, directory):
        self.root = Path(directory) / "suites"
        self.lock = threading.Lock()

    def versions(self, now):
        found = []
        try:
            paths = sorted(self.root.glob("suite-*.json"))
        except OSError as problem:
            raise SuitesUnavailable from problem
        for path in paths:
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if expired(document, now):
                path.unlink(missing_ok=True)
            elif valid_document(document):
                found.append(document)
        return found

    def create(self, document):
        folder = self.root
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{document['id']}.json"
            with self.lock:
                if target.exists():
                    raise SuiteConflict
                temporary = folder / f".{document['id']}.{secrets.token_hex(4)}.tmp"
                temporary.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
                temporary.replace(target)
        except OSError as problem:
            raise SuitesUnavailable from problem

    def delete(self, document_id):
        if not DOCUMENT_ID.fullmatch(document_id):
            raise SuitesUnavailable("bad document id")
        try:
            (self.root / f"{document_id}.json").unlink(missing_ok=True)
        except OSError as problem:
            raise SuitesUnavailable from problem

    def counter(self, suite_id):
        if not SUITE_ID.fullmatch(suite_id):
            raise SuitesUnavailable("bad suite id")
        return self.root / "counters" / f"{suite_id}.json"

    def last_version(self, suite_id):
        """The highest version number this suite ID has ever used, or 0. Survives delete and expiry."""
        try:
            value = json.loads(self.counter(suite_id).read_text(encoding="utf-8")).get("lastVersion")
        except FileNotFoundError:
            return 0
        except (OSError, ValueError, AttributeError) as problem:
            raise SuitesUnavailable from problem
        return value if type(value) is int and value >= 0 else 0

    def record_version(self, suite_id, version):
        path = self.counter(suite_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with self.lock:
                if self.last_version(suite_id) >= version:
                    return
                temporary = path.parent / f".{suite_id}.{secrets.token_hex(4)}.tmp"
                temporary.write_text(json.dumps({"suiteId": suite_id, "lastVersion": version}), encoding="utf-8")
                temporary.replace(path)
        except OSError as problem:
            raise SuitesUnavailable from problem


class CosmosSuites:
    """Suites in the Lab's private evaluation container, in one Lab partition, expired by Cosmos TTL."""

    def __init__(self, runs_store):
        self.runs_store = runs_store

    def versions(self, now):
        try:
            items = list(self.runs_store.container.query_items(query="SELECT * FROM c", partition_key=PARTITION))
        except AzureError as problem:
            raise SuitesUnavailable from problem
        return [item for item in items if not expired(item, now) and valid_document(item)]

    def create(self, document):
        try:
            self.runs_store.container.create_item({**document, "partition": PARTITION})
        except ResourceExistsError as problem:
            raise SuiteConflict from problem
        except AzureError as problem:
            raise SuitesUnavailable from problem

    def delete(self, document_id):
        try:
            self.runs_store.container.delete_item(document_id, partition_key=PARTITION)
        except ResourceNotFoundError:
            pass
        except AzureError as problem:
            raise SuitesUnavailable from problem

    def last_version(self, suite_id):
        """The highest version number this suite ID has ever used, or 0. The counter never expires (`ttl: -1`)."""
        try:
            item = self.runs_store.container.read_item(f"{suite_id}-counter", partition_key=PARTITION)
        except ResourceNotFoundError:
            return 0
        except AzureError as problem:
            raise SuitesUnavailable from problem
        value = item.get("lastVersion")
        return value if type(value) is int and value >= 0 else 0

    def record_version(self, suite_id, version):
        if version <= self.last_version(suite_id):
            return
        try:
            self.runs_store.container.upsert_item({"id": f"{suite_id}-counter", "partition": PARTITION,
                                                   "suiteId": suite_id, "lastVersion": version, "ttl": -1})
        except AzureError as problem:
            raise SuitesUnavailable from problem


def latest_versions(documents):
    """`{suite_id: [versions, newest first]}`."""
    grouped = {}
    for document in documents:
        grouped.setdefault(document["suiteId"], []).append(document)
    return {suite_id: sorted(items, key=lambda item: item["version"], reverse=True) for suite_id, items in grouped.items()}


def summary(document, versions=(), *, can_change=False):
    cases = document["cases"]
    return {"id": document["suiteId"], "name": document["name"], "version": document["version"],
            "fingerprint": document["fingerprint"], "caseCount": len(cases),
            "expectedPointCount": sum(bool(case["outputs"].get(suites.EXPECTED_POINT)) for case in cases),
            "createdAt": document["createdAt"], "expiresAt": document["expiresAt"],
            "versions": [item["version"] for item in versions] or [document["version"]], "canChange": can_change}


def problem_body(error):
    return {"problems": [item.as_dict() for item in error.problems], "columns": error.columns,
            "needsMapping": error.needs_mapping}


def export_name(document, fmt):
    slug = re.sub(r"[^a-z0-9]+", "-", document["name"].lower()).strip("-")[:40] or "suite"
    return f"{slug}-v{document['version']}.{fmt}"


class BenchmarkSuites:
    """The /api/benchmark-suites routes, and the lookup a Lab run uses to ask a saved suite."""

    def __init__(self, settings, store, *, clock=utc_now):
        self.settings, self.store, self.clock = settings, store, clock
        self.write_gate = RateGate(30, 2)
        self.router = APIRouter()
        for path, handler, methods in (
            ("/api/benchmark-suites", self.listing, ["GET"]),
            ("/api/benchmark-suites", self.save, ["POST"]),
            ("/api/benchmark-suites/preview", self.preview, ["POST"]),
            ("/api/benchmark-suites/{suite_id}", self.detail, ["GET"]),
            ("/api/benchmark-suites/{suite_id}", self.delete, ["DELETE"]),
            ("/api/benchmark-suites/{suite_id}/export", self.export, ["GET"]),
        ):
            self.router.add_api_route(path, handler, methods=methods)

    @property
    def enabled(self):
        return self.settings.benchmark_suites_enabled

    @property
    def ttl_days(self):
        return self.settings.benchmark_suite_ttl_days

    @staticmethod
    def fail(request, status, code, *, message=None, extra=None):
        request.state.error_code = code
        return JSONResponse({"error": {"code": code, "message": message or MESSAGES[code], **(extra or {})},
                             "request_id": request.state.request_id}, status_code=status)

    def guard(self, request, *, needs_store=True):
        if not request_allowed(request, self.settings.origins):
            return self.fail(request, 403, "request_not_allowed")
        if needs_store and not self.enabled:
            return self.fail(request, 409, "not_enabled")
        return None

    def principal(self, request):
        """The signed-in person, or None. Never the shared anonymous caller: suites need Entra sign-in."""
        if not self.settings.entra_auth.enabled:
            return None
        return self.settings.entra_auth.authenticated_principal(request)

    def signed_in_denial(self, request):
        return None if self.principal(request) is not None else self.fail(request, 403, "entra_signin_required")

    def can_change(self, request, document):
        """The suite's creator or a Lab creator may add a version or delete it; everyone else may only use it."""
        principal = self.principal(request)
        return principal is not None and (document["createdBy"] == person_key(principal.principal_id)
                                          or self.settings.entra_auth.is_allowed_creator(principal))

    async def versions(self):
        return await asyncio.to_thread(self.store.versions, self.clock())

    async def find(self, request, suite_id, version=None):
        """The Lab's saved version (the newest when `version` is None), or None.

        Raises SignInRequired without a signed-in person, and SuitesUnavailable when the store can't be read."""
        if not self.enabled or not isinstance(suite_id, str) or not SUITE_ID.fullmatch(suite_id):
            return None
        if self.principal(request) is None:
            raise SignInRequired
        found = latest_versions(await self.versions()).get(suite_id, [])
        return next((item for item in found if version is None or item["version"] == version), None)

    async def body(self, request):
        try:
            data = json.loads(await read_json_body(request, MAX_BODY_BYTES, wrong_type=(400, "invalid")))
        except (RequestRejected, ValueError, UnicodeError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def parse_request(data, allowed):
        if not {"text"} <= set(data) <= allowed:
            raise suites.SuiteError([suites.Problem(None, MESSAGES["invalid"])])
        fmt, filename, columns = data.get("format") or None, data.get("filename") or "", data.get("columns") or None
        if (fmt is not None and fmt not in suites.FORMATS) or not isinstance(filename, str) or len(filename) > 200 \
                or (columns is not None and (not isinstance(columns, dict)
                                             or not all(isinstance(value, str) for value in columns.values()))):
            raise suites.SuiteError([suites.Problem(None, MESSAGES["invalid"])])
        return suites.parse(data["text"], fmt, filename=filename, columns=columns)

    def invalid_suite(self, request, error):
        return self.fail(request, 400, "invalid_suite", message=str(error), extra=problem_body(error))

    # Routes ---------------------------------------------------------------------------------------------------------

    async def listing(self, request: Request):
        if (denied := self.guard(request, needs_store=False)) is not None:
            return denied
        result = {"enabled": self.enabled, "ttlDays": self.ttl_days, "suites": [],
                  "limits": {"maxCases": suites.MAX_SUITE_CASES, "maxCharacters": suites.MAX_TEXT_CHARACTERS,
                             "maxBytes": suites.MAX_SUITE_BYTES, "maxSuites": MAX_SUITES}}
        if self.enabled:
            if (denied := self.signed_in_denial(request)) is not None:
                return denied
            try:
                grouped = latest_versions(await self.versions())
            except SuitesUnavailable:
                return self.fail(request, 503, "suites_unavailable")
            result["suites"] = sorted(
                (summary(items[0], items, can_change=self.can_change(request, items[0])) for items in grouped.values()),
                key=lambda item: item["createdAt"], reverse=True)
        return result

    async def preview(self, request: Request):
        if (denied := self.guard(request, needs_store=False)) is not None:
            return denied
        if not self.write_gate.try_admit():
            return self.fail(request, 429, "busy")
        data = await self.body(request)
        if data is None:
            return self.fail(request, 400, "invalid")
        try:
            parsed = self.parse_request(data, {"text", "format", "filename", "columns"})
        except suites.SuiteError as error:
            return self.invalid_suite(request, error)
        return {"format": parsed.format, "fingerprint": parsed.fingerprint, "caseCount": len(parsed.cases),
                "cases": parsed.cases, "columns": parsed.columns, "ignoredColumns": parsed.ignored_columns}

    async def save(self, request: Request):
        if (denied := self.guard(request)) is not None or (denied := self.signed_in_denial(request)) is not None:
            return denied
        if not self.write_gate.try_admit():
            return self.fail(request, 429, "busy")
        data = await self.body(request)
        if data is None:
            return self.fail(request, 400, "invalid")
        name = suites.clean_name(data.get("name"))
        if name is None:
            return self.fail(request, 400, "invalid", message=(
                f"Name the suite with 1 to {suites.MAX_NAME_CHARACTERS} characters."))
        try:
            parsed = self.parse_request(data, {"name", "text", "format", "filename", "columns"})
        except suites.SuiteError as error:
            return self.invalid_suite(request, error)
        now = self.clock()
        try:
            grouped = latest_versions(await self.versions())
            same = next((items for items in grouped.values() if items[0]["name"].casefold() == name.casefold()), None)
            changeable = same is None or self.can_change(request, same[0])
            if same is not None and same[0]["fingerprint"] == parsed.fingerprint:
                return JSONResponse({"suite": summary(same[0], same, can_change=changeable), "created": False})
            if not changeable:
                return self.fail(request, 403, "suite_not_yours")
            if same is None and len(grouped) >= MAX_SUITES:
                return self.fail(request, 409, "too_many_suites")
            suite_id = same[0]["suiteId"] if same else suite_id_for(name)
            used = await asyncio.to_thread(self.store.last_version, suite_id)
            version = max(same[0]["version"] if same else 0, used) + 1
            if version > MAX_VERSION:
                return self.fail(request, 409, "suite_full")
            await asyncio.to_thread(self.store.record_version, suite_id, version)
            created_by = same[0]["createdBy"] if same else person_key(self.principal(request).principal_id)
            document = {"id": f"{suite_id}-v{version}", "createdBy": created_by, "suiteId": suite_id, "name": name,
                        "version": version, "fingerprint": parsed.fingerprint, "cases": parsed.cases,
                        "createdAt": iso(now), "expiresAt": iso(now + datetime.timedelta(days=self.ttl_days)),
                        "ttl": self.ttl_days * 86400}
            await asyncio.to_thread(self.store.create, document)
            for old in (same or [])[MAX_VERSIONS_PER_SUITE - 1:]:
                await asyncio.to_thread(self.store.delete, old["id"])
        except SuiteConflict:
            return self.fail(request, 409, "suite_changed")
        except SuitesUnavailable as problem:
            LOGGER.warning(json.dumps({"event": "workbench_benchmark_suite_save_failed",
                                       "error_type": type(problem.__cause__ or problem).__name__}))
            return self.fail(request, 503, "suites_unavailable")
        LOGGER.info(json.dumps({"event": "workbench_benchmark_suite_saved", "suite_id": suite_id, "version": version,
                                "cases": len(parsed.cases), "format": parsed.format}))
        versions = [document, *(same or [])][:MAX_VERSIONS_PER_SUITE]
        return JSONResponse({"suite": summary(document, versions, can_change=True), "created": True}, status_code=201)

    async def located(self, request, suite_id, version):
        """The requested version, or an error response."""
        if not SUITE_ID.fullmatch(suite_id):
            return None, self.fail(request, 404, "not_found")
        number = None
        if version:
            if not version.isdigit() or len(version) > 4:
                return None, self.fail(request, 400, "invalid")
            number = int(version)
        try:
            found = latest_versions(await self.versions()).get(suite_id, [])
        except SuitesUnavailable:
            return None, self.fail(request, 503, "suites_unavailable")
        document = next((item for item in found if number is None or item["version"] == number), None)
        if document is None:
            return None, self.fail(request, 404, "not_found")
        return (document, found), None

    async def detail(self, request: Request, suite_id: str, version: str = ""):
        if (denied := self.guard(request)) is not None or (denied := self.signed_in_denial(request)) is not None:
            return denied
        located, problem = await self.located(request, suite_id, version)
        if problem is not None:
            return problem
        document, found = located
        return {**summary(document, found, can_change=self.can_change(request, found[0])), "cases": document["cases"]}

    async def export(self, request: Request, suite_id: str, format: str = suites.JSONL, version: str = ""):
        if (denied := self.guard(request)) is not None or (denied := self.signed_in_denial(request)) is not None:
            return denied
        if format not in suites.FORMATS:
            return self.fail(request, 400, "invalid")
        located, problem = await self.located(request, suite_id, version)
        if problem is not None:
            return problem
        document, _ = located
        return Response(suites.export(document["cases"], format), media_type=EXPORT_TYPES[format], headers={
            "Content-Disposition": f'attachment; filename="{export_name(document, format)}"',
            "X-Suite-Fingerprint": document["fingerprint"]})

    async def delete(self, request: Request, suite_id: str):
        if (denied := self.guard(request)) is not None or (denied := self.signed_in_denial(request)) is not None:
            return denied
        if not self.write_gate.try_admit():
            return self.fail(request, 429, "busy")
        located, problem = await self.located(request, suite_id, "")
        if problem is not None:
            return problem
        _, found = located
        if not self.can_change(request, found[0]):
            return self.fail(request, 403, "suite_not_yours")
        try:
            for document in found:
                await asyncio.to_thread(self.store.delete, document["id"])
        except SuitesUnavailable:
            return self.fail(request, 503, "suites_unavailable")
        LOGGER.info(json.dumps({"event": "workbench_benchmark_suite_deleted", "suite_id": suite_id,
                                "versions": len(found)}))
        return Response(status_code=204)
