"""Signing and verification of 4Dpapers HTML documents.

A signed document ends with one HTML comment, the signature block:

    <!-- 4DPAPERS_SIGNATURE_V2 {"version":2,"alg":"Ed25519","kid":…,"created_at":…,
                                "public_key_sha256":…,"signature":…} -->

The signature covers the document text before the block and every other field
of the block. Verification accepts a block only if it is byte for byte what
this module would have written for those values, so nothing can be smuggled
into the comment (a browser ends a comment at the first ``-->``).

Version 1 blocks, written by releases up to 0.1.4, signed the document text
only. They still verify, but their key id and date are reported as unverified.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

SIGNATURE_MARKER = "4DPAPERS_SIGNATURE_V2"
_MARKERS = {1: "4DPAPERS_SIGNATURE_V1", 2: SIGNATURE_MARKER}
_ANY_MARKER = r"4DPAPERS_SIGNATURE_V[12]"
# Lenient: finds a block wherever it is, to count them and to strip one before re-signing.
_COMMENT_RE = re.compile(rf"<!--\s*{_ANY_MARKER}\s+(?P<payload>\{{.*?\}})\s*-->", re.DOTALL)
_STRIP_TAIL_RE = re.compile(rf"(?s)^(?P<unsigned>.*)<!--\s*{_ANY_MARKER}\s+\{{.*?\}}\s*-->\s*$")
# Strict: the block as `_block` writes it, and nothing after it.
_TAIL_RE = re.compile(rf"(?s)^(?P<unsigned>.*)<!-- (?P<marker>{_ANY_MARKER}) (?P<payload>\{{[^<>]*\}}) -->$")

_FIELDS = ("version", "alg", "kid", "created_at", "public_key_sha256", "signature")
_FIELD_FORMATS = {
    "kid": re.compile(r"[A-Za-z0-9._-]{1,128}"),
    "created_at": re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"),
    "public_key_sha256": re.compile(r"[0-9a-f]{64}"),
    "signature": re.compile(r"[A-Za-z0-9+/]{86}=="),
}

ENV_PRIVATE_KEY_PATH = "FOURD_SIGNING_PRIVATE_KEY_PATH"
ENV_PUBLIC_KEY_PATH = "FOURD_SIGNING_PUBLIC_KEY_PATH"
ENV_KEY_ID = "FOURD_SIGNING_KEY_ID"


@dataclass(slots=True)
class VerificationResult:
    """Structured result for signed HTML verification."""

    is_valid: bool
    is_signed: bool
    reason: str
    metadata: dict | None = None
    unsigned_sha256: str | None = None

    def to_dict(self) -> dict:
        return {
            "valid": self.is_valid,
            "signed": self.is_signed,
            "reason": self.reason,
            "metadata": self.metadata,
            "unsigned_sha256": self.unsigned_sha256,
        }


def get_private_key_path() -> Path | None:
    raw = os.getenv(ENV_PRIVATE_KEY_PATH, "").strip()
    return Path(raw) if raw else None


def get_public_key_path() -> Path | None:
    raw = os.getenv(ENV_PUBLIC_KEY_PATH, "").strip()
    return Path(raw) if raw else None


def _load_private_key(path: Path) -> ed25519.Ed25519PrivateKey:
    data = path.read_bytes()
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise TypeError(f"{path} does not contain an Ed25519 private key")
    return key


def _load_public_key(path: Path) -> ed25519.Ed25519PublicKey:
    data = path.read_bytes()
    key = serialization.load_pem_public_key(data)
    if not isinstance(key, ed25519.Ed25519PublicKey):
        raise TypeError(f"{path} does not contain an Ed25519 public key")
    return key


def _resolve_public_key(public_key_path: Path | None = None) -> ed25519.Ed25519PublicKey:
    if public_key_path is not None:
        return _load_public_key(public_key_path)

    configured_public = get_public_key_path()
    if configured_public is not None:
        return _load_public_key(configured_public)

    configured_private = get_private_key_path()
    if configured_private is not None:
        return _load_private_key(configured_private).public_key()

    raise FileNotFoundError(
        f"No verification key configured. Set {ENV_PUBLIC_KEY_PATH} or {ENV_PRIVATE_KEY_PATH}."
    )


def _public_key_sha256(public_key: ed25519.Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return hashlib.sha256(raw).hexdigest()


def _unsigned_sha256(unsigned_html: str) -> str:
    return hashlib.sha256(unsigned_html.encode("utf-8")).hexdigest()


def strip_signature_block(html: str) -> str:
    """Remove a trailing 4Dpapers signature block when present."""
    matches = list(_COMMENT_RE.finditer(html))
    if not matches:
        return html
    if len(matches) > 1:
        raise ValueError("duplicate signature markers found")
    tail = _STRIP_TAIL_RE.fullmatch(html)
    if tail is None:
        raise ValueError("signature marker must appear exactly once at end of document")
    return tail.group("unsigned")


def _canonical(payload: dict) -> str:
    return json.dumps({name: payload[name] for name in _FIELDS if name in payload}, separators=(",", ":"))


def _block(payload: dict) -> str:
    return f"<!-- {_MARKERS[payload['version']]} {_canonical(payload)} -->"


def _signed_message(signed_region: str, payload: dict) -> bytes:
    """The bytes a signature covers."""
    region = signed_region.encode("utf-8")
    if payload["version"] == 1:
        return region
    claims = {name: value for name, value in payload.items() if name != "signature"}
    return f"{SIGNATURE_MARKER}\n{_canonical(claims)}\n".encode() + region


def _parse_block(marker: str, raw_payload: str) -> dict:
    """The fields of a signature block; ValueError unless it is in canonical form."""
    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError:
        raise ValueError("signature payload is not valid JSON") from None
    if not isinstance(payload, dict) or tuple(payload) != _FIELDS:
        raise ValueError("signature payload has unexpected fields")
    if payload["version"] not in _MARKERS or _MARKERS[payload["version"]] != marker:
        raise ValueError("signature version does not match its marker")
    if payload["alg"] != "Ed25519":
        raise ValueError("unsupported signature algorithm")
    for name, pattern in _FIELD_FORMATS.items():
        value = payload[name]
        if not isinstance(value, str) or pattern.fullmatch(value) is None:
            raise ValueError(f"signature payload has a malformed {name}")
    if _canonical(payload) != raw_payload:
        raise ValueError("signature payload is not in canonical form")
    return payload


def sign_html(unsigned_html: str, private_key_path: Path, key_id: str | None = None) -> str:
    """Append a signature block to an HTML document, replacing an existing one."""
    cleaned = strip_signature_block(unsigned_html)
    kid = key_id or os.getenv(ENV_KEY_ID, "default")
    if _FIELD_FORMATS["kid"].fullmatch(kid) is None:
        raise ValueError(f"signing key id {kid!r} may only contain letters, digits, '.', '_' and '-'")
    private_key = _load_private_key(private_key_path)
    separator = "" if cleaned.endswith(("\n", "\r")) else "\n"
    signed_region = f"{cleaned}{separator}"
    payload = {
        "version": 2,
        "alg": "Ed25519",
        "kid": kid,
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "public_key_sha256": _public_key_sha256(private_key.public_key()),
    }
    signature = private_key.sign(_signed_message(signed_region, payload))
    payload["signature"] = base64.b64encode(signature).decode("ascii")
    return f"{signed_region}{_block(payload)}"


def sign_html_file(file_path: Path, private_key_path: Path, key_id: str | None = None) -> None:
    signed = sign_html(file_path.read_text(encoding="utf-8"), private_key_path, key_id=key_id)
    file_path.write_text(signed, encoding="utf-8")


def sign_html_file_if_configured(file_path: Path, key_id: str | None = None) -> bool:
    """Sign an HTML file when FOURD_SIGNING_PRIVATE_KEY_PATH is configured."""
    private_key_path = get_private_key_path()
    if private_key_path is None:
        return False
    sign_html_file(file_path, private_key_path, key_id=key_id)
    return True


def verify_signed_html(
    full_html: str,
    public_key_path: Path | None = None,
    *,
    require_signature: bool = True,
) -> VerificationResult:
    """Verify the trailing signature marker on a signed HTML document."""
    try:
        matches = list(_COMMENT_RE.finditer(full_html))
        if not matches:
            if require_signature:
                return VerificationResult(False, False, "signature missing")
            return VerificationResult(True, False, "unsigned document")
        if len(matches) > 1:
            return VerificationResult(False, True, "duplicate signature markers found")

        tail = _TAIL_RE.fullmatch(full_html)
        if tail is None:
            return VerificationResult(
                False, True, "signature block must be the last thing in the document, in canonical form"
            )

        unsigned = tail.group("unsigned")
        payload = _parse_block(tail.group("marker"), tail.group("payload"))
        signature = base64.b64decode(payload["signature"], validate=True)
        public_key = _resolve_public_key(public_key_path)
        if payload["public_key_sha256"] != _public_key_sha256(public_key):
            return VerificationResult(False, True, "signature key fingerprint mismatch")

        public_key.verify(signature, _signed_message(unsigned, payload))
        metadata = {name: payload[name] for name in _FIELDS if name != "signature"}
        if payload["version"] == 1:
            # Version 1 signed the document text only: these two are claims.
            metadata["unverified"] = {name: metadata.pop(name) for name in ("kid", "created_at")}
        return VerificationResult(
            True,
            True,
            "signature valid",
            metadata=metadata,
            unsigned_sha256=_unsigned_sha256(unsigned),
        )
    except FileNotFoundError as exc:
        return VerificationResult(False, True, str(exc))
    except ValueError as exc:
        return VerificationResult(False, True, str(exc))
    except Exception:
        return VerificationResult(False, True, "signature verification failed")


def verify_signed_html_file(
    file_path: Path,
    public_key_path: Path | None = None,
    *,
    require_signature: bool = True,
) -> VerificationResult:
    return verify_signed_html(
        file_path.read_text(encoding="utf-8"),
        public_key_path=public_key_path,
        require_signature=require_signature,
    )


def main() -> int:
    """Sign every HTML file in the project's output directory (the Quarto
    post-render hook). Does nothing unless a signing key is configured."""
    import sys

    from fourdpapers.project import current_project

    output_dir = current_project().output_dir
    if not output_dir.exists():
        print(f"No output directory at {output_dir} — skipping HTML signing.", file=sys.stderr)
        return 0

    signed = 0
    for html_path in sorted(output_dir.rglob("*.html")):
        if sign_html_file_if_configured(html_path):
            signed += 1
            print(f"Signed rendered HTML: {html_path}", file=sys.stderr)

    if signed == 0:
        print("Rendered HTML signing disabled or no HTML outputs found.", file=sys.stderr)
    return 0
