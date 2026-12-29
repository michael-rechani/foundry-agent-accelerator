"""Benchmark suites: test questions a person brings as CSV or JSONL, read, checked, fingerprinted and written back.

One case is `{inputs: {question}, outputs: {expected_point}, metadata: {key: text}}`, the portable JSONL row shape.
CSV uses a `question` column, an optional `expected_point` column and optional `metadata.<key>` columns; a file with
other column names is read once its question column (and, optionally, its expected-point column) is mapped.

The CSV rules match the command-line Quick Check's `--questions-file`: a row with more or fewer fields than the
header is refused rather than repaired, because an unquoted comma would otherwise cut a question short or turn its
end into the expected point. `evaluations/experiments_quick.py` keeps its own reader for now; it can switch to
`parse_csv` here (TODO(#910): wire the CLI's questions file to this parser once that lane lands).

CSV export puts a single quote before any cell that starts with =, +, -, @, tab or carriage return (after any
leading quotes), so a spreadsheet app shows it as text instead of running it as a formula. CSV import removes exactly
that one quote again, so an exported file reads back to the same cases and fingerprint. JSONL is never changed.

An expected point is a case-insensitive literal text check, never a check of meaning. Problems are reported by line
number and never quote the row, so neither an error message nor a log ever carries a question or expected point.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field

MAX_SUITE_CASES = 50
MAX_TEXT_CHARACTERS = 1000
# Large enough for the biggest suite the other limits allow, in either format (about 742 KB as JSONL when every
# character takes 4 bytes in UTF-8), so a file this Lab exports always imports again.
MAX_SUITE_BYTES = 768 * 1024
MAX_METADATA_KEYS = 8
MAX_METADATA_VALUE_CHARACTERS = 200
MAX_NAME_CHARACTERS = 80
MAX_REPORTED_PROBLEMS = 20

CSV, JSONL = "csv", "jsonl"
FORMATS = (CSV, JSONL)
QUESTION, EXPECTED_POINT = "question", "expected_point"
COLUMN_KEYS = frozenset({QUESTION, EXPECTED_POINT})
METADATA_PREFIX = "metadata."
METADATA_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}\Z")
# The same characters the Lab refuses in a typed question: controls (but tab and newline) and bidi overrides.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
QUOTE_HINT = ("Put a field that contains a comma in double quotes, and give every row the same columns "
              "(leave expected_point empty if it has none).")
# An expected point is words the answer must contain, matched literally. These spot one written as a description of
# a good answer instead ("Offers a refund and asks for a photo"), which a good answer almost never contains word for
# word. Words are matched whole after lowercasing A-Z only, so this and looksLikeAnswerDescription in
# workbench/frontend/src/benchmarks/literal-check.ts agree on every Unicode word. Keep the two in step.
MAX_LITERAL_WORDS = 5
# Verbs that only describe an answer, anywhere in its first three words.
DESCRIBING_VERBS = re.compile(r"(?:describes?|explains?|mentions?|summari[sz]es?|identif(?:y|ies)|apologi[sz]es|acknowledges|recommends|suggests|clarifies|reassures|escalates|informs|advises|confirms|responds|provides|refuses|declines)")
# Verbs that are also everyday nouns ("United States", "list price"): only as the first word.
LEADING_VERBS = re.compile(r"(?:states|lists|includes|offers|asks|tells|says|gives|directs|outlines|should|must)")
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
WORD = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class Problem:
    line: int | None
    message: str

    def as_dict(self):
        return {"line": self.line, "message": self.message}


class SuiteError(ValueError):
    """Why a file can't be read as a suite: row-numbered problems that never quote the file, and its columns."""

    def __init__(self, problems, *, columns=(), needs_mapping=False):
        self.problems = list(problems)
        self.columns = list(columns)
        self.needs_mapping = needs_mapping
        super().__init__(self.problems[0].message if self.problems else "The file can't be read as a suite.")


@dataclass
class Parsed:
    format: str
    cases: list
    columns: list = field(default_factory=list)
    ignored_columns: list = field(default_factory=list)

    @property
    def fingerprint(self):
        return fingerprint(self.cases)


def _guard(value):
    """A CSV cell a spreadsheet app won't run as a formula: one quote in front when it could start one."""
    return "'" + value if value.lstrip("'").startswith(FORMULA_START) else value


def _unguard(value):
    """The inverse of `_guard`: drops the one quote `_guard` adds, and leaves every other cell alone."""
    return value[1:] if value.startswith("'") and value[1:].lstrip("'").startswith(FORMULA_START) else value


