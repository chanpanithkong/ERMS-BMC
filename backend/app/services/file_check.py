"""FR-DOC-007 / BR-DOC-002: type by content, size, optional ClamAV scan."""
import asyncio
import io
import struct
import zipfile

from app.core.config import get_settings
from app.core.exceptions import AppException, unprocessable

TYPES = {
    "pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _detect(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"PK\x03\x04"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return None
        if "[Content_Types].xml" not in names or any(n.lower().endswith("vbaproject.bin") for n in names):
            return None
        if "word/document.xml" in names:
            return "docx"
        if "xl/workbook.xml" in names:
            return "xlsx"
    return None


def check_type(file_name: str, data: bytes) -> str:
    """Returns the content type. The extension must agree with what the bytes really are."""
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    kind = _detect(data)
    if kind is None or TYPES.get(ext) != TYPES[kind]:
        raise unprocessable("INVALID_FILE_TYPE", "Only real PDF, JPG, PNG, DOCX and XLSX files are accepted", "ទទួលតែឯកសារ PDF, JPG, PNG, DOCX និង XLSX ប៉ុណ្ណោះ")
    return TYPES[kind]


async def scan(data: bytes) -> str:
    """CLEAN, or NOT_SCANNED when no scanner is configured. A configured scanner that fails blocks the upload."""
    s = get_settings()
    if not s.CLAMAV_HOST:
        return "NOT_SCANNED"
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(s.CLAMAV_HOST, s.CLAMAV_PORT), 5)
        try:
            writer.write(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                chunk = data[i:i + 65536]
                writer.write(struct.pack(">I", len(chunk)) + chunk)
            writer.write(struct.pack(">I", 0))
            await writer.drain()
            answer = await asyncio.wait_for(reader.read(1000), 25)
        finally:
            writer.close()
    except (OSError, asyncio.TimeoutError):
        raise AppException(503, "SCANNER_UNAVAILABLE", "The virus scanner is not available. Try again later.")
    if b"FOUND" in answer:
        raise unprocessable("FILE_INFECTED", "The file was rejected by the virus scanner")
    if b"OK" not in answer:
        raise AppException(503, "SCANNER_UNAVAILABLE", "The virus scanner is not available. Try again later.")
    return "CLEAN"

