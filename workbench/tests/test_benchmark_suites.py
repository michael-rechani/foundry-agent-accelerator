import asyncio
import datetime
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from azure.core import MatchConditions
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError, ServiceRequestError
from azure.cosmos.exceptions import CosmosHttpResponseError
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

import benchmark_suites as bs
from app import Settings
from benchmark_core import suites
from entra_auth import EntraAuthSettings
from log_capture import CapturedLabLogs
from .test_entra_auth import easyauth_headers

ENDPOINT = "https://example.services.ai.azure.com/api/projects/test"
SUITE = bs.suite_id_for("Support")
HEADERS = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
CREATOR = "44444444-4444-4444-4444-444444444444"
COLLEAGUE = "55555555-5555-5555-5555-555555555555"
ADMIN = "66666666-6666-6666-6666-666666666666"
ADMIN_GROUP = "33333333-3333-3333-3333-333333333333"
SIGNED_IN = EntraAuthSettings(enabled=True, allowed_creator_group_ids=(ADMIN_GROUP,))
SECRET = "Private question text that must never be logged"
POINT = "private expected point"


def stored_files(folder):
    return [path for path in Path(folder).rglob("*") if path.is_file()]


def saved_versions(folder):
    """The stored suite versions, not the per-suite version counters."""
    return [path for path in stored_files(folder) if path.suffix == ".json" and path.parent.name != "counters"]


