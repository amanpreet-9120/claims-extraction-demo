"""End-to-end tests. None of them call the real Claude API: live mode is tested against a mocked HTTP transport,
which checks the request we send and that the pipeline handles Claude's answer correctly."""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import anthropic
import httpx2 as httpx  # the HTTP library the Anthropic SDK 2.x uses

from claims import generate, pipeline
from claims.checks import run_checks
from claims.extract import SCHEMAS, OfflineExtractor, extract_claim

ROOT = Path(__file__).resolve().parent.parent


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.claim = self.tmp / "claim"
        self.key = generate.main(self.claim)

    def tearDown(self):
        shutil.rmtree(self.tmp)


class GenerateTests(Tmp):
    def test_sample_is_deterministic_and_matches_the_committed_copy(self):
        again = generate.main(self.tmp / "again")
        self.assertEqual(self.key, again)
        self.assertEqual(json.loads((ROOT / "sample_claim" / "answer_key.json").read_text()), self.key)

    def test_proof_of_loss_is_a_scan(self):
        from claims.extract import page_texts
        self.assertEqual([t.strip() for t in page_texts(self.claim / "proof_of_loss.pdf")], [""])


class OfflineRunTests(Tmp):
    def test_offline_run_catches_all_but_the_scanned_mistake_with_no_false_alarms(self):
        s = pipeline.run(self.claim, out=self.tmp / "run")
        ev = json.loads((self.tmp / "run" / "evaluation.json").read_text())
        self.assertEqual(s["status"], "needs_review")
        self.assertEqual(ev["fields"]["wrong"], 0)
        self.assertEqual(ev["false_alarms"], [])
        self.assertEqual(ev["planted"]["caught"], 6)
        self.assertEqual([p["kind"] for p in ev["planted"]["missed_list"]], ["date_mismatch"])
        self.assertTrue((self.tmp / "run" / "package.html").exists())

    def test_a_made_up_value_is_rejected_and_kept_out_of_the_maths(self):
        ex = extract_claim(self.claim, OfflineExtractor())
        bad = copy.deepcopy(ex)
        line = bad["documents"]["estimate"]["line_items"][0]
        line["rcv"] = 9999.99
        line["quote"] = line["quote"].replace("1,578.92", "9,999.99")
        checks = run_checks(bad, self.claim)
        src = [f for f in checks["findings"] if f["check"] == "source"]
        self.assertEqual(len(src), 1)
        self.assertIn("line 1", src[0]["title"])
        self.assertFalse(any(f["check"] == "line_math" and "Line 1 " in f["title"] for f in checks["findings"]))

    def test_approval_is_refused_while_issues_are_open(self):
        run_dir = self.tmp / "run"
        pipeline.run(self.claim, out=run_dir)
        self.assertFalse(pipeline.approve(run_dir, "A. Reviewer")["approved"])
        self.assertFalse(pipeline.approve(run_dir, "A. Reviewer", force=True)["approved"])  # override needs a note
        ok = pipeline.approve(run_dir, "A. Reviewer", "Supplement filed for all seven issues.", force=True)
        self.assertTrue(ok["approved"] and ok["override"])
        self.assertIn("Approved by A. Reviewer", (run_dir / "package.html").read_text())


# ---------------------------------------------------------------- live mode against a mocked Claude

