"""Tests for dashboard/document_signing.py."""
from __future__ import annotations

from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519


def _write_keypair(tmp_path: Path) -> tuple[Path, Path]:
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    private_path = tmp_path / "private.pem"
    public_path = tmp_path / "public.pem"

    private_path.write_bytes(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return private_path, public_path


def test_sign_and_verify_round_trip(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    signed = sign_html("<html><body>hello</body></html>", private_path, key_id="docker-main")
    result = verify_signed_html(signed, public_key_path=public_path)

    assert result.is_valid is True
    assert result.is_signed is True
    assert result.metadata is not None
    assert result.metadata["kid"] == "docker-main"
    assert result.reason == "signature valid"


def test_verify_detects_tampering(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    signed = sign_html("<html><body>hello</body></html>", private_path)
    tampered = signed.replace("hello", "hullo", 1)
    result = verify_signed_html(tampered, public_key_path=public_path)

    assert result.is_valid is False
    assert result.is_signed is True


def test_duplicate_markers_are_rejected(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    signed = sign_html("<html><body>hello</body></html>", private_path)
    duplicated = f"{signed}\n{signed.splitlines()[-1]}"
    result = verify_signed_html(duplicated, public_key_path=public_path)

    assert result.is_valid is False
    assert result.reason == "duplicate signature markers found"


# ── Findings of the wave 1 review: the signature block itself was not authenticated ──


def _legacy_v1(html: str, private_path: Path, kid: str = "default", created_at: str = "2026-07-08T10:00:00Z") -> str:
    """A document signed the way releases up to 0.1.4 signed it."""
    import base64
    import hashlib
    import json

    key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    region = html if html.endswith("\n") else html + "\n"
    raw_public = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    payload = {
        "version": 1, "alg": "Ed25519", "kid": kid, "created_at": created_at,
        "public_key_sha256": hashlib.sha256(raw_public).hexdigest(),
        "signature": base64.b64encode(key.sign(region.encode())).decode("ascii"),
    }
    return f"{region}<!-- 4DPAPERS_SIGNATURE_V1 {json.dumps(payload, separators=(',', ':'))} -->"


def _split(signed: str) -> tuple[str, str, dict]:
    import json

    head, _, tail = signed.rpartition("<!-- ")
    marker, _, rest = tail.partition(" ")
    return head, marker, json.loads(rest.removesuffix(" -->"))


def _join(head: str, marker: str, payload: dict) -> str:
    import json

    return f"{head}<!-- {marker} {json.dumps(payload, separators=(',', ':'))} -->"


def test_markup_smuggled_into_the_signature_block_invalidates_it(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    for signed in (sign_html("<html><body>paper</body></html>", private_path),
                   _legacy_v1("<html><body>paper</body></html>", private_path)):
        head, marker, payload = _split(signed)
        # A browser ends the comment at the first "-->", so this script would run.
        forged = _join(head, marker, {"x": "--><script>document.body.innerHTML='FORGED'</script><!--", **payload})
        assert verify_signed_html(forged, public_key_path=public_path).is_valid is False


def test_signer_identity_and_date_cannot_be_rewritten(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    head, marker, payload = _split(sign_html("<html>paper</html>", private_path, key_id="lab-key"))
    for change in ({"kid": "Nature-Editorial-Office"}, {"created_at": "1999-01-01T00:00:00Z"}):
        forged = _join(head, marker, {**payload, **change})
        assert verify_signed_html(forged, public_key_path=public_path).is_valid is False, change


def test_signature_block_must_be_exactly_what_the_signer_wrote(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    signed = sign_html("<html>paper</html>", private_path)
    head, marker, payload = _split(signed)
    without_fingerprint = {k: v for k, v in payload.items() if k != "public_key_sha256"}
    variants = {
        "trailing markup": signed + "\n<script>1</script>",
        "trailing whitespace": signed + "\n",
        "extra key": _join(head, marker, {**payload, "note": "x"}),
        "missing fingerprint": _join(head, marker, without_fingerprint),
        "reordered keys": _join(head, marker, dict(reversed(list(payload.items())))),
    }
    for name, document in variants.items():
        assert verify_signed_html(document, public_key_path=public_path).is_valid is False, name
    assert verify_signed_html(signed, public_key_path=public_path).is_valid is True


def test_documents_signed_by_earlier_releases_still_verify(tmp_path):
    from dashboard.document_signing import verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    signed = _legacy_v1("<html><body>paper</body></html>", private_path, kid="docker-main")
    result = verify_signed_html(signed, public_key_path=public_path)
    assert result.is_valid is True
    # Version 1 never signed the key id or the date: they are reported as claims, not facts.
    assert result.metadata["version"] == 1
    assert "kid" not in result.metadata and "created_at" not in result.metadata
    assert result.metadata["unverified"] == {"kid": "docker-main", "created_at": "2026-07-08T10:00:00Z"}
    assert verify_signed_html(signed.replace("paper", "forged"), public_key_path=public_path).is_valid is False


def test_new_signatures_are_version_2_and_resigning_replaces_the_block(tmp_path):
    from dashboard.document_signing import sign_html, verify_signed_html

    private_path, public_path = _write_keypair(tmp_path)
    once = sign_html("<html>paper</html>", private_path, key_id="k1")
    twice = sign_html(_legacy_v1("<html>paper</html>", private_path), private_path, key_id="k2")
    assert once.count("4DPAPERS_SIGNATURE_V2") == 1
    assert twice.count("4DPAPERS_SIGNATURE_V") == 1
    result = verify_signed_html(twice, public_key_path=public_path)
    assert result.is_valid is True
    assert result.metadata["version"] == 2 and result.metadata["kid"] == "k2"


def test_key_id_that_could_not_be_embedded_safely_is_refused(tmp_path):
    import pytest

    from dashboard.document_signing import sign_html

    private_path, _ = _write_keypair(tmp_path)
    with pytest.raises(ValueError, match="key id"):
        sign_html("<html>paper</html>", private_path, key_id="--><script>")
