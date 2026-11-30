"""Google Drive and Gmail intake, tested against fake Drive and Gmail services (no Google account needed).
The fakes answer the same calls the real google-api-python-client makes, with the sample claim's files under
messy, real-world names."""
import base64
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from claims import generate, intake, pipeline

FOLDER = "application/vnd.google-apps.folder"
SHEET = "application/vnd.google-apps.spreadsheet"


class Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeDrive:
    """files().list / get_media / export, with paging, over an in-memory folder tree."""

    def __init__(self, tree):
        self.tree, self.calls = tree, []  # tree: folder id -> [(id, name, mimeType, bytes)]
        self.blobs = {fid: data for items in tree.values() for fid, _, _, data in items}

    def files(self):
        return self

    def list(self, q, pageToken=None, pageSize=None, fields=None):
        self.calls.append(("list", q))
        parent = re.search(r"'([^']+)' in parents", q).group(1)
        items = [{"id": i, "name": n, "mimeType": m} for i, n, m, _ in self.tree.get(parent, [])]
        start = int(pageToken or 0)
        page = items[start:start + 3]  # small pages, so paging is exercised
        more = start + 3 < len(items)
        return Exec({"files": page} | ({"nextPageToken": str(start + 3)} if more else {}))

    def get_media(self, fileId):
        self.calls.append(("get_media", fileId))
        return Exec(self.blobs[fileId])

    def export(self, fileId, mimeType):
        self.calls.append(("export", fileId, mimeType))
        assert mimeType == "text/csv"
        return Exec(self.blobs[fileId])


class FakeGmail:
    def __init__(self, messages):
        self.messages_, self.calls = messages, []  # id -> payload

    def users(self):
        return self

    def messages(self):
        return self

    def attachments(self):
        return self

    def list(self, userId, q, maxResults):
        self.calls.append(("search", q))
        return Exec({"messages": [{"id": i} for i in self.messages_]})

    def get(self, userId, id=None, format=None, messageId=None):
        if messageId:  # attachments().get
            return Exec({"data": self.messages_[messageId]["_attachments"][id]})
        return Exec({"payload": self.messages_[id]["payload"]})


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "src"
        generate.main(self.src)
        self.old_inbox = intake.INBOX
        intake.INBOX = self.tmp / "inbox"

    def tearDown(self):
        intake.INBOX = self.old_inbox
        shutil.rmtree(self.tmp)

    def read(self, rel):
        return (self.src / rel).read_bytes()

    def test_drive_folder_with_messy_names_becomes_a_complete_claim(self):
        photos = sorted(p.name for p in (self.src / "photos").glob("*.jpg"))
        tree = {
            "ROOT": [("f1", "Bluestem estimate 0829.pdf", "application/pdf", self.read("estimate.pdf")),
                     ("f2", "HO3 declarations.pdf", "application/pdf", self.read("policy.pdf")),
                     ("f3", "Inspection notes.pdf", "application/pdf", self.read("adjuster_report.pdf")),
                     ("f4", "scan_0042.pdf", "application/pdf", self.read("proof_of_loss.pdf")),
                     ("f5", "Payments ledger", SHEET, self.read("payments.csv")),
                     ("f6", "Notes for adjuster.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"x"),
                     ("d1", "Photos", FOLDER, b"")],
            "d1": [(f"p{i}", n, "image/jpeg", self.read(f"photos/{n}")) for i, n in enumerate(photos)],
        }
        drive = FakeDrive(tree)
        report = intake.from_drive("https://drive.google.com/drive/folders/ROOT?usp=sharing", "clm1", drive=drive)

        self.assertTrue(report["ready"])
        self.assertEqual(report["placed"]["estimate"]["how"], "file name")
        self.assertEqual(report["placed"]["policy"]["how"], "file name")
        self.assertEqual(report["placed"]["adjuster_report"]["how"], "document title")
        self.assertIn("please confirm", report["placed"]["proof_of_loss"]["how"])
        self.assertEqual(len(report["placed"]["photos"]), 6)
        self.assertTrue(any("Notes for adjuster.docx" in p for p in report["needs_a_person"]))
        self.assertIn(("export", "f5", "text/csv"), drive.calls)
        self.assertGreater(sum(1 for c in drive.calls if c[0] == "list"), 2)  # paged

        # The arranged folder runs through the pipeline exactly like the bundled sample.
        claim = Path(report["claim_folder"])
        shutil.copy(self.src / "answer_key.json", claim / "answer_key.json")
        pipeline.run(claim, out=self.tmp / "run")
        ev = json.loads((self.tmp / "run" / "evaluation.json").read_text())
        self.assertEqual((ev["planted"]["caught"], ev["fields"]["wrong"], len(ev["false_alarms"])), (6, 0, 0))

    def test_gmail_attachments_across_emails(self):
        def part(name, data, inline=False):
            return {"filename": name, "body": {"data": b64(data)} if inline else {"attachmentId": name}}

        msgs = {
            "m1": {"payload": {"parts": [{"filename": "", "body": {"data": b64(b"Please find the estimate.")}},
                                         part("estimate.pdf", self.read("estimate.pdf"))]},
                   "_attachments": {"estimate.pdf": b64(self.read("estimate.pdf"))}},
            "m2": {"payload": {"parts": [{"mimeType": "multipart/mixed", "parts": [
                        part("policy.pdf", self.read("policy.pdf")), part("adjuster_report.pdf", self.read("adjuster_report.pdf")),
                        part("proof_of_loss.pdf", self.read("proof_of_loss.pdf"), inline=True),
                        part("payments.csv", self.read("payments.csv"), inline=True)]}]},
                   "_attachments": {"policy.pdf": b64(self.read("policy.pdf")),
                                    "adjuster_report.pdf": b64(self.read("adjuster_report.pdf"))}},
        }
        report = intake.from_gmail("subject:CLM-2026-04417 has:attachment", "clm2", gmail=FakeGmail(msgs))
        self.assertFalse(report["ready"])  # no photos were attached
        self.assertIn("missing: photos", report["needs_a_person"])
        for kind in ("estimate", "policy", "adjuster_report", "proof_of_loss", "payments"):
            self.assertIn(kind, report["placed"])
        self.assertEqual(report["placed"]["proof_of_loss"]["how"], "file name")

    def test_missing_documents_are_reported_not_guessed(self):
        report = intake.arrange([], self.tmp / "empty")
        self.assertFalse(report["ready"])
        self.assertEqual(len([p for p in report["needs_a_person"] if p.startswith("missing")]), 6)

    def test_folder_id_from_urls(self):
        self.assertEqual(intake.folder_id("https://drive.google.com/drive/folders/1AbC_d-9?usp=sharing"), "1AbC_d-9")
        self.assertEqual(intake.folder_id("https://drive.google.com/open?id=XYZ123"), "XYZ123")
        self.assertEqual(intake.folder_id(" 1AbC "), "1AbC")

    def test_read_only_scopes(self):
        self.assertEqual(intake.SCOPES, ["https://www.googleapis.com/auth/drive.readonly",
                                         "https://www.googleapis.com/auth/gmail.readonly"])


if __name__ == "__main__":
    unittest.main()
