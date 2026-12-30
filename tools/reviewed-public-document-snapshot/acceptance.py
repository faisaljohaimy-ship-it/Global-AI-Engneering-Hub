"""Synthetic intake and verification tests. Use with networking disabled."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import capture_public_document as intake


BODY = "# Fixture\n\nقياس تجريبي\n".encode("utf-8")
SOURCE = {
    "id": "synthetic-document",
    "publisher": "Example Foundation",
    "repository": "example-org/public-docs",
    "revision": "a" * 40,
    "tag": "v1.2.3",
    "document_path": "docs/reference.md",
    "license": "MIT",
    "license_path": "LICENSE",
    "purpose": intake.PURPOSE,
    "sha256": hashlib.sha256(BODY).hexdigest(),
}


class SyntheticResponse:
    def __init__(self, body, status=200, media="text/markdown", encoding="identity"):
        self.status = status
        self.body = body
        self.headers = {"Content-Type": media, "Content-Encoding": encoding,
                        "Location": "https://other.example/private"}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, limit):
        if self.status != 200:
            raise AssertionError("an unsuccessful response must be ignored")
        return self.body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class PublicDocumentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.allowlist = self.root / "allowlist.json"
        self.archive = self.root / "document.json"
        self.declare(SOURCE)
        service = patch.object(intake.http.client, "HTTPSConnection")
        self.connection = service.start()
        self.addCleanup(service.stop)
        self.connection.return_value.getresponse.return_value = SyntheticResponse(BODY)

    def declare(self, *rows):
        self.allowlist.write_text(json.dumps({"schema_version": 1, "sources": rows}), encoding="utf-8")

    def approved(self):
        return intake.select_source(self.allowlist, SOURCE["id"])

    def test_one_exact_public_request_and_offline_verification(self):
        meta = intake.capture(self.approved(), self.archive)
        connection = self.connection.return_value
        self.connection.assert_called_once_with("raw.githubusercontent.com", port=443, timeout=8)
        connection.request.assert_called_once()
        args, kwargs = connection.request.call_args
        self.assertEqual(args, ("GET", f"/example-org/public-docs/{SOURCE['revision']}/docs/reference.md"))
        self.assertEqual(set(kwargs["headers"]), {"Accept", "Accept-Encoding", "User-Agent"})
        self.assertEqual(meta["sha256"], SOURCE["sha256"])
        self.assertEqual(meta["license"], "MIT")
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        self.connection.reset_mock()
        self.assertEqual(intake.verify(self.approved(), self.archive), meta)
        self.connection.assert_not_called()

    def test_unlisted_id_rejected_before_network(self):
        with self.assertRaisesRegex(intake.IntakeError, "^source-not-allowlisted$"):
            intake.select_source(self.allowlist, "unlisted-id")
        self.connection.assert_not_called()

    def test_unreviewed_scope_rejected_before_network(self):
        for update in (
            {"url": "https://example.org/"},
            {"repository": "https://another.example/page"},
            {"document_path": "../unapproved.md"},
            {"document_path": "docs/page.md?token=synthetic"},
            {"document_path": "docs/page.html"},
            {"revision": "main"},
            {"purpose": "person-search"},
        ):
            with self.subTest(update=update):
                self.declare({**SOURCE, **update})
                with self.assertRaisesRegex(intake.IntakeError, "^invalid-(source-fields|reviewed-source)$"):
                    self.approved()
        self.connection.assert_not_called()

    def test_duplicate_source_id_rejected(self):
        self.declare(SOURCE, SOURCE)
        with self.assertRaisesRegex(intake.IntakeError, "^duplicate-source-id$"):
            self.approved()
        self.connection.assert_not_called()

    def test_redirect_is_never_followed(self):
        self.connection.return_value.getresponse.return_value = SyntheticResponse(b"", status=302)
        with self.assertRaisesRegex(intake.IntakeError, "^redirect-refused$"):
            intake.capture(self.approved(), self.archive)
        self.connection.return_value.request.assert_called_once()
        self.assertFalse(self.archive.exists())

    def test_nonmatching_size_type_and_digest_fail_before_archival(self):
        for invalid, reason in (
            (SyntheticResponse(BODY, media="text/html"), "unexpected-content-type"),
            (SyntheticResponse(BODY, encoding="gzip"), "encoded-response-refused"),
            (SyntheticResponse(b"x" * (intake.MAX_DOCUMENT + 1)), "document-size-outside-limit"),
            (SyntheticResponse(b"changed"), "publisher-document-digest-mismatch"),
        ):
            with self.subTest(reason=reason):
                self.connection.return_value.getresponse.return_value = invalid
                with self.assertRaisesRegex(intake.IntakeError, f"^{reason}$"):
                    intake.capture(self.approved(), self.archive)
                self.assertFalse(self.archive.exists())

    def test_tampered_receipt_and_document_rejected_offline(self):
        intake.capture(self.approved(), self.archive)
        archive = json.loads(self.archive.read_text())
        archive["receipt"]["license"] = "other"
        self.archive.write_text(json.dumps(archive))
        self.connection.reset_mock()
        with self.assertRaisesRegex(intake.IntakeError, "^archive-receipt-mismatch$"):
            intake.verify(self.approved(), self.archive)
        archive["document_utf8"] += "change"
        self.archive.write_text(json.dumps(archive))
        with self.assertRaisesRegex(intake.IntakeError, "^publisher-document-digest-mismatch$"):
            intake.verify(self.approved(), self.archive)
        self.connection.assert_not_called()

    def test_existing_archive_preserved_without_a_request(self):
        self.archive.write_bytes(b"existing")
        with self.assertRaisesRegex(intake.IntakeError, "^archive-already-exists$"):
            intake.capture(self.approved(), self.archive)
        self.assertEqual(self.archive.read_bytes(), b"existing")
        self.connection.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
