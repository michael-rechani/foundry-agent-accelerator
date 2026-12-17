"""Zero-dependency bounded text extraction for chat file attachments.

Supports .txt, .md, .csv, .json, .docx, and .pdf using only the Python standard
library. Never writes uploaded bytes to disk or logs document contents.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import re
import zipfile
import zlib
from email import policy as email_policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024  # 2 MiB raw file cap
MAX_MULTIPART_BODY_BYTES = MAX_DOCUMENT_BYTES + 128 * 1024
MAX_JSON_BODY_BYTES = (MAX_DOCUMENT_BYTES * 4 // 3) + 64 * 1024
MAX_EXTRACTED_CHARS = 24_000

MAX_DOCX_UNCOMPRESSED_BYTES = 12 * 1024 * 1024
MAX_DOCX_DOCUMENT_XML_BYTES = 8 * 1024 * 1024
MAX_DOCX_ENTRIES = 512

MAX_PDF_DECOMPRESSED_TOTAL_BYTES = 16 * 1024 * 1024
MAX_PDF_STREAM_DECOMPRESSED_BYTES = 4 * 1024 * 1024
MAX_PDF_STREAMS = 512

ALLOWED_DOCUMENT_TYPES: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}

_PLAIN_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".csv", ".json"})
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W_P = f"{{{_WORD_NS}}}p"
_W_TBL = f"{{{_WORD_NS}}}tbl"
_W_TR = f"{{{_WORD_NS}}}tr"
_W_TC = f"{{{_WORD_NS}}}tc"
_W_T = f"{{{_WORD_NS}}}t"
_W_TAB = f"{{{_WORD_NS}}}tab"
_W_BR = f"{{{_WORD_NS}}}br"
_W_CR = f"{{{_WORD_NS}}}cr"
_W_BODY = f"{{{_WORD_NS}}}body"

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_PDF_ENCRYPT_RE = re.compile(rb"/Encrypt\b")
_PDF_IMAGE_RE = re.compile(rb"/Subtype\s*/Image\b")
_PDF_FLATE_RE = re.compile(rb"/Filter\s*(?:/FlateDecode\b|\[\s*/FlateDecode\s*\])")
_PDF_ANY_FILTER_RE = re.compile(rb"/Filter\b")
_BFCHAR_BLOCK_RE = re.compile(rb"beginbfchar\s*(.*?)\s*endbfchar", re.DOTALL)
_BFRANGE_BLOCK_RE = re.compile(rb"beginbfrange\s*(.*?)\s*endbfrange", re.DOTALL)
_HEX_TOKEN_RE = re.compile(rb"<([0-9A-Fa-f]+)>")


class DocumentExtractionError(Exception):
    """Structured, safe user-facing extraction error."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def sanitize_filename(raw_name: str | None) -> tuple[str, str]:
    """Return `(safe_filename, lowercase_extension)` or raise DocumentExtractionError."""
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise DocumentExtractionError(400, "missing_filename", "A filename is required.")
    # Strip any Windows or POSIX directory prefixes without touching disk.
    leaf = raw_name.replace("\\", "/").rsplit("/", 1)[-1]
    leaf = _CONTROL_CHAR_RE.sub("", leaf).strip()
    if not leaf or leaf in {".", ".."}:
        raise DocumentExtractionError(400, "invalid_filename", "Invalid filename.")
    if len(leaf) > 160:
        stem = Path(leaf).stem[:140]
        ext_raw = Path(leaf).suffix[:16]
        leaf = f"{stem}{ext_raw}"
    ext = Path(leaf).suffix.lower()
    if ext not in ALLOWED_DOCUMENT_TYPES:
        allowed = ", ".join(sorted(ALLOWED_DOCUMENT_TYPES))
        raise DocumentExtractionError(
            415,
            "unsupported_file_type",
            f"Unsupported file type. Upload one of: {allowed}.",
        )
    return leaf, ext


