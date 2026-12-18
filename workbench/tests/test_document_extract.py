"""Unit tests for stdlib-only document extraction and POST /api/extract-document."""

import base64
import io
import unittest
import zipfile
import zlib

from fastapi.testclient import TestClient

from app import create_app
from document_extract import (
    MAX_DOCUMENT_BYTES,
    MAX_EXTRACTED_CHARS,
    DocumentExtractionError,
    extract_document_text,
)


def _make_docx(document_xml: str, extra_entries: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
        for name, data in (extra_entries or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_pdf(streams: list[tuple[bytes, bytes]], *, extra_header: bytes = b"") -> bytes:
    """Build a minimal valid PDF containing the provided `(dict_bytes, stream_bytes)` entries."""
    chunks = [b"%PDF-1.4\n", extra_header]
    for idx, (dict_bytes, stream_bytes) in enumerate(streams, start=1):
        chunks.append(f"{idx} 0 obj\n".encode("ascii"))
        chunks.append(dict_bytes)
        chunks.append(b"\nstream\n")
        chunks.append(stream_bytes)
        chunks.append(b"\nendstream\nendobj\n")
    chunks.append(b"%%EOF\n")
    return b"".join(chunks)


class DocumentExtractUnitTests(unittest.TestCase):
    def test_plain_text_formats(self):
        cases = [
            ("notes.txt", b"\xef\xbb\xbfLine one\r\nLine two\r\n", "text/plain"),
            ("brief.md", b"# Heading\n\n- Bullet one\n", "text/markdown"),
            ("orders.csv", b"sku,qty\nVALVE-42,10\n", "text/csv"),
            ("payload.json", b'{"invoice": "INV-99", "total": 420.5}\n', "application/json"),
        ]
        for filename, raw, expected_type in cases:
            result = extract_document_text(filename, raw)
            self.assertEqual(result["filename"], filename)
            self.assertEqual(result["media_type"], expected_type)
            self.assertFalse(result["truncated"])
            self.assertEqual(result["chars"], len(result["text"]))
            self.assertTrue(len(result["text"]) > 0)

    def test_rejects_binary_null_bytes_in_plain_text(self):
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("corrupt.txt", b"hello\x00world")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.code, "binary_file")

    def test_extracts_docx_paragraphs_and_tables(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>"
            "<w:p><w:r><w:t>Vendor Contract Summary</w:t></w:r></w:p>"
            "<w:tbl>"
            "<w:tr>"
            "<w:tc><w:p><w:r><w:t>Clause</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>Cap</w:t></w:r></w:p></w:tc>"
            "</w:tr>"
            "<w:tr>"
            "<w:tc><w:p><w:r><w:t>Travel</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>$2,500</w:t></w:r></w:p></w:tc>"
            "</w:tr>"
            "</w:tbl>"
            "<w:p><w:r><w:t>Approved</w:t><w:br/><w:t>Finance Ops</w:t></w:r></w:p>"
            "</w:body>"
            "</w:document>"
        )
        result = extract_document_text("contract.docx", _make_docx(xml))
        self.assertEqual(result["filename"], "contract.docx")
        self.assertIn("Vendor Contract Summary", result["text"])
        self.assertIn("Clause | Cap", result["text"])
        self.assertIn("Travel | $2,500", result["text"])
        self.assertIn("Approved\nFinance Ops", result["text"])

    def test_docx_zip_bomb_rejected(self):
        # 13 MiB of zeros compresses down to a few kilobytes, triggering the uncompressed cap.
        bomb = _make_docx(
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>ok</w:t></w:r></w:p></w:body></w:document>',
            extra_entries={"word/media/huge.bin": b"\x00" * (13 * 1024 * 1024)},
        )
        self.assertLess(len(bomb), MAX_DOCUMENT_BYTES)
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("bomb.docx", bomb)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.code, "document_too_large")

    def test_docx_rejects_doctype_declaration(self):
        xxe = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY xxe "bad">]>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>'
        )
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("xxe.docx", _make_docx(xxe))
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.code, "invalid_docx")

    def test_extracts_uncompressed_and_flatedecode_pdf(self):
        stream1 = b"BT /F1 12 Tf 72 720 Td (Invoice #8841 \\(Final\\)) Tj T* [(Total) -200 ($4,820.00)] TJ ET"
        stream2_plain = b"BT /F1 12 Tf 72 680 Td <4E6574203330207465726D73> Tj ET"
        stream2_zipped = zlib.compress(stream2_plain)
        pdf_bytes = _make_pdf([
            (f"<< /Length {len(stream1)} >>".encode("ascii"), stream1),
            (f"<< /Filter /FlateDecode /Length {len(stream2_zipped)} >>".encode("ascii"), stream2_zipped),
        ])
        result = extract_document_text("invoice.pdf", pdf_bytes)
        self.assertEqual(result["filename"], "invoice.pdf")
        self.assertEqual(result["media_type"], "application/pdf")
        self.assertIn("Invoice #8841 (Final)", result["text"])
        self.assertIn("Total $4,820.00", result["text"])
        self.assertIn("Net 30 terms", result["text"])

    def test_extracts_pdf_with_tounicode_cmap(self):
        cmap = (
            b"/CIDInit /ProcSet findresource begin\n"
            b"begincmap\n"
            b"2 beginbfchar\n"
            b"<0001> <004F>\n"
            b"<0002> <004B>\n"
            b"endbfchar\n"
            b"endcmap\n"
        )
        content = b"BT <00010002> Tj ET"
        pdf_bytes = _make_pdf([
            (b"<< /Filter /FlateDecode >>", zlib.compress(cmap)),
            (b"<< /Filter /FlateDecode >>", zlib.compress(content)),
        ])
        result = extract_document_text("mapped.pdf", pdf_bytes)
        self.assertEqual(result["text"], "OK")

    def test_encrypted_pdf_returns_polite_422(self):
        pdf_bytes = _make_pdf(
            [(b"<< /Length 5 >>", b"hello")],
            extra_header=b"9 0 obj\n<< /Encrypt 10 0 R >>\nendobj\n",
        )
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("locked.pdf", pdf_bytes)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.code, "encrypted_pdf")
        self.assertIn("encrypted", ctx.exception.message.lower())

    def test_scanned_image_only_pdf_returns_polite_422(self):
        pdf_bytes = _make_pdf([
            (b"<< /Type /XObject /Subtype /Image /Filter /DCTDecode /Length 4 >>", b"\xff\xd8\xff\xd9"),
        ])
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("scan.pdf", pdf_bytes)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.code, "no_extractable_text")
        self.assertIn("scanned", ctx.exception.message.lower())

    def test_truncates_large_extracted_text_cleanly(self):
        big_text = ("policy clause details " * 2000).encode("utf-8")
        result = extract_document_text("long.txt", big_text)
        self.assertTrue(result["truncated"])
        self.assertLessEqual(result["chars"], MAX_EXTRACTED_CHARS)
        self.assertEqual(result["chars"], len(result["text"]))

    def test_rejects_oversized_raw_file(self):
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("huge.txt", b"a" * (MAX_DOCUMENT_BYTES + 1))
        self.assertEqual(ctx.exception.status_code, 413)
        self.assertEqual(ctx.exception.code, "file_too_large")

    def test_rejects_unsupported_extension_and_sanitizes_path(self):
        with self.assertRaises(DocumentExtractionError) as ctx:
            extract_document_text("malware.exe", b"MZ")
        self.assertEqual(ctx.exception.status_code, 415)
        self.assertEqual(ctx.exception.code, "unsupported_file_type")

        result = extract_document_text("..\\..\\folder\\report.txt", b"clean content")
        self.assertEqual(result["filename"], "report.txt")


class ExtractDocumentEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(create_app(), base_url="http://localhost")
        self.headers = {"X-Workbench-Request": "1"}

    def test_requires_workbench_csrf_header(self):
        resp = self.client.post(
            "/api/extract-document",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"], "request_not_allowed")

    def test_multipart_docx_upload(self):
        docx = _make_docx(
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Multipart upload verified.</w:t></w:r></w:p></w:body>"
            "</w:document>"
        )
        resp = self.client.post(
            "/api/extract-document",
            headers=self.headers,
            files={
                "file": (
                    "memo.docx",
                    docx,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["filename"], "memo.docx")
        self.assertEqual(body["text"], "Multipart upload verified.")
        self.assertEqual(body["chars"], len("Multipart upload verified."))
        self.assertFalse(body["truncated"])

    def test_json_base64_pdf_upload(self):
        stream = b"BT (Quarterly audit memo) Tj ET"
        pdf_bytes = _make_pdf([(f"<< /Length {len(stream)} >>".encode("ascii"), stream)])
        resp = self.client.post(
            "/api/extract-document",
            headers=self.headers,
            json={
                "filename": "audit.pdf",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["text"], "Quarterly audit memo")

    def test_oversized_upload_returns_413(self):
        resp = self.client.post(
            "/api/extract-document",
            headers=self.headers,
            files={"file": ("oversize.txt", b"x" * (MAX_DOCUMENT_BYTES + 200_000), "text/plain")},
        )
        self.assertEqual(resp.status_code, 413)
        self.assertEqual(resp.json()["error"], "file_too_large")

    def test_scanned_pdf_returns_422_with_clear_message(self):
        pdf_bytes = _make_pdf([
            (b"<< /Subtype /Image /Filter /DCTDecode >>", b"\xff\xd8\xff\xd9"),
        ])
        resp = self.client.post(
            "/api/extract-document",
            headers=self.headers,
            files={"file": ("scanned.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body["error"], "no_extractable_text")
        self.assertIn("scanned", body["message"].lower())


if __name__ == "__main__":
    unittest.main()
