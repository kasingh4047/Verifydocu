"""Raw-body upload handling and safe binary responses.

Uploads are sent as the raw request body (no multipart parser), so the size limit
is enforced while streaming, before the whole file is buffered or parsed.
"""

from urllib.parse import quote, unquote

from fastapi import HTTPException, Request
from fastapi.responses import Response

# Headers for every document response: never cached, never sniffed or executed.
SAFE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Cross-Origin-Resource-Policy": "same-origin",
}


async def read_upload(request: Request) -> tuple[bytes, str | None, str | None]:
    limit = request.app.state.settings.max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=f"Files must be {request.app.state.settings.max_upload_mb} MB or smaller")
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=413, detail=f"Files must be {request.app.state.settings.max_upload_mb} MB or smaller")
        chunks.append(chunk)
    name = request.headers.get("x-file-name")
    return b"".join(chunks), unquote(name)[:255] if name else None, request.headers.get("content-type")


def png_response(data: bytes) -> Response:
    return Response(content=data, media_type="image/png", headers=SAFE_HEADERS)


def attachment_response(data: bytes, content_type: str, filename: str) -> Response:
    ascii_name = filename.encode("ascii", "ignore").decode() or "document"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return Response(content=data, media_type=content_type, headers={**SAFE_HEADERS, "Content-Disposition": disposition})