def _words(text):
    return [word.translate(ASCII_LOWER) for word in WORD.findall(text or "")]


def starts_by_describing(expected_point):
    """True when an expected point opens with a verb describing the answer ("Offers a refund"): almost certainly a
    description, never words a good answer contains. Drafting drops these; other phrases only get a warning."""
    words = _words(expected_point)
    return len(words) >= 2 and bool(DESCRIBING_VERBS.fullmatch(words[0]) or LEADING_VERBS.fullmatch(words[0]))


def looks_like_description(expected_point):
    """True when an expected point reads as a description of a good answer rather than words from one. Advisory."""
    words = _words(expected_point)
    return len(words) > MAX_LITERAL_WORDS or starts_by_describing(expected_point) or (
        len(words) >= 2 and any(DESCRIBING_VERBS.fullmatch(word) for word in words[:3]))


def make_case(question, expected_point="", metadata=None):
    return {"inputs": {QUESTION: question}, "outputs": {EXPECTED_POINT: expected_point}, "metadata": dict(metadata or {})}


def detect_format(text, filename=""):
    name = (filename or "").lower()
    if name.endswith(".csv"):
        return CSV
    if name.endswith((".jsonl", ".ndjson", ".json")):
        return JSONL
    return JSONL if text.lstrip("\ufeff \t\r\n").startswith("{") else CSV


def _prepare(text, *, check_size=True):
    if not isinstance(text, str):
        raise SuiteError([Problem(None, "Paste or upload the questions as text.")])
    if check_size and len(text.encode("utf-8", "surrogatepass")) > MAX_SUITE_BYTES:
        raise SuiteError([Problem(None, f"The file is larger than {MAX_SUITE_BYTES // 1024} KB. "
                                        f"A suite holds at most {MAX_SUITE_CASES} questions.")])
    text = text.removeprefix("\ufeff")
    if not text.strip():
        raise SuiteError([Problem(None, "The file is empty. Add at least one question.")])
    return text


