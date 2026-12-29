"""Saved benchmark suites: the questions a person imports, kept so the same suite can be run again and compared.

A suite is customer-owned test data, so saving one is opt-in twice over: a Lab admin turns saving on
(WORKBENCH_BENCHMARK_SUITES_ENABLED), and a person saves a suite only by naming it and choosing Save. Saved suites
belong to the Lab, like its saved runs: anyone who can use the Lab can list, export and run them. Only the person who
created a suite can add a version or delete it; anyone else can save their own copy under another name. Saving needs Microsoft Entra sign-in (the Lab refuses to start with saving on and sign-in off), and every
route that reads or writes stored suites refuses a request without a signed-in person, so no suite is ever stored
or read as the shared anonymous caller. Each version expires after WORKBENCH_BENCHMARK_SUITE_TTL_DAYS. In Azure suites live in the Lab's existing private Cosmos DB
evaluation container, in one Lab partition; otherwise in files beside the Lab's saved runs. No new resource, endpoint
or outside service is involved.

Saving the same name again with different questions adds a version; the same questions keep the existing version.
Every version carries a content fingerprint, so a run names exactly which version it asked. A suite's ID comes from
its name, so a small counter record per suite (its ID, last version number and current creator, never its name or
questions, kept without expiry) makes version numbers keep rising after a suite is deleted or expires: `{id, version}`
never names two different sets of questions. A save checks the creator and reserves the next number in one atomic
step on that record (a lock for files, an ETag-conditional write in Cosmos DB), so two people saving the same new
name at once can't both write versions, and the number never goes backwards. Deleting a suite, or every version
expiring, frees the name for anyone. A run also sends the fingerprint it expects and is refused if it differs.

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

from azure.core import MatchConditions
from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from benchmark_core import suites
from request_fields import field_paths
from request_guard import RateGate, RequestRejected, read_json_body, request_allowed

LOGGER = logging.getLogger("uvicorn.error")

ENABLED_ENV = "WORKBENCH_BENCHMARK_SUITES_ENABLED"
TTL_ENV = "WORKBENCH_BENCHMARK_SUITE_TTL_DAYS"
DEFAULT_TTL_DAYS = 30
MAX_TTL_DAYS = 365
MAX_SUITES = 50
MAX_VERSIONS_PER_SUITE = 10
MAX_BODY_BYTES = suites.MAX_SUITE_BYTES * 2 + 4096
PREVIEW_KEYS = frozenset({"text", "format", "filename", "columns"})
SAVE_KEYS = PREVIEW_KEYS | {"name"}
PREVIEW_FIELDS = field_paths(PREVIEW_KEYS, {"columns": suites.COLUMN_KEYS})
SAVE_FIELDS = field_paths(SAVE_KEYS, {"columns": suites.COLUMN_KEYS})
PARTITION = "benchmark-suites"
# Counters live in their own partition and are only ever point-read, so listing suites never reads them.
COUNTER_PARTITION = "benchmark-suite-counters"
COUNTER_ATTEMPTS = 5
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
    "too_many_suites": (f"This Lab already has {MAX_SUITES} saved suites. Delete one you created, or wait for one "
                        "to expire, before saving another."),
    "suite_not_yours": ("Only the person who created this suite can change or delete it. Save it under another name "
                        "to keep your own copy."),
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


class SuiteNotYours(Exception):
    """Someone else created this suite, and it still has versions."""


class SuiteFull(Exception):
    """This suite ID has used every version number."""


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


def generation_of(record):
    """A counter's (or version's) ownership generation: it goes up each time the name changes hands."""
    value = record.get("generation", 0)
    return value if type(value) is int and value >= 0 else 0


def claim(counter, person, floor, now):
    """`(version, generation)` for `person` from a suite's counter record. The version is never lower than the last one
    used; the generation goes up when the name passes from an expired owner to someone else.

    Raises SuiteNotYours while another person's versions can still be live, and SuiteFull past MAX_VERSION."""
    owner, generation = counter.get("createdBy"), generation_of(counter)
    if owner is not None and owner != person:
        if not expired({"expiresAt": counter.get("ownerUntil")}, now):
            raise SuiteNotYours
        generation += 1
    last = counter.get("lastVersion")
    version = max(last if type(last) is int and last >= 0 else 0, floor) + 1
    if version > MAX_VERSION:
        raise SuiteFull
    return version, generation


def counter_record(suite_id, version, person, until, generation=0):
    return {"suiteId": suite_id, "lastVersion": version, "createdBy": person,
            "ownerUntil": None if until is None else iso(until), "generation": generation}