def jsonl(*rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


class FakeContainer:
    """A Cosmos container with ETags: `replace_item` with a stale ETag fails with 412, `create_item` with 409.

    `before_write` runs once just before the next counter write, to let another writer get in first."""

    def __init__(self):
        self.items, self.tag, self.before_write, self.history = {}, 0, None, []

    def stamp(self, body):
        self.tag += 1
        stored = {**body, "_etag": f"etag-{self.tag}"}
        self.items[(body["partition"], body["id"])] = stored
        if body["partition"] == bs.COUNTER_PARTITION:
            self.history.append(body["lastVersion"])

    def interleave(self):
        hook, self.before_write = self.before_write, None
        if hook is not None:
            hook()

    def create_item(self, body):
        self.interleave()
        if (body["partition"], body["id"]) in self.items:
            raise ResourceExistsError("exists")
        self.stamp(body)

    def replace_item(self, item, body, *, etag, match_condition):
        assert match_condition == MatchConditions.IfNotModified
        self.interleave()
        if self.items[(body["partition"], item)]["_etag"] != etag:
            raise CosmosHttpResponseError(status_code=412, message="stale")
        self.stamp(body)

    def read_item(self, item, partition_key):
        if (partition_key, item) not in self.items:
            raise ResourceNotFoundError("none")
        return dict(self.items[(partition_key, item)])

    def query_items(self, query, partition_key):
        self.queried = partition_key
        return [dict(item) for (partition, _), item in self.items.items() if partition == partition_key]

    def delete_item(self, item, partition_key):
        if self.items.pop((partition_key, item), None) is None:
            raise ResourceNotFoundError("none")


def worst_case_suite():
    """The largest suite the row and field limits allow: 4-byte characters everywhere, formula-guarded cells and
    different metadata keys on every row, so CSV has the most columns."""
    return [suites.make_case(f"={number:02d}" + "\U0001F600" * (suites.MAX_TEXT_CHARACTERS - 3),
                             "@" + "\U0001F600" * (suites.MAX_TEXT_CHARACTERS - 1),
                             {f"k{number:02d}{key}" + "x" * 36: "\U0001F600" * suites.MAX_METADATA_VALUE_CHARACTERS
                              for key in range(suites.MAX_METADATA_KEYS)})
            for number in range(suites.MAX_SUITE_CASES)]


class ParserTests(unittest.TestCase):
    def problems(self, text, **options):
        with self.assertRaises(suites.SuiteError) as caught:
            suites.parse(text, **options)
        return caught.exception

    def test_csv_with_quoted_commas_unicode_bom_and_metadata(self):
        text = ('\ufeffquestion,expected_point,metadata.topic\r\n'
                '"Can I return a lamp, a chair, or both?",receipt,returns\r\n'
                '"Wie lange dauert die Lieferung? 配送",  5 Tage ,\r\n'
                '\r\n'
                '"A question\r\nover two lines",,\r\n')
        parsed = suites.parse(text, filename="suite.csv")
        self.assertEqual(parsed.format, "csv")
        self.assertEqual(parsed.cases, [
            suites.make_case("Can I return a lamp, a chair, or both?", "receipt", {"topic": "returns"}),
            suites.make_case("Wie lange dauert die Lieferung? 配送", "5 Tage"),
            suites.make_case("A question\nover two lines"),
        ])

    def test_csv_refuses_misaligned_rows_by_line_without_quoting_them(self):
        error = self.problems("question,expected_point\nFine?,yes\n"
                              f"{SECRET}, with a comma, and another\nOnly one\n", fmt="csv")
        self.assertEqual([item.line for item in error.problems], [3, 4])
        self.assertIn("more fields than the header", error.problems[0].message)
        self.assertIn("fewer fields", error.problems[1].message)
        self.assertIn("double quotes", error.problems[0].message)
        self.assertNotIn(SECRET, json.dumps([item.as_dict() for item in error.problems]))

    def test_csv_with_other_columns_needs_mapping_then_reads_them(self):
        text = "Prompt,Answer,Owner\nWhat is the refund window?,30 days,team-a\n"
        error = self.problems(text)
        self.assertTrue(error.needs_mapping)
        self.assertEqual(error.columns, ["Prompt", "Answer", "Owner"])
        parsed = suites.parse(text, columns={"question": "Prompt", "expected_point": "Answer"})
        self.assertEqual(parsed.cases, [suites.make_case("What is the refund window?", "30 days")])
        self.assertEqual(parsed.ignored_columns, ["Owner"])
        self.assertTrue(self.problems(text, columns={"question": "Missing"}).needs_mapping)
        self.assertTrue(self.problems(text, columns={"question": "Prompt", "expected_point": "Prompt"}).needs_mapping)

    def test_header_matches_case_insensitively(self):
        self.assertEqual(suites.parse("Question,Expected_Point\nHi?,hello\n").cases,
                         [suites.make_case("Hi?", "hello")])

    def test_jsonl_rows_and_line_numbered_problems(self):
        text = jsonl({"inputs": {"question": "Où est ma commande ?"}, "outputs": {"expected_point": "suivi"},
                      "metadata": {"source": "ticket-12"}},
                     {"inputs": {"question": "Status?"}, "outputs": None})
        parsed = suites.parse(text)
        self.assertEqual(parsed.format, "jsonl")
        self.assertEqual(parsed.cases[0], suites.make_case("Où est ma commande ?", "suivi", {"source": "ticket-12"}))
        bad = ("\n".join([
            json.dumps({"inputs": {"question": SECRET}}),
            "not json " + SECRET,
            json.dumps({"inputs": {"prompt": "x"}}),
            json.dumps({"inputs": {"question": "x"}, "outputs": {"reference": "y"}}),
            json.dumps({"inputs": {"question": "x"}, "extra": 1}),
            json.dumps({"inputs": {"question": "x"}, "metadata": {"n": 3}}),
            json.dumps({"inputs": {"question": "x\u202e"}}),
            json.dumps({"inputs": {"question": SECRET.upper()}}),
            json.dumps({"inputs": {"question": "   "}}),
        ]))
        error = self.problems(bad, fmt="jsonl")
        self.assertEqual([item.line for item in error.problems], [2, 3, 4, 5, 6, 7, 8, 9])
        self.assertIn("repeats the question on line 1", error.problems[6].message)
        self.assertNotIn(SECRET.lower(), json.dumps([item.as_dict() for item in error.problems]).lower())

    def test_limits(self):
        rows = "".join(f"Question {number}?\n" for number in range(suites.MAX_SUITE_CASES + 1))
        error = self.problems("question\n" + rows)
        self.assertIn(f"at most {suites.MAX_SUITE_CASES}", error.problems[0].message)
        self.assertIn("1000 characters", self.problems("question\n" + "x" * 1001 + "\n").problems[0].message)
        self.assertIn("KB", self.problems("question\n" + "x" * suites.MAX_SUITE_BYTES).problems[0].message)
        self.assertIn("empty", self.problems("\ufeff  \n").problems[0].message)
        self.assertIn("no questions", self.problems("question,expected_point\n,\n").problems[0].message)

    def test_round_trip_is_lossless_in_both_formats(self):
        cases = [suites.make_case('Quotes "inside", commas, and ünïcödé 日本', "a, b", {"b": "2", "a": "x,y"}),
                 suites.make_case("Line one\nline two"),
                 suites.make_case("Leading = sign", "=1+1")]
        for fmt in suites.FORMATS:
            with self.subTest(fmt=fmt):
                exported = suites.export(cases, fmt)
                again = suites.parse(exported, fmt)
                self.assertEqual(again.cases, cases)
                self.assertEqual(suites.export(again.cases, fmt), exported)
                self.assertEqual(again.fingerprint, suites.fingerprint(cases))

    def test_csv_export_neutralizes_formula_cells_and_import_restores_them(self):
        risky = ["=SUM(A1:A9)", "+1", "-5 degrees", "@user", "'=already quoted", "''=x", "'plain", "'", "a=b"]
        cases = [suites.make_case(f"Q{number} {value}", value, {"tag": value}) for number, value in enumerate(risky)]
        cases.append(suites.make_case("=HYPERLINK(\"x\")", "-1"))
        exported = suites.export(cases, "csv")
        rows = list(__import__("csv").reader(exported.splitlines()))[1:]
        for row in rows:
            for cell in row:
                self.assertFalse(cell.lstrip("'")[:1] in suites.FORMULA_START and not cell.startswith("'"), cell)
        self.assertEqual(rows[0][1:], ["'=SUM(A1:A9)", "'=SUM(A1:A9)"])
        self.assertEqual(rows[6][1:], ["'plain", "'plain"])
        self.assertEqual(rows[4][1], "''=already quoted")
        again = suites.parse(exported, "csv")
        self.assertEqual(again.cases, cases)
        self.assertEqual(again.fingerprint, suites.fingerprint(cases))
        self.assertIn('"expected_point": "=SUM(A1:A9)"', suites.export(cases, "jsonl"))
        self.assertEqual(suites.parse(suites.export(cases, "jsonl"), "jsonl").cases, cases)

    def test_metadata_keys_that_differ_only_by_case_are_refused(self):
        text = jsonl({"inputs": {"question": "Hi?"}, "metadata": {"Topic": "a", "topic": "b"}})
        error = self.problems(text, fmt="jsonl")
        self.assertEqual([item.line for item in error.problems], [1])
        self.assertIn("differ only by letter case", error.problems[0].message)
        self.assertEqual(len(suites.parse(jsonl({"inputs": {"question": "Hi?"}, "metadata": {"Topic": "a"}})).cases), 1)

    def test_metadata_key_spellings_must_match_across_rows(self):
        text = jsonl({"inputs": {"question": "One?"}, "metadata": {"Tag": "a"}},
                     {"inputs": {"question": "Two?"}, "metadata": {"other": "b"}},
                     {"inputs": {"question": "Three?"}, "metadata": {"tag": "c"}})
        error = self.problems(text, fmt="jsonl")
        self.assertEqual([item.line for item in error.problems], [3])
        self.assertIn("earlier line", error.problems[0].message)
        with self.assertRaises(suites.SuiteError):
            suites.check_cases([suites.make_case("One?", "", {"Tag": "a"}), suites.make_case("Two?", "", {"tag": "b"})])
        same = jsonl({"inputs": {"question": "One?"}, "metadata": {"Tag": "a"}},
                     {"inputs": {"question": "Two?"}, "metadata": {"Tag": "b"}})
        self.assertEqual(suites.parse(suites.export(suites.parse(same).cases, "csv"), "csv").cases,
                         suites.parse(same).cases)

    def test_any_suite_within_the_row_and_field_limits_exports_and_imports_again_in_both_formats(self):
        cases = worst_case_suite()
        self.assertEqual(suites.check_cases(cases), cases)
        for fmt in suites.FORMATS:
            with self.subTest(fmt=fmt):
                exported = suites.export(cases, fmt)
                self.assertGreater(len(exported.encode()), 512 * 1024)
                self.assertLessEqual(len(exported.encode()), suites.MAX_SUITE_BYTES)
                again = suites.parse(exported, fmt)
                self.assertEqual((again.cases, again.fingerprint), (cases, suites.fingerprint(cases)))
        document = {"id": f"{SUITE}-v1", "createdBy": bs.person_key(CREATOR), "suiteId": SUITE, "name": "Support",
                    "version": 1, "fingerprint": suites.fingerprint(cases), "cases": cases}
        self.assertTrue(bs.valid_document(document))
        too_long = [suites.make_case("x" * (suites.MAX_TEXT_CHARACTERS + 1))]
        with self.assertRaises(suites.SuiteError):
            suites.check_cases(too_long)
        with self.assertRaises(suites.SuiteError):
            suites.parse("question\n" + "x" * suites.MAX_SUITE_BYTES + "\n")

    def test_suite_ids_are_128_bits_and_bound_to_the_name(self):
        self.assertRegex(SUITE, r"\Asuite-[0-9a-f]{32}\Z")
        cases = [suites.make_case("Hi?")]
        document = {"id": f"{SUITE}-v1", "createdBy": bs.person_key(CREATOR), "suiteId": SUITE, "name": "Support",
                    "version": 1, "fingerprint": suites.fingerprint(cases), "cases": cases}
        self.assertTrue(bs.valid_document(document))
        self.assertTrue(bs.valid_document({**document, "name": "SUPPORT"}))
        self.assertFalse(bs.valid_document({**document, "name": "Billing"}))
        other = bs.suite_id_for("Billing")
        self.assertFalse(bs.valid_document({**document, "suiteId": other, "id": f"{other}-v1"}))

    def test_fingerprint_is_stable_and_content_sensitive(self):
        cases = [suites.make_case("One?", "x", {"b": "1", "a": "2"})]
        reordered = [suites.make_case("One?", "x", {"a": "2", "b": "1"})]
        self.assertEqual(suites.fingerprint(cases), suites.fingerprint(reordered))
        self.assertEqual(suites.fingerprint(cases), "b9a780ee5eb2e2d7")
        self.assertNotEqual(suites.fingerprint(cases), suites.fingerprint([suites.make_case("One?", "y")]))
        csv_cases = suites.parse("question,expected_point,metadata.a,metadata.b\nOne?,x,2,1\n").cases
        self.assertEqual(suites.fingerprint(csv_cases), suites.fingerprint(cases))


class DescriptionTests(unittest.TestCase):
    # The same phrases as unit/literal-check.test.ts, so the Lab and the page agree on what reads as a description.
    def test_descriptions_of_an_answer_are_spotted_and_literal_words_are_not(self):
        for phrase in ("Offers refund or replacement and asks for a photo", "Offers a refund",
                       "Asks for the order number", "Should apologize first", "Describes the document types it supports",
                       "Refund within thirty days of purchase", "\u201cMentions receipts\u201d"):
            with self.subTest(phrase=phrase):
                self.assertTrue(suites.looks_like_description(phrase))
        self.assertFalse(suites.starts_by_describing("Refund within thirty days of purchase"))
        self.assertTrue(suites.starts_by_describing("Offers a refund"))
        for phrase in ("", "  ", "30 days", "ACCT-DEMO-4091", "order number", "PDF and Word", "listserv settings",
                       "policy summary", "Special refund window", "photo of the damage",
                       # Unicode words: never a verb, whatever their case or accents, as on the page.
                       "list\u00e9s ici", "\u0130ncludes taxes",
                       # Verbs that are also nouns count only as the first word.
                       "United States", "list price", "price lists"):
            with self.subTest(phrase=phrase):
                self.assertFalse(suites.looks_like_description(phrase))


class FileStoreTests(unittest.TestCase):
    def test_expired_and_tampered_versions_are_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            store = bs.FileSuites(folder)
            creator = bs.person_key(CREATOR)
            now = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
            cases = [suites.make_case("Hi?")]
            base = {"createdBy": creator, "suiteId": SUITE, "name": "Support", "cases": cases,
                    "fingerprint": suites.fingerprint(cases), "createdAt": bs.iso(now)}
            store.create({**base, "id": f"{SUITE}-v1", "version": 1,
                          "expiresAt": bs.iso(now - datetime.timedelta(seconds=1))})
            store.create({**base, "id": f"{SUITE}-v2", "version": 2,
                          "expiresAt": bs.iso(now + datetime.timedelta(days=1))})
            store.create({**base, "id": f"{SUITE}-v3", "version": 3, "fingerprint": "0" * 16,
                          "expiresAt": bs.iso(now + datetime.timedelta(days=1))})
            self.assertEqual([item["version"] for item in store.versions(now)], [2])
            self.assertFalse((Path(folder) / "suites" / f"{SUITE}-v1.json").exists())
            with self.assertRaises(bs.SuiteConflict):
                store.create({**base, "id": f"{SUITE}-v2", "version": 2, "expiresAt": bs.iso(now)})
            store.create({**base, "createdBy": "anonymous", "id": f"{SUITE}-v4", "version": 4,
                          "expiresAt": bs.iso(now + datetime.timedelta(days=1))})
            self.assertEqual([item["version"] for item in store.versions(now)], [2])
            self.assertNotIn(CREATOR, "".join(path.read_text(encoding="utf-8") for path in stored_files(folder)))

    def test_cosmos_store_keeps_suites_in_one_lab_partition_and_counters_out_of_its_queries(self):
        container = FakeContainer()
        store = bs.CosmosSuites(Mock(container=container))
        now = bs.utc_now()
        until = now + datetime.timedelta(days=1)
        cases = [suites.make_case("Hi?")]
        self.assertEqual(store.reserve(SUITE, bs.person_key(CREATOR), 0, now, until), (1, 0))
        document = {"id": f"{SUITE}-v1", "createdBy": bs.person_key(CREATOR), "suiteId": SUITE, "name": "Support",
                    "version": 1, "fingerprint": suites.fingerprint(cases), "cases": cases, "expiresAt": bs.iso(until)}
        store.create(document)
        self.assertEqual(set(container.items), {(bs.PARTITION, f"{SUITE}-v1"),
                                                (bs.COUNTER_PARTITION, f"{SUITE}-counter")})
        self.assertEqual([item["id"] for item in store.versions(now)], [f"{SUITE}-v1"])
        self.assertEqual(container.queried, bs.PARTITION)
        self.assertEqual(container.items[(bs.COUNTER_PARTITION, f"{SUITE}-counter")]["ttl"], -1)
        with self.assertRaises(bs.SuiteConflict):
            store.create(document)
        store.delete(f"{SUITE}-v1")
        store.delete(f"{SUITE}-v1")
        self.assertEqual(store.versions(now), [])
        failing = Mock()
        failing.query_items.side_effect = ServiceRequestError("down")
        failing.read_item.side_effect = ServiceRequestError("down")
        with self.assertRaises(bs.SuitesUnavailable):
            bs.CosmosSuites(Mock(container=failing)).versions(now)
        with self.assertRaises(bs.SuitesUnavailable):
            bs.CosmosSuites(Mock(container=failing)).reserve(SUITE, bs.person_key(CREATOR), 0, now, until)

    def test_cosmos_counter_never_moves_backwards_when_a_stale_writer_is_interleaved(self):
        container = FakeContainer()
        store = bs.CosmosSuites(Mock(container=container))
        creator, now = bs.person_key(CREATOR), bs.utc_now()
        until = now + datetime.timedelta(days=1)
        self.assertEqual(store.reserve(SUITE, creator, 0, now, until), (1, 0))
        taken = []
        # This reserve reads lastVersion 1; before it writes, another save takes 2 and 3. Its stale write must fail
        # and retry, taking 4, never writing 2 over the newer 3.
        container.before_write = lambda: taken.extend([store.reserve(SUITE, creator, 0, now, until)[0],
                                                       store.reserve(SUITE, creator, 0, now, until)[0]])
        taken.append(store.reserve(SUITE, creator, 0, now, until)[0])
        self.assertEqual(taken, [2, 3, 4])
        self.assertEqual(container.history, [1, 2, 3, 4])
        # A floor from versions still stored wins over a lower counter.
        self.assertEqual(store.reserve(SUITE, creator, 9, now, until), (10, 0))
        self.assertEqual(container.history, sorted(container.history))
        always_stale = FakeContainer()
        stale_store = bs.CosmosSuites(Mock(container=always_stale))
        stale_store.reserve(SUITE, creator, 0, now, until)
        always_stale.replace_item = Mock(side_effect=CosmosHttpResponseError(status_code=412, message="stale"))
        with self.assertRaises(bs.SuiteConflict):
            stale_store.reserve(SUITE, creator, 0, now, until)
        self.assertEqual(always_stale.replace_item.call_count, bs.COUNTER_ATTEMPTS)

    def test_cosmos_first_saves_by_two_people_at_once_leave_one_owner(self):
        container = FakeContainer()
        store = bs.CosmosSuites(Mock(container=container))
        creator, colleague, now = bs.person_key(CREATOR), bs.person_key(COLLEAGUE), bs.utc_now()
        until = now + datetime.timedelta(days=1)
        # The colleague read "no counter" too, but the creator's create lands first: the retry sees the owner.
        container.before_write = lambda: store.reserve(SUITE, creator, 0, now, until)
        with self.assertRaises(bs.SuiteNotYours):
            store.reserve(SUITE, colleague, 0, now, until)
        counter = container.items[(bs.COUNTER_PARTITION, f"{SUITE}-counter")]
        self.assertEqual((counter["createdBy"], counter["lastVersion"]), (creator, 1))
        with self.assertRaises(bs.SuiteNotYours):
            store.reserve(SUITE, colleague, 0, now, until)
        store.release(SUITE, colleague, 1)
        # A delete that removed only up to an older version leaves a newer reservation owned.
        store.release(SUITE, creator, 0)
        self.assertEqual(container.items[(bs.COUNTER_PARTITION, f"{SUITE}-counter")]["createdBy"], creator)
        self.assertEqual(store.release(SUITE, creator, 1), 1)
        self.assertEqual(store.reserve(SUITE, colleague, 0, now, until), (2, 1))
        # Taking over after the owner's versions expire also starts a new generation.
        later = until + datetime.timedelta(seconds=1)
        self.assertEqual(store.reserve(SUITE, creator, 0, later, later + datetime.timedelta(days=1)), (3, 2))


    def test_cosmos_publish_removes_a_version_whose_name_changed_hands_during_the_write(self):
        container = FakeContainer()
        store = bs.CosmosSuites(Mock(container=container))
        creator, now = bs.person_key(CREATOR), bs.utc_now()
        until = now + datetime.timedelta(days=1)
        cases = [suites.make_case("Hi?")]
        version, generation = store.reserve(SUITE, creator, 0, now, until)
        document = {"id": f"{SUITE}-v{version}", "createdBy": creator, "suiteId": SUITE, "name": "Support",
                    "version": version, "generation": generation, "fingerprint": suites.fingerprint(cases),
                    "cases": cases, "expiresAt": bs.iso(until)}
        # The check before the write passes; a delete frees the name before the write lands.
        container.before_write = lambda: store.release(SUITE, creator, version)
        with self.assertRaises(bs.SuiteConflict):
            store.publish(document)
        self.assertEqual(store.versions(now), [])
        with self.assertRaises(bs.SuiteConflict):
            store.publish(document)
        self.assertEqual(store.versions(now), [])


class ApiTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.logged = []
        handler = logging.Handler(logging.DEBUG)
        handler.emit = lambda record: self.logged.append(record.getMessage())
        logging.getLogger("uvicorn.error").addHandler(handler)
        self.addCleanup(logging.getLogger("uvicorn.error").removeHandler, handler)

    def lab_logs(self):
        return "\n".join(self.logged)

    def build(self, *, enabled=True, ttl_days=7, entra_auth=SIGNED_IN, person=CREATOR, store=None):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",), entra_auth=entra_auth,
                            benchmark_suites_enabled=enabled, benchmark_suite_ttl_days=ttl_days)
        self.service = bs.BenchmarkSuites(settings, store or bs.FileSuites(self.folder.name))
        application = FastAPI()

        @application.middleware("http")
        async def request_ids(request, call_next):
            request.state.request_id = "test-request"
            return await call_next(request)

        application.include_router(self.service.router)
        client = AsyncClient(transport=ASGITransport(app=application), base_url="https://testserver", headers=HEADERS)
        self.addAsyncCleanup(client.aclose)
        self.sign_in(client, person)
        return client

    @staticmethod
    def sign_in(client, oid, *, groups=()):
        for name in [name for name in client.headers if name.lower().startswith("x-ms-client-principal")]:
            del client.headers[name]
        if oid is not None:
            client.headers.update(easyauth_headers(oid, groups=groups))

    @staticmethod
    def request(oid):
        """A stand-in request for `find`, carrying only the sign-in headers."""
        headers = [] if oid is None else [(key.lower().encode(), value.encode())
                                          for key, value in easyauth_headers(oid).items()]
        request = Request({"type": "http", "method": "POST", "path": "/api/evaluate/runs", "headers": headers})
        request.state.request_id = "test-request"
        return request

    async def test_requests_need_the_lab_header_and_an_allowed_origin(self):
        client = self.build()
        for headers in ({"X-Workbench-Request": ""}, {"Origin": "https://elsewhere.example"},
                        {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                self.assertEqual((await client.get("/api/benchmark-suites", headers=headers)).status_code, 403)
                response = await client.post("/api/benchmark-suites/preview", headers=headers,
                                             json={"text": "question\nHi?\n"})
                self.assertEqual(response.status_code, 403)

    async def test_preview_stores_nothing_and_saving_is_off_by_default(self):
        client = self.build(enabled=False)
        listed = (await client.get("/api/benchmark-suites")).json()
        self.assertEqual((listed["enabled"], listed["suites"], listed["limits"]["maxCases"]),
                         (False, [], suites.MAX_SUITE_CASES))
        preview = await client.post("/api/benchmark-suites/preview", json={"text": f"question\n{SECRET}\n"})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["caseCount"], 1)
        saved = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nHi?\n"})
        self.assertEqual((saved.status_code, saved.json()["error"]["code"]), (409, "not_enabled"))
        self.assertEqual(stored_files(self.folder.name), [])
        self.assertNotIn(SECRET, self.lab_logs())

    async def test_preview_reports_problems_and_mapping(self):
        client = self.build()
        response = await client.post("/api/benchmark-suites/preview",
                                     json={"text": f"question,expected_point\n{SECRET},a,b\n"})
        body = response.json()
        self.assertEqual((response.status_code, body["error"]["code"]), (400, "invalid_suite"))
        self.assertEqual(body["error"]["problems"][0]["line"], 2)
        self.assertNotIn(SECRET, response.text)
        mapped = await client.post("/api/benchmark-suites/preview", json={"text": "Prompt\nHi?\n"})
        self.assertTrue(mapped.json()["error"]["needsMapping"])
        self.assertEqual(mapped.json()["error"]["columns"], ["Prompt"])
        ok = await client.post("/api/benchmark-suites/preview",
                               json={"text": "Prompt\nHi?\n", "columns": {"question": "Prompt"}})
        self.assertEqual(ok.json()["cases"], [suites.make_case("Hi?")])
        for body in ({"text": 3}, {"text": "q", "format": "xml"}, {"text": "q", "columns": {"question": 1}},
                     {"text": "q", "other": 1}, {}):
            with self.subTest(body=body):
                self.assertEqual((await client.post("/api/benchmark-suites/preview", json=body)).status_code, 400)

    async def test_save_versions_export_and_delete(self):
        client = self.build(ttl_days=7)
        text = f"question,expected_point\n{SECRET},{POINT}\nSecond?,\n"
        first = await client.post("/api/benchmark-suites", json={"name": "  Support   v1 ", "text": text})
        self.assertEqual(first.status_code, 201)
        suite = first.json()["suite"]
        self.assertEqual((suite["name"], suite["version"], suite["caseCount"], suite["expectedPointCount"]),
                         ("Support v1", 1, 2, 1))
        created = datetime.datetime.fromisoformat(suite["createdAt"])
        self.assertEqual(datetime.datetime.fromisoformat(suite["expiresAt"]) - created, datetime.timedelta(days=7))
        same = await client.post("/api/benchmark-suites", json={"name": "support V1", "text": text})
        self.assertEqual((same.status_code, same.json()["created"], same.json()["suite"]["version"]), (200, False, 1))
        changed = await client.post("/api/benchmark-suites", json={
            "name": "Support v1", "format": "jsonl",
            "text": jsonl({"inputs": {"question": SECRET}, "outputs": {"expected_point": "new point"}})})
        self.assertEqual((changed.status_code, changed.json()["suite"]["version"]), (201, 2))
        self.assertEqual(changed.json()["suite"]["versions"], [2, 1])
        self.assertNotEqual(changed.json()["suite"]["fingerprint"], suite["fingerprint"])

        listed = (await client.get("/api/benchmark-suites")).json()["suites"]
        self.assertEqual([(item["id"], item["version"]) for item in listed], [(suite["id"], 2)])
        detail = (await client.get(f"/api/benchmark-suites/{suite['id']}", params={"version": "1"})).json()
        self.assertEqual(detail["cases"][0], suites.make_case(SECRET, POINT))
        exported = await client.get(f"/api/benchmark-suites/{suite['id']}/export",
                                    params={"format": "csv", "version": "1"})
        self.assertEqual(exported.status_code, 200)
        self.assertIn('filename="support-v1-v1.csv"', exported.headers["content-disposition"])
        self.assertEqual(exported.headers["x-suite-fingerprint"], suite["fingerprint"])
        self.assertEqual(suites.parse(exported.text, "csv").fingerprint, suite["fingerprint"])
        exported = await client.get(f"/api/benchmark-suites/{suite['id']}/export")
        self.assertEqual(suites.parse(exported.text, "jsonl").cases, detail["cases"][:0] + [
            suites.make_case(SECRET, "new point")])

        self.assertTrue(listed[0]["canChange"])
        self.assertIsNotNone(await self.service.find(self.request(CREATOR), suite["id"], 1))
        self.assertEqual((await client.delete(f"/api/benchmark-suites/{suite['id']}")).status_code, 204)
        self.assertEqual((await client.get("/api/benchmark-suites")).json()["suites"], [])
        self.assertEqual(saved_versions(self.folder.name), [])
        logs = self.lab_logs()
        for private in (SECRET, POINT, "Support", CREATOR):
            self.assertNotIn(private, logs)
        self.assertIn("workbench_benchmark_suite_saved", logs)

    async def test_suites_are_shared_in_the_lab_and_only_their_creator_changes_them(self):
        client = self.build()
        text = f"question,expected_point\n{SECRET},{POINT}\n"
        suite = (await client.post("/api/benchmark-suites", json={"name": "Support", "text": text})).json()["suite"]
        path = f"/api/benchmark-suites/{suite['id']}"

        self.sign_in(client, COLLEAGUE)
        listed = (await client.get("/api/benchmark-suites")).json()["suites"]
        self.assertEqual([(item["id"], item["canChange"]) for item in listed], [(suite["id"], False)])
        self.assertEqual((await client.get(path)).json()["cases"], [suites.make_case(SECRET, POINT)])
        self.assertEqual((await client.get(path + "/export")).status_code, 200)
        self.assertIsNotNone(await self.service.find(self.request(COLLEAGUE), suite["id"], 1))
        unchanged = await client.post("/api/benchmark-suites", json={"name": "support", "text": text})
        self.assertEqual((unchanged.status_code, unchanged.json()["created"]), (200, False))
        refused = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nOther?\n"})
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (403, "suite_not_yours"))
        refused = await client.delete(path)
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (403, "suite_not_yours"))
        own = await client.post("/api/benchmark-suites", json={"name": "Colleague", "text": "question\nMine?\n"})
        self.assertEqual(own.status_code, 201)

        # Being on the Lab's agent-creator allowlist gives no extra rights over someone else's suite.
        self.sign_in(client, ADMIN, groups=(ADMIN_GROUP,))
        listed = (await client.get("/api/benchmark-suites")).json()["suites"]
        self.assertFalse(any(item["canChange"] for item in listed))
        refused = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nNew?\n"})
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (403, "suite_not_yours"))
        self.assertEqual((await client.delete(path)).status_code, 403)

        self.sign_in(client, CREATOR)
        added = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nNew?\n"})
        self.assertEqual((added.status_code, added.json()["suite"]["version"]), (201, 2))

        self.sign_in(client, CREATOR)
        self.assertTrue((await client.get(path)).json()["canChange"])
        self.assertEqual((await client.delete(path)).status_code, 204)
        self.sign_in(client, COLLEAGUE)
        self.assertEqual((await client.delete(f"/api/benchmark-suites/{own.json()['suite']['id']}")).status_code, 204)
        self.assertEqual((await client.get("/api/benchmark-suites")).json()["suites"], [])
        logs = self.lab_logs()
        for private in (CREATOR, COLLEAGUE, ADMIN, SECRET):
            self.assertNotIn(private, logs)

    async def test_stored_suites_need_a_signed_in_person_and_never_fall_back_to_anonymous(self):
        signed_in = self.build()
        suite = (await signed_in.post("/api/benchmark-suites", json={
            "name": "Support", "text": "question\nHi?\n"})).json()["suite"]
        for entra_auth in (SIGNED_IN, EntraAuthSettings()):
            with self.subTest(entra=entra_auth.enabled):
                client = self.build(entra_auth=entra_auth, person=None)
                path = f"/api/benchmark-suites/{suite['id']}"
                for response in (await client.get("/api/benchmark-suites"), await client.get(path),
                                 await client.get(path + "/export"), await client.delete(path),
                                 await client.post("/api/benchmark-suites", json={
                                     "name": "Other", "text": "question\nHi?\n"})):
                    self.assertEqual((response.status_code, response.json()["error"]["code"]),
                                     (403, "entra_signin_required"))
                with self.assertRaises(bs.SignInRequired):
                    await self.service.find(self.request(None), suite["id"], 1)
                preview = await client.post("/api/benchmark-suites/preview", json={"text": "question\nHi?\n"})
                self.assertEqual(preview.status_code, 200)
        self.assertEqual(len(saved_versions(self.folder.name)), 1)

    async def test_versions_keep_rising_after_delete_and_expiry_so_old_choices_never_run_new_questions(self):
        client = self.build(ttl_days=1)
        first = (await client.post("/api/benchmark-suites", json={
            "name": "Support", "text": "question\nOld question?\n"})).json()["suite"]
        self.assertEqual((first["id"], first["version"]), (SUITE, 1))
        self.assertEqual((await client.delete(f"/api/benchmark-suites/{SUITE}")).status_code, 204)
        # Deleting frees the name, so a colleague can now save it, and gets the next version number.
        self.sign_in(client, COLLEAGUE)
        again = (await client.post("/api/benchmark-suites", json={
            "name": "support", "text": "question\nNew question?\n"})).json()["suite"]
        self.assertEqual((again["id"], again["version"], again["versions"]), (SUITE, 2, [2]))
        self.assertIsNone(await self.service.find(self.request(CREATOR), SUITE, 1))
        self.sign_in(client, CREATOR)
        refused = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nMine?\n"})
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (403, "suite_not_yours"))

        # A save that lands while its creator's delete is running keeps its name: release sees a newer version.
        suite_folder = Path(self.folder.name)
        self.service.store.release(SUITE, bs.person_key(COLLEAGUE), 1)
        self.assertEqual(json.loads((suite_folder / "suites" / "counters" / f"{SUITE}.json").read_text(
            encoding="utf-8"))["createdBy"], bs.person_key(COLLEAGUE))

        # Expiry frees it too.
        later = bs.utc_now() + datetime.timedelta(days=2)
        self.service.clock = lambda: later
        self.assertEqual((await client.get("/api/benchmark-suites")).json()["suites"], [])
        third = (await client.post("/api/benchmark-suites", json={
            "name": "Support", "text": "question\nThird question?\n"})).json()["suite"]
        self.assertEqual(third["version"], 3)
        counters = [path for path in stored_files(self.folder.name) if path.parent.name == "counters"]
        self.assertEqual(len(counters), 1)
        self.assertEqual(json.loads(counters[0].read_text(encoding="utf-8")), {
            "suiteId": SUITE, "lastVersion": 3, "createdBy": bs.person_key(CREATOR), "ownerUntil": third["expiresAt"],
            "generation": 2})

    async def test_two_first_saves_of_one_name_at_once_take_different_versions(self):
        client = self.build()
        self.assertEqual(bs.suite_id_for("Support"), bs.suite_id_for("SUPPORT"))
        first = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nOne?\n"})
        self.assertEqual(first.json()["suite"]["id"], bs.suite_id_for("Support"))
        # The second save read the store before the first one wrote, so it also thinks the name is new.
        with patch.object(bs.FileSuites, "versions", return_value=[]):
            second = await client.post("/api/benchmark-suites", json={"name": "support", "text": "question\nTwo?\n"})
        self.assertEqual((second.status_code, second.json()["suite"]["version"]), (201, 2))
        self.assertEqual(len(saved_versions(self.folder.name)), 2)

    async def test_first_saves_by_two_people_at_once_give_one_suite_one_owner(self):
        client = self.build(person=None)
        # Both saves see an empty store, so only the atomic reservation can tell them apart.
        with patch.object(bs.FileSuites, "versions", return_value=[]):
            responses = await asyncio.gather(*(
                client.post("/api/benchmark-suites", headers=easyauth_headers(oid),
                            json={"name": "Support", "text": f"question\n{oid}?\n"})
                for oid in (CREATOR, COLLEAGUE, CREATOR, COLLEAGUE)))
        codes = sorted(response.status_code for response in responses)
        self.assertEqual(codes, [201, 201, 403, 403])
        winners = {response.json()["suite"]["version"] for response in responses if response.status_code == 201}
        self.assertEqual(winners, {1, 2})
        self.assertTrue(all(response.json()["error"]["code"] == "suite_not_yours"
                            for response in responses if response.status_code == 403))
        owners = {json.loads(path.read_text(encoding="utf-8"))["createdBy"] for path in saved_versions(self.folder.name)}
        self.assertEqual(len(owners), 1)

    async def test_a_delayed_save_from_before_a_delete_never_lands_under_the_next_owner(self):
        for name, make_store in (("files", lambda: bs.FileSuites(self.folder.name)),
                                 ("cosmos", lambda: bs.CosmosSuites(Mock(container=FakeContainer())))):
            with self.subTest(store=name):
                client = self.build(store=make_store())
                store, alice, now = self.service.store, bs.person_key(CREATOR), bs.utc_now()
                until = now + datetime.timedelta(days=1)
                # 1. Alice reserves v1, but writing it is delayed.
                version, generation = store.reserve(SUITE, alice, 0, now, until)
                cases = [suites.make_case("Alice's delayed question?")]
                delayed = {"id": f"{SUITE}-v{version}", "createdBy": alice, "suiteId": SUITE, "name": "Support",
                           "version": version, "generation": generation, "fingerprint": suites.fingerprint(cases),
                           "cases": cases, "createdAt": bs.iso(now), "expiresAt": bs.iso(until), "ttl": 86400}
                # 2. Alice saves v2, then deletes the suite.
                second = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nTwo?\n"})
                self.assertEqual(second.json()["suite"]["version"], 2)
                self.assertEqual((await client.delete(f"/api/benchmark-suites/{SUITE}")).status_code, 204)
                # 3. Bob recreates it as v3.
                self.sign_in(client, COLLEAGUE)
                third = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nBob?\n"})
                self.assertEqual((third.status_code, third.json()["suite"]["version"]), (201, 3))
                # 4. Alice's delayed v1 is refused and leaves nothing.
                with self.assertRaises(bs.SuiteConflict):
                    store.publish(delayed)
                listed = (await client.get("/api/benchmark-suites")).json()["suites"]
                self.assertEqual([(item["version"], item["versions"]) for item in listed], [(3, [3])])
                self.assertEqual([item["version"] for item in store.versions(bs.utc_now())], [3])
                # 5. Bob deletes his suite; only his version was there to remove.
                self.assertEqual((await client.delete(f"/api/benchmark-suites/{SUITE}")).status_code, 204)
                self.assertEqual(store.versions(bs.utc_now()), [])

    async def test_a_stale_version_left_by_a_failed_rollback_is_never_listed_opened_exported_or_run(self):
        container = FakeContainer()
        client = self.build(store=bs.CosmosSuites(Mock(container=container)))
        store, alice, now = self.service.store, bs.person_key(CREATOR), bs.utc_now()
        until = now + datetime.timedelta(days=1)
        version, generation = store.reserve(SUITE, alice, 0, now, until)
        cases = [suites.make_case("Alice's stale question?")]
        stale = {"id": f"{SUITE}-v{version}", "createdBy": alice, "suiteId": SUITE, "name": "Support",
                 "version": version, "generation": generation, "fingerprint": suites.fingerprint(cases),
                 "cases": cases, "createdAt": bs.iso(now), "expiresAt": bs.iso(until), "ttl": 86400}
        # The name is freed after the pre-check but before the write lands, and then the rollback delete fails.
        container.before_write = lambda: store.release(SUITE, alice, version)
        with patch.object(store, "delete", side_effect=bs.SuitesUnavailable), self.assertRaises(bs.SuiteConflict):
            store.publish(stale)
        self.assertEqual([item["id"] for item in store.versions(now)], [stale["id"]])

        path = f"/api/benchmark-suites/{SUITE}"
        self.assertEqual((await client.get("/api/benchmark-suites")).json()["suites"], [])
        self.assertEqual((await client.get(path)).status_code, 404)
        self.assertEqual((await client.get(path, params={"version": str(version)})).status_code, 404)
        self.assertEqual((await client.get(path + "/export")).status_code, 404)
        self.assertIsNone(await self.service.find(self.request(CREATOR), SUITE, version))
        self.assertIsNone(await self.service.find(self.request(CREATOR), SUITE))

        # Bob takes the name; only his version is served, and Alice's stale one stays hidden.
        self.sign_in(client, COLLEAGUE)
        bob = (await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nBob?\n"}))
        self.assertEqual((bob.status_code, bob.json()["suite"]["versions"]), (201, [2]))
        self.assertEqual((await client.get(path, params={"version": str(version)})).status_code, 404)
        self.assertEqual((await self.service.find(self.request(COLLEAGUE), SUITE))["version"], 2)
        self.assertEqual((await client.get(path)).json()["cases"], [suites.make_case("Bob?")])

    async def test_a_version_written_after_the_delete_listed_its_suite_is_swept_by_the_release(self):
        client = self.build()
        store, alice, now = self.service.store, bs.person_key(CREATOR), bs.utc_now()
        until = now + datetime.timedelta(days=1)
        await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nOne?\n"})
        cases = [suites.make_case("Late?")]
        # A save reserved before the delete, writing its version just after the delete listed the suite.
        late = {"id": f"{SUITE}-v9", "createdBy": alice, "suiteId": SUITE, "name": "Support", "version": 9,
                "generation": 0, "fingerprint": suites.fingerprint(cases), "cases": cases,
                "createdAt": bs.iso(now), "expiresAt": bs.iso(until)}
        listed = store.versions

        def list_then_write_late(moment):
            found = listed(moment)
            if not any(item["id"] == late["id"] for item in found):
                store.create(late)
            return found
        with patch.object(store, "versions", side_effect=list_then_write_late):
            self.assertEqual((await client.delete(f"/api/benchmark-suites/{SUITE}")).status_code, 204)
        self.assertEqual(saved_versions(self.folder.name), [])

    async def test_large_version_numbers_open_and_export(self):
        client = self.build()
        self.service.store.write_counter(SUITE, bs.counter_record(SUITE, 12344, None, None))
        saved = (await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nHi?\n"}))
        self.assertEqual(saved.json()["suite"]["version"], 12345)
        path = f"/api/benchmark-suites/{SUITE}"
        self.assertEqual((await client.get(path, params={"version": "12345"})).json()["version"], 12345)
        exported = await client.get(path + "/export", params={"version": "12345"})
        self.assertEqual(exported.status_code, 200)
        self.assertIn('filename="support-v12345.jsonl"', exported.headers["content-disposition"])
        for version in ("0", "1234567", str(bs.MAX_VERSION + 1), "1e3", "-1"):
            with self.subTest(version=version):
                self.assertEqual((await client.get(path, params={"version": version})).status_code, 400)
        self.assertEqual((await client.get(path, params={"version": str(bs.MAX_VERSION)})).status_code, 404)
        self.service.store.write_counter(SUITE, bs.counter_record(SUITE, bs.MAX_VERSION, bs.person_key(CREATOR),
                                                                  None))
        full = await client.post("/api/benchmark-suites", json={"name": "Support", "text": "question\nNew?\n"})
        self.assertEqual((full.status_code, full.json()["error"]["code"]), (409, "suite_full"))

    async def test_bad_requests_and_limits(self):
        client = self.build()
        for body in ({"name": "", "text": "question\nHi?\n"}, {"name": "x" * 81, "text": "question\nHi?\n"},
                     {"name": "Bad\u202ename", "text": "question\nHi?\n"}, {"text": "question\nHi?\n"}):
            with self.subTest(body=body):
                self.assertEqual((await client.post("/api/benchmark-suites", json=body)).status_code, 400)
        for path in ("/api/benchmark-suites/not-a-suite", f"/api/benchmark-suites/{SUITE}"):
            self.assertEqual((await client.get(path)).status_code, 404)
        response = await client.get(f"/api/benchmark-suites/{SUITE}/export", params={"format": "xml"})
        self.assertEqual(response.status_code, 400)
        with patch.object(bs, "MAX_SUITES", 1):
            self.assertEqual((await client.post("/api/benchmark-suites", json={
                "name": "One", "text": "question\nHi?\n"})).status_code, 201)
            refused = await client.post("/api/benchmark-suites", json={"name": "Two", "text": "question\nHi?\n"})
            self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "too_many_suites"))
        with patch.object(bs, "MAX_VERSIONS_PER_SUITE", 2):
            for number in range(3):
                await client.post("/api/benchmark-suites", json={"name": "One", "text": f"question\nQ{number}?\n"})
            listed = (await client.get("/api/benchmark-suites")).json()["suites"][0]
            self.assertEqual(listed["versions"], [4, 3])

    async def test_store_outage_is_a_503(self):
        client = self.build()
        with patch.object(bs.FileSuites, "versions", side_effect=bs.SuitesUnavailable):
            self.assertEqual((await client.get("/api/benchmark-suites")).status_code, 503)
            response = await client.post("/api/benchmark-suites", json={"name": "A", "text": "question\nHi?\n"})
            self.assertEqual(response.status_code, 503)


