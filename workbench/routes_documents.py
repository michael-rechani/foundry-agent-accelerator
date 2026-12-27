"""Bounded document uploads and text extraction."""

import asyncio

from document_extract import (
    MAX_JSON_BODY_BYTES,
    MAX_MULTIPART_BODY_BYTES,
    DocumentExtractionError,
    extract_document_text,
    parse_json_file,
    parse_multipart_file,
)
from fastapi import APIRouter, Request
from lab_settings import Settings
from request_guard import (
    BodyReadTimeout,
    RateGate,
    api_error,
    read_bounded_body,
    request_allowed,
)


def document_router(settings: Settings) -> APIRouter:
    router = APIRouter()
    extract_gate = RateGate(per_minute=30, concurrent=4)

    @router.post("/api/extract-document")
    async def extract_document(request: Request):
        if not request_allowed(request, settings.origins):
            return api_error(request, 403, "request_not_allowed")
        if not extract_gate.try_admit():
            return api_error(request, 429, "busy", retry_after=30)
        async with extract_gate.slots:
            content_type = request.headers.get("content-type", "")
            media_type = content_type.split(";")[0].strip().lower()
            if media_type == "multipart/form-data":
                limit = MAX_MULTIPART_BODY_BYTES
            elif media_type == "application/json":
                limit = MAX_JSON_BODY_BYTES
            else:
                return api_error(request, 415, "unsupported_media_type")
            try:
                body = bytes(await read_bounded_body(request, limit))
            except OverflowError:
                return api_error(
                    request, 413, "file_too_large", message="File exceeds the 2 MB upload limit."
                )
            except BodyReadTimeout:
                return api_error(request, 408, "request_timeout")
            try:
                if media_type == "multipart/form-data":
                    filename, raw = await asyncio.to_thread(parse_multipart_file, content_type, body)
                else:
                    filename, raw = await asyncio.to_thread(parse_json_file, body)
                return await asyncio.to_thread(extract_document_text, filename, raw)
            except DocumentExtractionError as problem:
                return api_error(
                    request, problem.status_code, problem.code, message=problem.message
                )

    return router