def still_reserved(counter, document):
    """Whether the counter still holds the owner and generation that `document` was reserved under."""
    return (counter is not None and counter.get("createdBy") == document["createdBy"]
            and generation_of(counter) == generation_of(document))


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

    def write_new(self, document):
        folder = self.root
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{document['id']}.json"
        if target.exists():
            raise SuiteConflict
        temporary = folder / f".{document['id']}.{secrets.token_hex(4)}.tmp"
        temporary.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        temporary.replace(target)

    def create(self, document):
        try:
            with self.lock:
                self.write_new(document)
        except OSError as problem:
            raise SuitesUnavailable from problem

    def publish(self, document):
        """Store a reserved version, only if its owner and generation still hold the name (same lock as reserve)."""
        try:
            with self.lock:
                if not still_reserved(self.read_counter(document["suiteId"]), document):
                    raise SuiteConflict
                self.write_new(document)
        except OSError as problem:
            raise SuitesUnavailable from problem

    def delete(self, document_id):
        if not DOCUMENT_ID.fullmatch(document_id):
            raise SuitesUnavailable("bad document id")
        try:
            (self.root / f"{document_id}.json").unlink(missing_ok=True)
        except OSError as problem:
            raise SuitesUnavailable from problem

    def counter_path(self, suite_id):
        if not SUITE_ID.fullmatch(suite_id):
            raise SuitesUnavailable("bad suite id")
        return self.root / "counters" / f"{suite_id}.json"

    def read_counter(self, suite_id):
        """A suite's counter record (`{}` if it has none). Survives delete and expiry."""
        try:
            counter = json.loads(self.counter_path(suite_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as problem:
            raise SuitesUnavailable from problem
        if not isinstance(counter, dict):
            raise SuitesUnavailable("bad counter")
        return counter

    def write_counter(self, suite_id, record):
        path = self.counter_path(suite_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.parent / f".{suite_id}.{secrets.token_hex(4)}.tmp"
        temporary.write_text(json.dumps(record), encoding="utf-8")
        temporary.replace(path)

    def reserve(self, suite_id, person, floor, now, until):
        """Check the creator and take the next version number, in one critical section."""
        try:
            with self.lock:
                version, generation = claim(self.read_counter(suite_id), person, floor, now)
                self.write_counter(suite_id, counter_record(suite_id, version, person, until, generation))
        except OSError as problem:
            raise SuitesUnavailable from problem
        return version, generation

    def release(self, suite_id, person, version):
        """After a delete: frees the name for anyone, keeping the last version number and starting a new generation.
        Returns the new generation, or None if the name was not freed.

        Only while the counter still ends at the deleted `version`, so a save that reserved a newer one keeps it."""
        try:
            with self.lock:
                counter = self.read_counter(suite_id)
                if counter.get("createdBy") != person or counter.get("lastVersion") != version:
                    return None
                generation = generation_of(counter) + 1
                self.write_counter(suite_id, counter_record(suite_id, version, None, None, generation))
        except OSError as problem:
            raise SuitesUnavailable from problem
        return generation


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

    def read_counter(self, suite_id):
        """The counter item, or None. A point read in the counter partition; it never expires (`ttl: -1`)."""
        try:
            return self.runs_store.container.read_item(f"{suite_id}-counter", partition_key=COUNTER_PARTITION)
        except ResourceNotFoundError:
            return None
        except AzureError as problem:
            raise SuitesUnavailable from problem

    def write_counter(self, suite_id, current, record):
        """Create the counter, or replace it only if nobody wrote it since `current` was read. False on a race."""
        body = {"id": f"{suite_id}-counter", "partition": COUNTER_PARTITION, "ttl": -1, **record}
        container = self.runs_store.container
        try:
            if current is None:
                container.create_item(body)
            else:
                container.replace_item(body["id"], body, etag=current["_etag"],
                                       match_condition=MatchConditions.IfNotModified)
        except ResourceExistsError:
            return False
        except AzureError as problem:
            if getattr(problem, "status_code", None) in (409, 412):
                return False
            raise SuitesUnavailable from problem
        return True

    def reserve(self, suite_id, person, floor, now, until):
        """Check the creator and take the next version number with an ETag-conditional write, retried on a race."""
        for _ in range(COUNTER_ATTEMPTS):
            current = self.read_counter(suite_id)
            version, generation = claim(current or {}, person, floor, now)
            if self.write_counter(suite_id, current, counter_record(suite_id, version, person, until, generation)):
                return version, generation
        raise SuiteConflict

    def publish(self, document):
        """Store a reserved version only if its owner and generation still hold the name: checked before the write,
        and again after it, removing the version if the name changed hands in between."""
        if not still_reserved(self.read_counter(document["suiteId"]), document):
            raise SuiteConflict
        self.create(document)
        try:
            kept = still_reserved(self.read_counter(document["suiteId"]), document)
        except SuitesUnavailable:
            kept = False
        if not kept:
            try:
                self.delete(document["id"])
            except SuitesUnavailable:
                # Reads serve only versions matching the counter, so a version left here is never listed or run.
                LOGGER.warning(json.dumps({"event": "workbench_benchmark_suite_rollback_failed",
                                           "suite_id": document["suiteId"]}))
            raise SuiteConflict

    def release(self, suite_id, person, version):
        """After a delete: frees the name and starts a new generation (see FileSuites.release)."""
        for _ in range(COUNTER_ATTEMPTS):
            current = self.read_counter(suite_id)
            if current is None or current.get("createdBy") != person or current.get("lastVersion") != version:
                return None
            generation = generation_of(current) + 1
            if self.write_counter(suite_id, current, counter_record(suite_id, version, None, None, generation)):
                return generation
        raise SuiteConflict


def latest_versions(documents):
    """`{suite_id: [versions, newest first]}`, keeping only each suite's newest ownership generation."""
    grouped = {}
    for document in documents:
        grouped.setdefault(document["suiteId"], []).append(document)
    latest = {}
    for suite_id, items in grouped.items():
        newest = max(generation_of(item) for item in items)
        latest[suite_id] = sorted((item for item in items if generation_of(item) == newest),
                                  key=lambda item: item["version"], reverse=True)
    return latest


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
        # benchmark_drafts.BenchmarkDrafts.status_for: the list carries drafting's status, so it needs no route.
        self.drafting = None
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
        """Only the suite's creator may add a version or delete it; everyone else in the Lab may only use it."""
        principal = self.principal(request)
        return principal is not None and document["createdBy"] == person_key(principal.principal_id)

    async def all_versions(self):
        """Every stored, unexpired version, including any a failed rollback left behind. For cleanup only."""
        return await asyncio.to_thread(self.store.versions, self.clock())

    async def versions(self):
        """The versions every read serves: only those whose owner and generation match their suite's counter now, so
        a version written for an earlier owner is never listed, opened, exported or run, whether or not its rollback
        succeeded."""
        return await asyncio.to_thread(self.current_versions, self.clock())

    def current_versions(self, now):
        documents = self.store.versions(now)
        counters = {suite_id: self.store.read_counter(suite_id)
                    for suite_id in sorted({document["suiteId"] for document in documents})}
        return [document for document in documents if still_reserved(counters[document["suiteId"]], document)]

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
        if self.drafting is not None:
            result["drafting"] = self.drafting(request)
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
            parsed = self.parse_request(data, PREVIEW_KEYS)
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
            parsed = self.parse_request(data, SAVE_KEYS)
        except suites.SuiteError as error:
            return self.invalid_suite(request, error)
        now, person = self.clock(), person_key(self.principal(request).principal_id)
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
            suite_id = suite_id_for(name)
            expires = now + datetime.timedelta(days=self.ttl_days)
            # The listing above is only a fast path: the creator check that counts is this atomic reservation.
            version, generation = await asyncio.to_thread(self.store.reserve, suite_id, person,
                                                          same[0]["version"] if same else 0, now, expires)
            document = {"id": f"{suite_id}-v{version}", "createdBy": person, "suiteId": suite_id, "name": name,
                        "version": version, "generation": generation, "fingerprint": parsed.fingerprint,
                        "cases": parsed.cases, "createdAt": iso(now), "expiresAt": iso(expires),
                        "ttl": self.ttl_days * 86400}
            # Fails, leaving nothing, if a delete freed the name between the reservation and this write.
            await asyncio.to_thread(self.store.publish, document)
            for old in (same or [])[MAX_VERSIONS_PER_SUITE - 1:]:
                await asyncio.to_thread(self.store.delete, old["id"])
        except SuiteNotYours:
            return self.fail(request, 403, "suite_not_yours")
        except SuiteFull:
            return self.fail(request, 409, "suite_full")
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
            if not version.isdigit() or len(version) > len(str(MAX_VERSION)) or not 1 <= int(version) <= MAX_VERSION:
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
        try:
            generation = await asyncio.to_thread(self.store.release, suite_id, found[0]["createdBy"],
                                                 found[0]["version"])
            if generation is not None:
                # A save reserved before the release may have written its version after the listing above; it
                # belongs to the old generation, so remove it rather than leave it under the next owner's name.
                for document in await self.all_versions():
                    if document["suiteId"] == suite_id and generation_of(document) < generation:
                        await asyncio.to_thread(self.store.delete, document["id"])
        except (SuitesUnavailable, SuiteConflict) as problem:
            # The versions are gone; the name stays reserved for its creator until the newest version would expire.
            LOGGER.warning(json.dumps({"event": "workbench_benchmark_suite_release_failed", "suite_id": suite_id,
                                       "error_type": type(problem).__name__}))
        LOGGER.info(json.dumps({"event": "workbench_benchmark_suite_deleted", "suite_id": suite_id,
                                "versions": len(found)}))
        return Response(status_code=204)
