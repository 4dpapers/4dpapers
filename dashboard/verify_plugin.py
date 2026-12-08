"""Verify the signature of a 4Dpapers HTML export."""
from __future__ import annotations

from dashboard.document_signing import verify_signed_html
from dashboard.http import ApiError, ApiHandler


class VerifyDocumentHandler(ApiHandler):
    """POST /api/verify: the request body is the HTML document (``text/html``)."""

    body_types = ("text/html",)

    def post(self) -> None:
        body = self.body_bytes()
        if not body:
            raise ApiError(400, "Send the HTML document as the request body")
        try:
            html = body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(400, "Document must be UTF-8 encoded HTML") from exc
        self.write(verify_signed_html(html).to_dict())


ROUTES = [
    (r"/api/verify", VerifyDocumentHandler),
]
