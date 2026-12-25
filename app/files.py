"""Checks an uploaded proof file by its content, not by its name."""
import base64
import binascii

MAX_BYTES = 5 * 1024 * 1024


class BadFile(Exception):
    """The text is safe to show."""


def kind(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def decode(text: str) -> tuple[bytes, str]:
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as error:
        raise BadFile("The file could not be read.") from error
    if len(data) > MAX_BYTES:
        raise BadFile("The file must be 5 MB or smaller.")
    found = kind(data)
    if found is None:
        raise BadFile("Use a JPG, PNG, WebP or PDF file.")
    return data, found