def _text(value, line, what, problems, *, required=False):
    """`value` trimmed, or None after recording why it can't be used. Never quotes the value."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        problems.append(Problem(line, f"Line {line}: the {what} must be text."))
        return None
    value = value.replace("\r\n", "\n").strip()
    if required and not value:
        problems.append(Problem(line, f"Line {line} has no {what}."))
        return None
    if len(value) > MAX_TEXT_CHARACTERS:
        problems.append(Problem(line, f"Line {line}: the {what} is longer than {MAX_TEXT_CHARACTERS} characters."))
        return None
    if CONTROL.search(value):
        problems.append(Problem(line, f"Line {line}: the {what} contains a control character."))
        return None
    return value


def _metadata(pairs, line, problems):
    found, seen = {}, set()
    for key, value in pairs:
        if not isinstance(key, str) or not METADATA_KEY.fullmatch(key):
            problems.append(Problem(line, f"Line {line}: metadata keys are 1 to 40 letters, digits, '.', '-' or '_', "
                                          "starting with a letter or digit."))
            return None
        # CSV headers are matched without regard to case, so keys that differ only by case could not round-trip.
        if key.casefold() in seen:
            problems.append(Problem(line, f"Line {line}: two metadata keys differ only by letter case."))
            return None
        seen.add(key.casefold())
        if not isinstance(value, str):
            problems.append(Problem(line, f"Line {line}: metadata values must be text."))
            return None
        value = value.strip()
        if len(value) > MAX_METADATA_VALUE_CHARACTERS or CONTROL.search(value):
            problems.append(Problem(line, f"Line {line}: a metadata value is longer than "
                                          f"{MAX_METADATA_VALUE_CHARACTERS} characters or has a control character."))
            return None
        if value:
            found[key] = value
    if len(found) > MAX_METADATA_KEYS:
        problems.append(Problem(line, f"Line {line} has more than {MAX_METADATA_KEYS} metadata values."))
        return None
    return found


def _finish(fmt, rows, problems, columns=(), ignored=()):
    """The parsed suite, or SuiteError with every problem found (up to MAX_REPORTED_PROBLEMS)."""
    seen, spellings = {}, {}
    cases = []
    for line, case in rows:
        # Across the whole suite too: CSV has one column per key, matched without regard to case.
        clash = next((key for key in case["metadata"] if spellings.setdefault(key.casefold(), key) != key), None)
        if clash is not None:
            problems.append(Problem(line, f"Line {line}: a metadata key differs only by letter case from the same key "
                                          "on an earlier line. Spell each key the same way on every line."))
            continue
        key = case["inputs"][QUESTION].casefold()
        if key in seen:
            problems.append(Problem(line, f"Line {line} repeats the question on line {seen[key]}."))
            continue
        seen[key] = line
        cases.append(case)
    if not problems and not cases:
        problems.append(Problem(None, "The file has no questions. Add at least one."))
    if len(cases) > MAX_SUITE_CASES:
        problems.insert(0, Problem(None, f"The file has {len(cases)} questions. A suite holds at most "
                                         f"{MAX_SUITE_CASES}."))
    if problems:
        problems.sort(key=lambda item: (item.line is not None, item.line or 0))
        raise SuiteError(problems[:MAX_REPORTED_PROBLEMS], columns=columns)
    return Parsed(fmt, cases, list(columns), list(ignored))


def parse_csv(text, columns=None):
    """Cases from CSV text. `columns` maps `question` (and optionally `expected_point`) to the file's own headers."""
    text = _prepare(text)
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader, None)
    except csv.Error:
        raise SuiteError([Problem(1, "Line 1 is not a CSV header row. " + QUOTE_HINT)]) from None
    header = [name.strip() for name in header or []]
    if not header or not any(header):
        raise SuiteError([Problem(1, "Line 1 must be a header row, such as question,expected_point.")])
    lowered = [name.lower() for name in header]
    if len(set(lowered)) != len(lowered) or not all(lowered):
        raise SuiteError([Problem(1, "Line 1: every column needs a different, non-empty name.")], columns=header)
    if columns:
        question_column = columns.get(QUESTION)
        point_column = columns.get(EXPECTED_POINT) or None
        if (set(columns) - COLUMN_KEYS or question_column not in header
                or (point_column is not None and (point_column not in header or point_column == question_column))):
            raise SuiteError([Problem(None, "Map the question column, and optionally a different expected-point "
                                            "column, to columns in the file's header.")], columns=header,
                             needs_mapping=True)
        question_index = header.index(question_column)
        point_index = None if point_column is None else header.index(point_column)
    else:
        question_index = lowered.index(QUESTION) if QUESTION in lowered else None
        point_index = lowered.index(EXPECTED_POINT) if EXPECTED_POINT in lowered else None
        unknown = [name for name in lowered if name not in (QUESTION, EXPECTED_POINT)
                   and not name.startswith(METADATA_PREFIX)]
        if question_index is None or unknown:
            raise SuiteError([Problem(1, "Line 1 needs a question column and, optionally, an expected_point column "
                                         "(words the answer must contain) and metadata.<name> columns. Map your columns to use other names.")],
                             columns=header, needs_mapping=True)
    metadata_indexes = [(index, header[index][len(METADATA_PREFIX):]) for index, name in enumerate(lowered)
                        if name.startswith(METADATA_PREFIX) and index not in (question_index, point_index)]
    used = {question_index, point_index, *(index for index, _ in metadata_indexes)}
    ignored = [name for index, name in enumerate(header) if index not in used]
    rows, problems = [], []
    line = reader.line_num
    while len(problems) < MAX_REPORTED_PROBLEMS:
        start = line + 1
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error:
            problems.append(Problem(start, f"Line {start} is not valid CSV. " + QUOTE_HINT))
            break
        line = reader.line_num
        if not row or not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            problems.append(Problem(start, f"Line {start} has {'more' if len(row) > len(header) else 'fewer'} "
                                           "fields than the header. " + QUOTE_HINT))
            continue
        cells = [_unguard(cell.strip()) for cell in row]
        question = _text(cells[question_index], start, "question", problems, required=True)
        point = "" if point_index is None else _text(cells[point_index], start, "expected point", problems)
        metadata = _metadata([(key, cells[index]) for index, key in metadata_indexes], start, problems)
        if question is not None and point is not None and metadata is not None:
            rows.append((start, make_case(question, point, metadata)))
    return _finish(CSV, rows, problems, header, ignored)


