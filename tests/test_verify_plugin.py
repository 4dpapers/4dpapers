"""POST /api/verify over HTTP."""
from __future__ import annotations

import os

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from dashboard.document_signing import sign_html
from tests.test_server_support import ServerTestCase


class VerifyTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        key = ed25519.Ed25519PrivateKey.generate()
        self.private = self.root.parent / "private.pem"
        self.private.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ))
        public = self.root.parent / "public.pem"
        public.write_bytes(key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ))
        self._saved = {name: os.environ.get(name) for name in (
            "FOURD_SIGNING_PUBLIC_KEY_PATH", "FOURD_SIGNING_PRIVATE_KEY_PATH",
        )}
        os.environ["FOURD_SIGNING_PUBLIC_KEY_PATH"] = str(public)
        os.environ.pop("FOURD_SIGNING_PRIVATE_KEY_PATH", None)

    def tearDown(self):
        for name, value in self._saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        super().tearDown()

    def verify(self, document, content_type="text/html"):
        body = document.encode("utf-8") if isinstance(document, str) else document
        return self.request("POST", "/api/verify", body=body, headers={"Content-Type": content_type})

    def test_signed_document_verifies(self):
        signed = sign_html("<html><body>paper</body></html>", self.private, key_id="k1")
        response = self.verify(signed)
        body = self.data(response)
        assert response.code == 200
        assert body["valid"] is True and body["signed"] is True
        assert body["reason"] == "signature valid"
        assert body["metadata"]["kid"] == "k1"
        assert len(body["unsigned_sha256"]) == 64

    def test_tampered_document_fails(self):
        signed = sign_html("<html><body>paper</body></html>", self.private)
        body = self.data(self.verify(signed.replace("paper", "forged")))
        assert body["valid"] is False and body["signed"] is True

    def test_unsigned_document_is_reported_as_unsigned(self):
        body = self.data(self.verify("<html><body>paper</body></html>"))
        assert body == {
            "valid": False, "signed": False, "reason": "signature missing",
            "metadata": None, "unsigned_sha256": None,
        }

    def test_charset_parameter_is_accepted(self):
        signed = sign_html("<html>x</html>", self.private)
        assert self.data(self.verify(signed, "text/html; charset=utf-8"))["valid"] is True

    def test_bad_requests(self):
        assert self.verify("").code == 400
        assert self.verify(b"\xff\xfe\x00").code == 400
        assert self.verify('{"html": "<html></html>"}', "application/json").code == 415
        assert self.verify("<html></html>", "text/plain").code == 415
