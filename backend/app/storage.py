"""Encryption at rest for original files and saved draft revisions.

Both use Fernet (AES-128-CBC + HMAC-SHA256 from the `cryptography` library). The key
comes from DOCUMENT_ENCRYPTION_KEY in backend/.env and is never stored in the database.
"""

import json
from hashlib import sha256

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings
from app.models import SourceRevision

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"


class SourceUnavailable(Exception):
    """The stored bytes cannot be decrypted or no longer match their recorded hash."""


def cipher() -> Fernet:
    return Fernet(settings.document_encryption_key.get_secret_value().encode("ascii"))


def decrypt_source(source: SourceRevision) -> bytes:
    try:
        data = cipher().decrypt(source.ciphertext)
    except InvalidToken:
        raise SourceUnavailable from None
    if sha256(data).hexdigest() != source.sha256:
        raise SourceUnavailable
    return data


def canonical_json(value) -> bytes:
    """One byte representation per document, so equal content always hashes equally."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def content_hash(content: dict) -> str:
    return sha256(canonical_json(content)).hexdigest()


def encrypt_json(value) -> bytes:
    return cipher().encrypt(canonical_json(value))


def decrypt_json(ciphertext: bytes):
    return json.loads(cipher().decrypt(ciphertext))