def parse_jsonl(text, *, check_size=True):
    """Cases from JSONL text: one `{inputs: {question}, outputs?: {expected_point}, metadata?: {...}}` per line.

    `check_size=False` skips only the upload byte limit, for cases already stored (see `check_cases`)."""
    text = _prepare(text, check_size=check_size)
    rows, problems = [], []
    for line, raw in enumerate(text.split("\n"), 1):
        if len(problems) >= MAX_REPORTED_PROBLEMS:
            break
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
        except ValueError:
            problems.append(Problem(line, f"Line {line} is not a JSON object. Put each case on its own line."))
            continue
        if not isinstance(item, dict) or "inputs" not in item or not set(item) <= {"inputs", "outputs", "metadata"}:
            problems.append(Problem(line, f"Line {line} must be an object with inputs and, optionally, outputs and "
                                          "metadata."))
            continue
        inputs, outputs, metadata = item["inputs"], item.get("outputs") or {}, item.get("metadata") or {}
        if not isinstance(inputs, dict) or set(inputs) != {QUESTION}:
            problems.append(Problem(line, f"Line {line}: inputs must be an object with a question."))
            continue
        if not isinstance(outputs, dict) or not set(outputs) <= {EXPECTED_POINT}:
            problems.append(Problem(line, f"Line {line}: outputs may only have an expected_point."))
            continue
        if not isinstance(metadata, dict):
            problems.append(Problem(line, f"Line {line}: metadata must be an object of text values."))
            continue
        question = _text(inputs[QUESTION], line, "question", problems, required=True)
        point = _text(outputs.get(EXPECTED_POINT), line, "expected point", problems)
        found = _metadata(metadata.items(), line, problems)
        if question is not None and point is not None and found is not None:
            rows.append((line, make_case(question, point, found)))
    return _finish(JSONL, rows, problems)


def parse(text, fmt=None, *, filename="", columns=None):
    fmt = fmt or detect_format(text if isinstance(text, str) else "", filename)
    if fmt not in FORMATS:
        raise SuiteError([Problem(None, "Choose CSV or JSONL.")])
    if fmt == JSONL:
        if columns:
            raise SuiteError([Problem(None, "Column mapping applies to CSV files only.")])
        return parse_jsonl(text)
    return parse_csv(text, columns)


def check_cases(cases):
    """Cases already in the suite shape (for example read back from storage), checked by the same rules.

    The upload byte limit is not applied: it limits the file a person sends, and the same cases written as JSONL can
    be larger than the CSV they came from. Every case, field and metadata limit still applies."""
    if not isinstance(cases, list):
        raise SuiteError([Problem(None, "The suite has no cases.")])
    try:
        text = to_jsonl(cases)
    except (AttributeError, KeyError, TypeError):
        raise SuiteError([Problem(None, "The suite's cases are not in the suite shape.")]) from None
    return parse_jsonl(text, check_size=False).cases if cases else _finish(JSONL, [], [])


def canonical(cases):
    return json.dumps(cases, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(cases):
    """A short, stable hash of a suite's content: the same cases in the same order always give the same value."""
    return hashlib.sha256(canonical(cases).encode("utf-8")).hexdigest()[:16]


def _portable(case):
    row = {"inputs": {QUESTION: case["inputs"][QUESTION]}}
    if case["outputs"].get(EXPECTED_POINT):
        row["outputs"] = {EXPECTED_POINT: case["outputs"][EXPECTED_POINT]}
    if case.get("metadata"):
        row["metadata"] = dict(sorted(case["metadata"].items()))
    return row


def to_jsonl(cases):
    return "".join(json.dumps(_portable(case), ensure_ascii=False) + "\n" for case in cases)


def to_csv(cases):
    keys = sorted({key for case in cases for key in case.get("metadata", {})})
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([QUESTION, EXPECTED_POINT, *(METADATA_PREFIX + key for key in keys)])
    for case in cases:
        writer.writerow([_guard(cell) for cell in (case["inputs"][QUESTION], case["outputs"].get(EXPECTED_POINT, ""),
                                                   *(case.get("metadata", {}).get(key, "") for key in keys))])
    return buffer.getvalue()


def export(cases, fmt):
    return to_csv(cases) if fmt == CSV else to_jsonl(cases)


def quick_check_questions(cases):
    """The suite as the Lab's `[{question, expectedPoint}]` Quick Check questions."""
    return [{"question": case["inputs"][QUESTION], "expectedPoint": case["outputs"].get(EXPECTED_POINT, "")}
            for case in cases]


def clean_name(value):
    """A suite name trimmed, or None when it is empty, too long or has control characters."""
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    if not value or len(value) > MAX_NAME_CHARACTERS or CONTROL.search(value):
        return None
    return value