def parse_multipart_file(content_type: str, body: bytes) -> tuple[str, bytes]:
    """Parse a single uploaded file from a multipart/form-data payload using stdlib only."""
    if "boundary=" not in content_type.lower():
        raise DocumentExtractionError(400, "invalid_multipart", "Invalid multipart upload.")
    envelope = (
        b"Content-Type: "
        + content_type.encode("latin-1", errors="ignore")
        + b"\r\nMIME-Version: 1.0\r\n\r\n"
        + body
    )
    message = BytesParser(policy=email_policy.default).parsebytes(envelope)
    if not message.is_multipart():
        raise DocumentExtractionError(400, "invalid_multipart", "Invalid multipart upload.")

    fallback: tuple[str, bytes] | None = None
    for part in message.iter_parts():
        if part.get_content_disposition() != "form-data":
            continue
        field_name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        payload = part.get_payload(decode=True)
        if not isinstance(payload, (bytes, bytearray)):
            continue
        raw = bytes(payload)
        if field_name == "file" and filename:
            return filename, raw
        if filename and fallback is None:
            fallback = (filename, raw)
    if fallback is not None:
        return fallback
    raise DocumentExtractionError(400, "missing_file", "No file was included in the upload.")


def parse_json_file(body: bytes) -> tuple[str, bytes]:
    """Parse `{\"filename\": \"...\", \"content_base64\": \"...\"}` JSON uploads."""
    try:
        parsed = json.loads(body)
    except (ValueError, UnicodeError) as problem:
        raise DocumentExtractionError(400, "invalid_request", "Invalid JSON upload payload.") from problem
    if not isinstance(parsed, dict):
        raise DocumentExtractionError(400, "invalid_request", "Invalid JSON upload payload.")
    filename = parsed.get("filename")
    encoded = parsed.get("content_base64")
    if not isinstance(filename, str) or not isinstance(encoded, str):
        raise DocumentExtractionError(
            400, "invalid_request", "JSON upload requires string 'filename' and 'content_base64' fields."
        )
    if len(encoded) > (MAX_DOCUMENT_BYTES * 4 // 3) + 1024:
        raise DocumentExtractionError(
            413, "file_too_large", "File exceeds the 2 MB upload limit."
        )
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as problem:
        raise DocumentExtractionError(400, "invalid_base64", "Invalid base64 file content.") from problem
    return filename, raw


def _normalize_text(text: str) -> str:
    cleaned = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_CHAR_RE.sub("", cleaned)
    lines = [line.rstrip() for line in cleaned.split("\n")]
    joined = "\n".join(lines).strip()
    return _BLANK_LINES_RE.sub("\n\n", joined)


def _truncate_text(text: str, max_chars: int = MAX_EXTRACTED_CHARS) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    sliced = text[:max_chars]
    # Prefer cutting on a newline or space near the end so words aren't sheared mid-token.
    boundary = max(sliced.rfind("\n"), sliced.rfind(" "))
    if boundary >= max_chars - 200:
        sliced = sliced[:boundary]
    return sliced.rstrip(), True


def _extract_plain_text(raw: bytes) -> str:
    if b"\x00" in raw:
        raise DocumentExtractionError(
            422,
            "binary_file",
            "This file appears to contain binary data rather than plain text.",
        )
    decoded = raw.decode("utf-8", errors="replace")
    return _normalize_text(decoded)


def _docx_paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == _W_T and node.text:
            parts.append(node.text)
        elif node.tag == _W_TAB:
            parts.append("\t")
        elif node.tag in (_W_BR, _W_CR):
            parts.append("\n")
    return "".join(parts).strip()


def _docx_table_lines(table: ElementTree.Element) -> list[str]:
    rows: list[str] = []
    for row in table.findall(_W_TR):
        cells: list[str] = []
        for cell in row.findall(_W_TC):
            cell_lines = [
                text for paragraph in cell.findall(_W_P) if (text := _docx_paragraph_text(paragraph))
            ]
            cells.append(" ".join(cell_lines))
        if any(cells):
            rows.append(" | ".join(cells))
    return rows


def _extract_docx(raw: bytes) -> str:
    if not raw.startswith(b"PK"):
        raise DocumentExtractionError(
            422,
            "invalid_docx",
            "This file is not a valid .docx archive.",
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as problem:
        raise DocumentExtractionError(
            422,
            "invalid_docx",
            "This file is not a valid .docx archive.",
        ) from problem

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            raise DocumentExtractionError(
                422,
                "invalid_docx",
                "This .docx archive contains too many entries to process safely.",
            )
        declared_total = sum(max(0, info.file_size) for info in infos)
        if declared_total > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise DocumentExtractionError(
                422,
                "document_too_large",
                "This .docx archive expands beyond the safe size limit.",
            )
        if "word/document.xml" not in archive.namelist():
            raise DocumentExtractionError(
                422,
                "invalid_docx",
                "This .docx file does not contain readable document XML (word/document.xml).",
            )
        with archive.open("word/document.xml") as handle:
            xml_bytes = handle.read(MAX_DOCX_DOCUMENT_XML_BYTES + 1)
        if len(xml_bytes) > MAX_DOCX_DOCUMENT_XML_BYTES:
            raise DocumentExtractionError(
                422,
                "document_too_large",
                "This .docx document body exceeds the safe extraction size limit.",
            )

    upper_xml = xml_bytes.upper()
    if b"<!DOCTYPE" in upper_xml or b"<!ENTITY" in upper_xml:
        raise DocumentExtractionError(
            422,
            "invalid_docx",
            "This .docx document contains unsupported XML declarations.",
        )
    try:
        # DOCTYPE/ENTITY declarations are rejected above, size is bounded, and
        # stdlib ElementTree does not expand external entities (zero new deps).
        root = ElementTree.fromstring(xml_bytes)  # noqa: S314
    except ElementTree.ParseError as problem:
        raise DocumentExtractionError(
            422,
            "invalid_docx",
            "Could not parse the XML structure inside this .docx file.",
        ) from problem

    body = root.find(_W_BODY)
    container = body if body is not None else root
    blocks: list[str] = []
    for child in container:
        if child.tag == _W_P:
            line = _docx_paragraph_text(child)
            if line:
                blocks.append(line)
        elif child.tag == _W_TBL:
            table_lines = _docx_table_lines(child)
            if table_lines:
                blocks.append("\n".join(table_lines))
    return _normalize_text("\n\n".join(blocks))


def _decode_pdf_unicode_hex(hex_bytes: bytes) -> str:
    raw = bytes.fromhex(hex_bytes.decode("ascii"))
    if len(raw) >= 2 and len(raw) % 2 == 0:
        return raw.decode("utf-16-be", errors="replace")
    return raw.decode("latin-1", errors="replace")


def _parse_tounicode_cmap(data: bytes) -> dict[bytes, str]:
    if b"begincmap" not in data or (b"beginbfchar" not in data and b"beginbfrange" not in data):
        return {}
    mapping: dict[bytes, str] = {}
    for block in _BFCHAR_BLOCK_RE.findall(data):
        tokens = _HEX_TOKEN_RE.findall(block)
        for index in range(0, len(tokens) - 1, 2):
            try:
                src = bytes.fromhex(tokens[index].decode("ascii"))
                dst = _decode_pdf_unicode_hex(tokens[index + 1])
                mapping[src] = dst
            except ValueError:
                continue
    for block in _BFRANGE_BLOCK_RE.findall(data):
        for line in block.splitlines():
            line = line.strip()
            if not line:
                continue
            tokens = _HEX_TOKEN_RE.findall(line)
            if len(tokens) < 3:
                continue
            try:
                start_bytes = bytes.fromhex(tokens[0].decode("ascii"))
                end_bytes = bytes.fromhex(tokens[1].decode("ascii"))
                width = len(start_bytes)
                start_int = int.from_bytes(start_bytes, "big")
                end_int = int.from_bytes(end_bytes, "big")
                if end_int < start_int or (end_int - start_int) > 512:
                    continue
                if b"[" in line:
                    for offset, dst_hex in enumerate(tokens[2:]):
                        code_int = start_int + offset
                        if code_int > end_int:
                            break
                        mapping[code_int.to_bytes(width, "big")] = _decode_pdf_unicode_hex(dst_hex)
                else:
                    dst_base = int.from_bytes(bytes.fromhex(tokens[2].decode("ascii")), "big")
                    dst_width = max(2, len(tokens[2]) // 2)
                    for offset in range(end_int - start_int + 1):
                        code_int = start_int + offset
                        dst_bytes = (dst_base + offset).to_bytes(dst_width, "big")
                        mapping[code_int.to_bytes(width, "big")] = dst_bytes.decode(
                            "utf-16-be", errors="replace"
                        )
            except (ValueError, OverflowError):
                continue
    return mapping


def _decode_pdf_bytes_with_cmap(raw: bytes, cmap: dict[bytes, str]) -> str:
    if raw.startswith(b"\xfe\xff") and len(raw) % 2 == 0:
        return raw[2:].decode("utf-16-be", errors="replace")
    if cmap:
        out: list[str] = []
        pos = 0
        matched = False
        length = len(raw)
        while pos < length:
            if pos + 2 <= length and raw[pos : pos + 2] in cmap:
                out.append(cmap[raw[pos : pos + 2]])
                pos += 2
                matched = True
            elif raw[pos : pos + 1] in cmap:
                out.append(cmap[raw[pos : pos + 1]])
                pos += 1
                matched = True
            else:
                out.append(chr(raw[pos]))
                pos += 1
        if matched:
            return "".join(out)
    # Heuristic for UTF-16BE without BOM (common in PDF hex strings for ASCII text).
    if len(raw) >= 4 and len(raw) % 2 == 0 and all(raw[i] == 0 for i in range(0, min(len(raw), 16), 2)):
        return raw.decode("utf-16-be", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _read_pdf_literal_string(data: bytes, start: int) -> tuple[bytes, int]:
    """Read a PDF literal string starting at `data[start] == ord('(')`."""
    out = bytearray()
    depth = 1
    index = start + 1
    length = len(data)
    while index < length and depth > 0:
        ch = data[index]
        if ch == 0x5C:  # backslash escape
            index += 1
            if index >= length:
                break
            esc = data[index]
            if esc == ord("n"):
                out.append(0x0A)
            elif esc == ord("r"):
                out.append(0x0D)
            elif esc == ord("t"):
                out.append(0x09)
            elif esc == ord("b"):
                out.append(0x08)
            elif esc == ord("f"):
                out.append(0x0C)
            elif esc in (ord("\\"), ord("("), ord(")")):
                out.append(esc)
            elif esc in (0x0A, 0x0D):
                if esc == 0x0D and index + 1 < length and data[index + 1] == 0x0A:
                    index += 1
            elif 0x30 <= esc <= 0x37:
                oct_digits = bytes([esc])
                for _ in range(2):
                    if index + 1 < length and 0x30 <= data[index + 1] <= 0x37:
                        index += 1
                        oct_digits += bytes([data[index]])
                    else:
                        break
                out.append(int(oct_digits, 8) & 0xFF)
            else:
                out.append(esc)
            index += 1
        elif ch == 0x28:  # '('
            depth += 1
            out.append(ch)
            index += 1
        elif ch == 0x29:  # ')'
            depth -= 1
            if depth > 0:
                out.append(ch)
            index += 1
        else:
            out.append(ch)
            index += 1
    return bytes(out), index


def _read_pdf_hex_string(data: bytes, start: int) -> tuple[bytes, int]:
    """Read a PDF hex string `<...>` starting at `start`."""
    end = data.find(b">", start + 1)
    if end == -1:
        return b"", len(data)
    hex_chars = re.sub(rb"\s+", b"", data[start + 1 : end])
    if len(hex_chars) % 2 == 1:
        hex_chars += b"0"
    try:
        decoded = bytes.fromhex(hex_chars.decode("ascii"))
    except ValueError:
        decoded = b""
    return decoded, end + 1


def _extract_pdf_text_from_stream(stream_data: bytes, cmap: dict[bytes, str]) -> str:
    """Parse PDF BT...ET content-stream text operators without third-party libs."""
    if b"BT" not in stream_data:
        return ""
    fragments: list[str] = []
    pos = 0
    length = len(stream_data)
    in_text = False
    operand_stack: list[tuple[str, Any]] = []

    while pos < length:
        ch = stream_data[pos]
        # Skip whitespace
        if ch in (0x00, 0x09, 0x0A, 0x0C, 0x0D, 0x20):
            pos += 1
            continue
        # Skip comments
        if ch == 0x25:  # '%'
            nl = stream_data.find(b"\n", pos)
            pos = length if nl == -1 else nl + 1
            continue
        # Literal string
        if ch == 0x28:  # '('
            raw_str, pos = _read_pdf_literal_string(stream_data, pos)
            if in_text:
                operand_stack.append(("str", raw_str))
            continue
        # Hex string vs dict '<<'
        if ch == 0x3C:  # '<'
            if pos + 1 < length and stream_data[pos + 1] == 0x3C:
                pos += 2
                continue
            raw_hex, pos = _read_pdf_hex_string(stream_data, pos)
            if in_text:
                operand_stack.append(("str", raw_hex))
            continue
        if ch == 0x3E:  # '>'
            pos += 2 if pos + 1 < length and stream_data[pos + 1] == 0x3E else 1
            continue
        # Array '[' ... ']' (for TJ operator)
        if ch == 0x5B:  # '['
            pos += 1
            array_items: list[tuple[str, Any]] = []
            while pos < length:
                c2 = stream_data[pos]
                if c2 in (0x00, 0x09, 0x0A, 0x0C, 0x0D, 0x20):
                    pos += 1
                elif c2 == 0x5D:  # ']'
                    pos += 1
                    break
                elif c2 == 0x28:
                    raw_s, pos = _read_pdf_literal_string(stream_data, pos)
                    array_items.append(("str", raw_s))
                elif c2 == 0x3C:
                    raw_h, pos = _read_pdf_hex_string(stream_data, pos)
                    array_items.append(("str", raw_h))
                else:
                    num_start = pos
                    while pos < length and stream_data[pos] not in (
                        0x00, 0x09, 0x0A, 0x0C, 0x0D, 0x20, 0x28, 0x3C, 0x5D
                    ):
                        pos += 1
                    token = stream_data[num_start:pos]
                    try:
                        array_items.append(("num", float(token)))
                    except ValueError:
                        pass
            if in_text:
                operand_stack.append(("arr", array_items))
            continue
        if ch == 0x5D:  # ']'
            pos += 1
            continue
        # Name '/Foo'
        if ch == 0x2F:  # '/'
            pos += 1
            while pos < length and stream_data[pos] not in (
                0x00, 0x09, 0x0A, 0x0C, 0x0D, 0x20, 0x28, 0x29, 0x3C, 0x3E, 0x5B, 0x5D, 0x2F, 0x25
            ):
                pos += 1
            continue

        # Token: number or operator
        tok_start = pos
        while pos < length and stream_data[pos] not in (
            0x00, 0x09, 0x0A, 0x0C, 0x0D, 0x20, 0x28, 0x29, 0x3C, 0x3E, 0x5B, 0x5D, 0x2F, 0x25
        ):
            pos += 1
        token = stream_data[tok_start:pos]
        if token == b"BT":
            in_text = True
            operand_stack.clear()
        elif token == b"ET":
            in_text = False
            operand_stack.clear()
            if fragments and not fragments[-1].endswith("\n"):
                fragments.append("\n")
        elif not in_text:
            continue
        elif token in (b"Tj", b"'", b'"'):
            if token in (b"'", b'"') and fragments and not fragments[-1].endswith("\n"):
                fragments.append("\n")
            for kind, val in reversed(operand_stack):
                if kind == "str":
                    fragments.append(_decode_pdf_bytes_with_cmap(val, cmap))
                    break
            operand_stack.clear()
        elif token == b"TJ":
            for kind, val in reversed(operand_stack):
                if kind == "arr":
                    pieces: list[str] = []
                    for item_kind, item_val in val:
                        if item_kind == "str":
                            pieces.append(_decode_pdf_bytes_with_cmap(item_val, cmap))
                        elif item_kind == "num" and item_val <= -140:
                            pieces.append(" ")
                    fragments.append("".join(pieces))
                    break
            operand_stack.clear()
        elif token in (b"T*", b"Td", b"TD", b"Tm"):
            # Treat explicit line breaks or vertical shifts as line separators.
            if token == b"T*":
                if fragments and not fragments[-1].endswith("\n"):
                    fragments.append("\n")
            else:
                nums = [val for kind, val in operand_stack if kind == "num"]
                ty = nums[-1] if nums else 0.0
                if abs(ty) > 0.5 and fragments and not fragments[-1].endswith("\n"):
                    fragments.append("\n")
                elif fragments and not fragments[-1].endswith((" ", "\n")):
                    fragments.append(" ")
            operand_stack.clear()
        else:
            try:
                operand_stack.append(("num", float(token)))
            except ValueError:
                operand_stack.clear()

    return "".join(fragments)


def _decompress_pdf_stream(raw_stream: bytes, remaining_budget: int) -> bytes:
    limit = min(MAX_PDF_STREAM_DECOMPRESSED_BYTES, remaining_budget)
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        decompressor = zlib.decompressobj(wbits)
        try:
            out = decompressor.decompress(raw_stream, limit + 1)
            if len(out) <= limit:
                tail = decompressor.flush(limit + 1 - len(out))
                out += tail
        except zlib.error:
            continue
        if len(out) > limit:
            raise DocumentExtractionError(
                422,
                "document_too_large",
                "This PDF stream expands beyond the safe extraction limit.",
            )
        return out
    return b""


def _extract_pdf(raw: bytes) -> str:
    if b"%PDF-" not in raw[:1024]:
        raise DocumentExtractionError(
            422,
            "invalid_pdf",
            "This file does not appear to be a valid PDF document.",
        )
    if _PDF_ENCRYPT_RE.search(raw):
        raise DocumentExtractionError(
            422,
            "encrypted_pdf",
            "This PDF is encrypted or password-protected. Please upload an unencrypted text-based PDF, a .docx file, or paste the text directly.",
        )

    decoded_streams: list[bytes] = []
    merged_cmap: dict[bytes, str] = {}
    total_decompressed = 0
    cursor = 0
    stream_count = 0
    raw_len = len(raw)

    while cursor < raw_len and stream_count < MAX_PDF_STREAMS:
        stream_idx = raw.find(b"stream", cursor)
        if stream_idx == -1:
            break
        # Verify keyword boundary before 'stream' and newline immediately after.
        if stream_idx > 0 and raw[stream_idx - 1] not in (0x0A, 0x0D, 0x20, 0x09, 0x3E):
            cursor = stream_idx + 6
            continue
        data_start = stream_idx + 6
        if data_start < raw_len and raw[data_start : data_start + 2] == b"\r\n":
            data_start += 2
        elif data_start < raw_len and raw[data_start : data_start + 1] in (b"\n", b"\r"):
            data_start += 1
        else:
            cursor = stream_idx + 6
            continue

        end_idx = raw.find(b"endstream", data_start)
        if end_idx == -1:
            break
        cursor = end_idx + 9
        stream_count += 1

        # Inspect nearest enclosing dictionary preceding `stream` (bounded window).
        dict_window_start = max(0, stream_idx - 2048)
        dict_slice = raw[dict_window_start:stream_idx]
        dict_open = dict_slice.rfind(b"<<")
        dict_bytes = dict_slice[dict_open:] if dict_open != -1 else dict_slice
        if _PDF_IMAGE_RE.search(dict_bytes):
            continue

        payload = raw[data_start:end_idx]
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        elif payload.endswith((b"\n", b"\r")):
            payload = payload[:-1]

        if _PDF_FLATE_RE.search(dict_bytes):
            remaining = MAX_PDF_DECOMPRESSED_TOTAL_BYTES - total_decompressed
            if remaining <= 0:
                raise DocumentExtractionError(
                    422,
                    "document_too_large",
                    "This PDF expands beyond the safe extraction limit.",
                )
            stream_bytes = _decompress_pdf_stream(payload, remaining)
            total_decompressed += len(stream_bytes)
        elif _PDF_ANY_FILTER_RE.search(dict_bytes):
            # Non-Flate filters (e.g., DCTDecode JPEG, CCITTFax) are non-text streams.
            continue
        else:
            if len(payload) > MAX_PDF_STREAM_DECOMPRESSED_BYTES:
                continue
            stream_bytes = payload

        if not stream_bytes:
            continue
        if b"begincmap" in stream_bytes:
            merged_cmap.update(_parse_tounicode_cmap(stream_bytes))
        elif b"BT" in stream_bytes:
            decoded_streams.append(stream_bytes)

    parts = [
        extracted
        for stream_bytes in decoded_streams
        if (extracted := _extract_pdf_text_from_stream(stream_bytes, merged_cmap).strip())
    ]
    text = _normalize_text("\n\n".join(parts))
    # Guard against binary gibberish when a PDF uses custom unmapped font encodings.
    if not text or not any(ch.isalnum() for ch in text):
        raise DocumentExtractionError(
            422,
            "no_extractable_text",
            "No readable text could be extracted from this PDF (it may be scanned, image-only, or use an unsupported font encoding). Try a text-based PDF, a .docx file, or paste the text directly.",
        )
    return text


def extract_document_text(
    filename: str,
    raw: bytes,
    *,
    max_bytes: int = MAX_DOCUMENT_BYTES,
    max_chars: int = MAX_EXTRACTED_CHARS,
) -> dict[str, Any]:
    """Validate and extract bounded plain text from an uploaded document in memory."""
    safe_name, ext = sanitize_filename(filename)
    if not raw:
        raise DocumentExtractionError(422, "empty_document", "The uploaded file is empty.")
    if len(raw) > max_bytes:
        raise DocumentExtractionError(
            413,
            "file_too_large",
            f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit.",
        )

    if ext in _PLAIN_TEXT_EXTENSIONS:
        text = _extract_plain_text(raw)
    elif ext == ".docx":
        text = _extract_docx(raw)
    elif ext == ".pdf":
        text = _extract_pdf(raw)
    else:  # pragma: no cover - guarded by sanitize_filename
        raise DocumentExtractionError(415, "unsupported_file_type", "Unsupported file type.")

    if not text:
        raise DocumentExtractionError(
            422,
            "empty_document",
            "No readable text was found in this file.",
        )

    text, truncated = _truncate_text(text, max_chars=max_chars)
    return {
        "filename": safe_name,
        "media_type": ALLOWED_DOCUMENT_TYPES[ext],
        "chars": len(text),
        "truncated": truncated,
        "text": text,
    }