class SettingsTests(unittest.TestCase):
    def test_ttl_days_and_enablement_from_the_environment(self):
        self.assertEqual(bs.parse_ttl_days(None), bs.DEFAULT_TTL_DAYS)
        self.assertEqual(bs.parse_ttl_days(" 90 "), 90)
        for raw in ("0", "366", "1.5", "soon"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                bs.parse_ttl_days(raw)
        with patch.dict("os.environ", {"WORKBENCH_BENCHMARK_SUITES_ENABLED": "yes"}), self.assertRaises(ValueError):
            Settings.from_env()
        with patch.dict("os.environ", {"WORKBENCH_BENCHMARK_SUITES_ENABLED": "true",
                                       "WORKBENCH_BENCHMARK_SUITE_TTL_DAYS": "14"}):
            settings = Settings.from_env()
        self.assertEqual((settings.benchmark_suites_enabled, settings.benchmark_suite_ttl_days), (True, 14))

    def test_saving_suites_requires_entra_sign_in(self):
        unsigned = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",),
                            benchmark_suites_enabled=True)
        with self.assertRaisesRegex(ValueError, "WORKBENCH_ENTRA_AUTH_ENABLED"):
            unsigned.validate()
        Settings("private", ENDPOINT, ("testserver",), ("https://testserver",), entra_auth=SIGNED_IN,
                 benchmark_suites_enabled=True).validate()


if __name__ == "__main__":
    unittest.main()
