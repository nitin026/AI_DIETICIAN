"""
services/uploads.py

Bounded upload reading and content sniffing, shared by every upload route.

Reports and voice notes were read with `await file.read()`: the whole body in
memory, any size, whatever it claimed to be. Each upload is now read in 1 MB
chunks and refused with 413 as soon as it passes its cap, and its type comes
from the leading bytes, not the client's filename or Content-Type.
"""
from __future__ import annotations

from fastapi import HTTPException, UploadFile

MB = 1024 * 1024
#: Phone photos of a report are usually 2-6 MB; a multi-page scanned PDF can
#: reach 10. Audio is a short voice note.
LIMITS = {"image": 10 * MB, "report": 10 * MB, "audio": 8 * MB}


async def read_limited(file: UploadFile, limit: int) -> bytes:
    chunks, size = [], 0
    while chunk := await file.read(MB):
        size += len(chunk)
        if size > limit:
            raise HTTPException(status_code=413, detail=f"File is larger than {limit // MB} MB.")
        chunks.append(chunk)
    return b"".join(chunks)


def sniff(content: bytes) -> str | None:
    """MIME type from the file signature, or None if it is none we accept."""
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content[:4] == b"RIFF" and content[8:12] == b"WAVE":
        return "audio/wav"
    if content.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"  # Matroska/WebM, what browsers' MediaRecorder writes
    if content.startswith(b"OggS"):
        return "audio/ogg"
    if content[4:8] == b"ftyp":
        return "audio/mp4"  # m4a from iOS recorders
    if content.startswith(b"ID3") or content[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    return None