def sse(payload: dict) -> bytes:
    text = json.dumps(payload)
    events = [
        ("message_start", {"type": "message_start", "message": {"id": "msg_test", "type": "message", "role": "assistant",
         "model": "claude-opus-5-5", "content": [], "stop_reason": None, "stop_sequence": None,
         "usage": {"input_tokens": 1000, "output_tokens": 1}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 500}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in events).encode()


class MockClaude:
    """Answers like Claude would: the printed values with their sources, including what it reads on the scan."""

    def __init__(self, claim: Path, key: dict):
        self.requests = []
        off = extract_claim(claim, OfflineExtractor())["documents"]
        kp = key["proof_of_loss"]
        rcv = f"${key['estimate']['summary']['rcv']:,.2f}"
        self.answers = {
            "estimate": {k: off["estimate"][k] for k in ("claim_no", "insured", "date_of_loss", "line_items", "room_totals", "summary")},
            "policy": off["policy"], "adjuster_report": off["adjuster_report"],
            "proof_of_loss": {"policy_no": {"value": "HM-HO3-448812", "page": 1, "quote": "Policy number: HM-HO3-448812"},
                              "claim_no": {"value": "CLM-2026-04417", "page": 1, "quote": "Claim number: CLM-2026-04417"},
                              "date_of_loss": {"value": kp["date_of_loss"], "page": 1, "quote": "Date of loss: 08/15/2026"},
                              "amount_claimed": {"value": kp["amount_claimed"], "page": 1, "quote": f"Full amount claimed: {rcv}"},
                              "deductible": {"value": 2500.0, "page": 1, "quote": "Less deductible: $2,500.00"},
                              "date_signed": {"value": kp["date_signed"], "page": 1, "quote": "Date signed: 09/02/2026"}},
            "photos": {"photos": [{"file": p["file"], "room": p["room"], "damage": p["caption"]} for p in key["photos"]]},
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        props = set(body["output_config"]["format"]["schema"]["properties"])
        kind = next(k for k, s in SCHEMAS.items() if set(s["properties"]) == props)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse(self.answers[kind]))


class LiveModeTests(Tmp):
    def test_live_requests_and_a_full_run(self):
        mock = MockClaude(self.claim, self.key)
        client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(mock.handler)))
        s = pipeline.run(self.claim, live=True, out=self.tmp / "live", client=client)

        self.assertEqual(len(mock.requests), 5)  # four PDFs and one request for all photos
        for body in mock.requests:
            self.assertEqual(body["model"], "claude-opus-5-5")
            self.assertTrue(body["stream"])
            self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
            self.assertNotIn("thinking", body)  # adaptive by default on this model
        pdfs = [b for b in mock.requests if b["messages"][0]["content"][0]["type"] == "document"]
        self.assertEqual(len(pdfs), 4)
        self.assertEqual(pdfs[0]["messages"][0]["content"][0]["source"]["media_type"], "application/pdf")
        photo_req = next(b for b in mock.requests if b not in pdfs)
        self.assertEqual(sum(1 for c in photo_req["messages"][0]["content"] if c["type"] == "image"), 6)

        ev = json.loads((self.tmp / "live" / "evaluation.json").read_text())
        self.assertEqual(ev["planted"]["caught"], 7)
        self.assertEqual(ev["false_alarms"], [])
        self.assertEqual(s["source_check"]["scanned_unverifiable"], 6)  # read from the scan: shown for a person to confirm
        self.assertIn("tokens", s)


class SchemaTests(unittest.TestCase):
    def test_every_object_is_closed_and_fully_required(self):
        def walk(node):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(node.get("additionalProperties"), False, node)
                    self.assertEqual(set(node["required"]), set(node["properties"]))
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        for s in SCHEMAS.values():
            walk(s)


class McpTests(Tmp):
    def test_tools(self):
        from claims import mcp_server
        old = pipeline.RUNS
        pipeline.RUNS = self.tmp / "runs"
        try:
            s = mcp_server.process_claim_folder(str(self.claim))
            self.assertEqual(s["status"], "needs_review")
            issues = mcp_server.list_issues()
            self.assertEqual(issues["blocking"], 7)
            v = mcp_server.get_value("policy", "deductible")
            self.assertEqual((v["value"], v["page"]), (2500.0, 1))
            line = mcp_server.get_value("estimate", "line", line_no=9)
            self.assertIn("drywall", line["description"])
            self.assertTrue(mcp_server.approve_package("A. Reviewer")["preview"])
            self.assertFalse(mcp_server.approve_package("A. Reviewer", confirm=True)["approved"])
        finally:
            pipeline.RUNS = old


if __name__ == "__main__":
    unittest.main()
