"""
Extraction: turn each document in a claim folder into structured data where every value carries its source.

Every extracted field is {"value", "page", "quote"}: the value, the 1-based page it came from, and the exact text
on that page that contains it. The checks in checks.py then prove each quote really is on that page.

Two extractors produce the same shape:
    LiveExtractor     Claude (claude-opus-5-5) reads each PDF and photo directly; structured outputs guarantee
                      the JSON matches the schema. Needs ANTHROPIC_API_KEY (or another Claude credential).
    OfflineExtractor  A rule-based parser of the PDF text layer, so the demo runs with no API key. It cannot read
                      the scanned proof of loss (no text layer) and says so; that page is then left to a person.

Payments come from a CSV and photo dates from EXIF: both are read by code, no AI needed.
"""
from __future__ import annotations

import base64
import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image
from pypdf import PdfReader

MODEL = "claude-opus-5-5"


# ---------------------------------------------------------------- helpers shared by both extractors

def page_texts(pdf: Path) -> List[str]:
    """Text layer of each page ('' for a scanned page with no text)."""
    return [(p.extract_text() or "") for p in PdfReader(str(pdf)).pages]


def field(value: Any, page: int = 0, quote: str = "") -> Dict[str, Any]:
    return {"value": value, "page": page, "quote": quote}


def num(s: str) -> float:
    s = s.strip().replace(",", "").replace("$", "")
    neg = s.startswith("(") and s.endswith(")")
    return -float(s.strip("()")) if neg else float(s)


def iso(mdy: str) -> str:
    return datetime.strptime(mdy.strip(), "%m/%d/%Y").date().isoformat()


def read_payments(path: Path) -> List[Dict[str, Any]]:
    with open(path, newline="") as f:
        return [{"row": i, "date": r["date"], "payee": r["payee"], "description": r["description"],
                 "amount": num(r["amount"])} for i, r in enumerate(csv.DictReader(f), 2)]  # row 1 is the header


def photo_meta(path: Path) -> Dict[str, Any]:
    with Image.open(path) as img:
        exif = img.getexif()
    taken = exif.get(0x0132) or ""
    return {"file": path.name, "taken": taken[:10].replace(":", "-") if taken else None,
            "caption_exif": exif.get(0x010E) or ""}


ROOMS = ["Roof", "Kitchen", "Living Room", "Master Bedroom", "Hallway", "Fence"]


def room_from_text(text: str) -> Optional[str]:
    t = text.lower()
    for room in ROOMS:
        if room.lower() in t or (room == "Living Room" and "living" in t) or (room == "Master Bedroom" and "bedroom" in t):
            return room
    return None


# ---------------------------------------------------------------- offline: rule-based parser of the text layer

LINE_RE = re.compile(r"^\s*(\d+)\s+([A-Z]{3}\s\S+)\s+(.+?)\s+([\d,]+\.\d{2})\s+([A-Z]{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
                     r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$")
TOTAL_RE = re.compile(r"^\s*Totals:\s+(.+?)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$")
ROOM_RE = re.compile(r"^(.+?)\s+-\s+(Dwelling|Other Structures) \(Coverage ([AB])\)")


class OfflineExtractor:
    mode = "offline"
    label = "Offline: rule-based parser of the PDF text layer (no AI). Scanned pages can't be read in this mode."

    def __init__(self):
        self.calls: List[Dict[str, Any]] = []

    def estimate(self, pdf: Path) -> Dict[str, Any]:
        pages = page_texts(pdf)
        out: Dict[str, Any] = {"line_items": [], "room_totals": [], "summary": {}}
        room, cov = None, None
        for p, text in enumerate(pages, 1):
            for raw in text.splitlines():
                line = raw.rstrip()
                if m := re.search(r"Claim (CLM-[\d-]+)", line):
                    out.setdefault("claim_no", field(m.group(1), p, m.group(0)))
                if m := re.search(r"Insured: ([^|]+?)\s+\|", line):
                    out.setdefault("insured", field(m.group(1).strip(), p, m.group(0).rstrip(" |")))
                if m := re.match(r"Date of loss: (\d\d/\d\d/\d{4})", line):
                    out["date_of_loss"] = field(iso(m.group(1)), p, m.group(0))
                if m := ROOM_RE.match(line):
                    room, cov = m.group(1).strip(), m.group(3)
                    continue
                if m := LINE_RE.match(line):
                    g = m.groups()
                    out["line_items"].append({"no": int(g[0]), "room": room, "coverage": cov, "code": g[1],
                                              "description": g[2].strip(), "qty": num(g[3]), "unit": g[4],
                                              "unit_price": num(g[5]), "tax": num(g[6]), "rcv": num(g[7]),
                                              "depreciation": num(g[8]), "acv": num(g[9]), "page": p, "quote": line.strip()})
                    continue
                if m := TOTAL_RE.match(line):
                    out["room_totals"].append({"room": m.group(1).strip(), "rcv": num(m.group(2)),
                                               "depreciation": num(m.group(3)), "acv": num(m.group(4)),
                                               "page": p, "quote": line.strip()})
                    continue
                for key, label in (("line_item_total", "Line Item Total"), ("sales_tax", "Material Sales Tax"),
                                   ("overhead", "Overhead (10%)"), ("profit", "Profit (10%)"),
                                   ("rcv", "Replacement Cost Value"), ("depreciation", "Less Depreciation"),
                                   ("acv", "Actual Cash Value"), ("deductible", "Less Deductible"), ("net_claim", "Net Claim")):
                    if line.startswith(label + " "):
                        v = abs(num(line[len(label):]))
                        out["summary"][key] = field(v, p, line.strip())
        self.calls.append({"document": pdf.name, "how": "text layer parser", "pages": len(pages)})
        return out

    def policy(self, pdf: Path) -> Dict[str, Any]:
        pages = page_texts(pdf)
        out: Dict[str, Any] = {}
        pats = {
            "policy_no": (r"Policy number: (\S+)", str),
            "insured": (r"Named insured: (.+)", str),
            "property": (r"Residence premises: (.+)", str),
            "policy_start": (r"Policy period: (\d\d/\d\d/\d{4})", iso),
            "policy_end": (r"Policy period: \d\d/\d\d/\d{4} to (\d\d/\d\d/\d{4})", iso),
            "coverage_a": (r"Coverage A - Dwelling: \$([\d,.]+)", num),
            "coverage_b": (r"Coverage B - Other Structures: \$([\d,.]+)", num),
            "coverage_c": (r"Coverage C - Personal Property: \$([\d,.]+)", num),
            "coverage_d": (r"Coverage D - Loss of Use: \$([\d,.]+)", num),
            "deductible": (r"All perils deductible: \$([\d,.]+)", num),
        }
        for p, text in enumerate(pages, 1):
            for line in text.splitlines():
                for key, (pat, conv) in pats.items():
                    if key not in out and (m := re.search(pat, line)):
                        out[key] = field(conv(m.group(1).strip()), p, line.strip())
        self.calls.append({"document": pdf.name, "how": "text layer parser", "pages": len(pages)})
        return out

    def adjuster_report(self, pdf: Path) -> Dict[str, Any]:
        pages = page_texts(pdf)
        out: Dict[str, Any] = {}
        for p, text in enumerate(pages, 1):
            flat = " ".join(text.split())
            if m := re.search(r"Date of loss: (\d\d/\d\d/\d{4})", flat):
                out.setdefault("date_of_loss", field(iso(m.group(1)), p, m.group(0)))
            if m := re.search(r"Cause of loss: ([^.]+)\.", flat):
                out.setdefault("cause_of_loss", field(m.group(1), p, m.group(0)))
            if m := re.search(r"Date inspected: (\d\d/\d\d/\d{4})", flat):
                out.setdefault("date_inspected", field(iso(m.group(1)), p, m.group(0)))
        self.calls.append({"document": pdf.name, "how": "text layer parser", "pages": len(pages)})
        return out

    def proof_of_loss(self, pdf: Path) -> Dict[str, Any]:
        pages = page_texts(pdf)
        self.calls.append({"document": pdf.name, "how": "text layer parser", "pages": len(pages),
                           "note": "no text layer: scanned image"})
        empty = field(None)
        return {k: dict(empty) for k in ("policy_no", "claim_no", "date_of_loss", "amount_claimed", "deductible", "date_signed")} | \
               {"_unreadable": "Scanned page with no text layer. The offline parser can't read it; live mode reads it with Claude's vision."}

    def photos(self, folder: Path) -> List[Dict[str, Any]]:
        out = []
        for path in sorted(folder.glob("*.jpg")):
            meta = photo_meta(path)
            out.append({**meta, "room": room_from_text(meta["caption_exif"]), "damage": meta["caption_exif"],
                        "how": "EXIF caption and date"})
        self.calls.append({"document": "photos/", "how": "EXIF metadata", "files": len(out)})
        return out


# ---------------------------------------------------------------- live: Claude reads the documents

def _f(kind: Dict[str, Any]) -> Dict[str, Any]:
    """Schema for one sourced field."""
    return {"type": "object", "additionalProperties": False, "required": ["value", "page", "quote"],
            "properties": {"value": {"anyOf": [kind, {"type": "null"}]}, "page": {"type": "integer"},
                           "quote": {"type": "string"}}}


S, N, D = {"type": "string"}, {"type": "number"}, {"type": "string", "format": "date"}


def _obj(props: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


SCHEMAS: Dict[str, Dict[str, Any]] = {
    "estimate": _obj({
        "claim_no": _f(S), "insured": _f(S), "date_of_loss": _f(D),
        "line_items": {"type": "array", "items": _obj({
            "no": {"type": "integer"}, "room": S, "coverage": {"type": "string", "enum": ["A", "B"]}, "code": S,
            "description": S, "qty": N, "unit": S, "unit_price": N, "tax": N, "rcv": N, "depreciation": N, "acv": N,
            "page": {"type": "integer"}, "quote": S})},
        "room_totals": {"type": "array", "items": _obj({
            "room": S, "rcv": N, "depreciation": N, "acv": N, "page": {"type": "integer"}, "quote": S})},
        "summary": _obj({k: _f(N) for k in ("line_item_total", "sales_tax", "overhead", "profit", "rcv",
                                             "depreciation", "acv", "deductible", "net_claim")}),
    }),
    "policy": _obj({"policy_no": _f(S), "insured": _f(S), "property": _f(S), "policy_start": _f(D), "policy_end": _f(D),
                    "coverage_a": _f(N), "coverage_b": _f(N), "coverage_c": _f(N), "coverage_d": _f(N),
                    "deductible": _f(N)}),
    "adjuster_report": _obj({"date_of_loss": _f(D), "cause_of_loss": _f(S), "date_inspected": _f(D)}),
    "proof_of_loss": _obj({"policy_no": _f(S), "claim_no": _f(S), "date_of_loss": _f(D), "amount_claimed": _f(N),
                           "deductible": _f(N), "date_signed": _f(D)}),
    "photos": _obj({"photos": {"type": "array", "items": _obj({
        "file": S, "room": {"type": "string", "enum": ROOMS + ["Unknown"]}, "damage": S})}}),
}

SYSTEM = """You extract data from property insurance claim documents for a claims firm. Your output is checked by code \
and then reviewed by a person before anything goes to a carrier, so accuracy matters more than completeness.

Rules:
- Copy values exactly as printed. Never correct, recalculate or round a number, even if it looks wrong: the checks \
downstream exist to catch the document's own mistakes, and they can only do that if you report what is printed.
- Every field has "page" (1-based page number in the PDF) and "quote": the exact text from that page that contains \
the value, copied character for character (keep the document's own spacing out; single spaces are fine). For an \
estimate line item, the quote is the whole printed line.
- Dates go in "value" as YYYY-MM-DD; the quote keeps the date as printed.
- Money and quantities go in "value" as plain numbers (no commas or currency symbols). Amounts printed in brackets \
like (2,500.00) are deductions: report the positive number.
- If a value is not in the document, set "value" to null, "page" to 0 and "quote" to "". Never guess.
- List every estimate line item, including lines that look like duplicates, and every room total, in document order."""

PROMPTS = {
    "estimate": "This is a contractor's property estimate. Extract the claim header, every line item (with its room and "
                "coverage A = Dwelling or B = Other Structures from the room heading), every 'Totals:' line per room, "
                "and the summary page.",
    "policy": "These are the policy declarations. Extract the policy number, insured, residence premises, policy period, "
              "the limits for Coverages A to D and the deductible.",
    "adjuster_report": "This is the field adjuster's report. Extract the date of loss, the cause of loss and the date inspected.",
    "proof_of_loss": "This is a scanned, hand-filled sworn statement in proof of loss. Read the handwriting carefully. "
                     "Extract the policy number, claim number, date of loss, the full amount claimed, the deductible and "
                     "the date signed. The quote is the text as you read it on the page.",
    "photos": "These are damage photos from the claim, each preceded by its file name. For each photo give the file name, "
              "the room it shows (one of the listed rooms, or Unknown) and a one-sentence description of the visible damage.",
}


class LiveExtractor:
    mode = "live"
    label = f"Live: Claude ({MODEL}) reads each PDF and photo; structured outputs keep the JSON to the schema."

    def __init__(self, client=None, model: str = MODEL):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.client, self.model = client, model
        self.calls: List[Dict[str, Any]] = []

    def _ask(self, kind: str, content: List[Dict[str, Any]], label: str) -> Dict[str, Any]:
        started = time.time()
        with self.client.messages.stream(
            model=self.model,
            max_tokens=64000,
            system=SYSTEM,
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMAS[kind]}},
            messages=[{"role": "user", "content": content + [{"type": "text", "text": PROMPTS[kind]}]}],
        ) as stream:
            msg = stream.get_final_message()
        if msg.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"{label}: Claude stopped with {msg.stop_reason}; nothing was extracted")
        text = next(b.text for b in msg.content if b.type == "text")
        self.calls.append({"document": label, "how": f"Claude {self.model}", "seconds": round(time.time() - started, 1),
                           "input_tokens": msg.usage.input_tokens, "output_tokens": msg.usage.output_tokens})
        return json.loads(text)

    def _pdf(self, kind: str, pdf: Path) -> Dict[str, Any]:
        data = base64.standard_b64encode(pdf.read_bytes()).decode()
        return self._ask(kind, [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}}],
                         pdf.name)

    def estimate(self, pdf: Path) -> Dict[str, Any]:
        return self._pdf("estimate", pdf)

    def policy(self, pdf: Path) -> Dict[str, Any]:
        return self._pdf("policy", pdf)

    def adjuster_report(self, pdf: Path) -> Dict[str, Any]:
        return self._pdf("adjuster_report", pdf)

    def proof_of_loss(self, pdf: Path) -> Dict[str, Any]:
        return self._pdf("proof_of_loss", pdf)

    def photos(self, folder: Path) -> List[Dict[str, Any]]:
        paths = sorted(folder.glob("*.jpg"))
        content: List[Dict[str, Any]] = []
        for path in paths:
            content.append({"type": "text", "text": f"File: {path.name}"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": base64.standard_b64encode(path.read_bytes()).decode()}})
        seen = {p["file"]: p for p in self._ask("photos", content, "photos/")["photos"]}
        out = []
        for path in paths:
            meta, ai = photo_meta(path), seen.get(path.name, {})
            room = ai.get("room")
            out.append({**meta, "room": None if room in (None, "Unknown") else room, "damage": ai.get("damage", ""),
                        "how": "Claude vision for room and damage; EXIF for the date"})
        return out


# ---------------------------------------------------------------- run one claim folder

def extract_claim(folder: Path, extractor) -> Dict[str, Any]:
    folder = Path(folder)
    docs = {
        "estimate": extractor.estimate(folder / "estimate.pdf"),
        "policy": extractor.policy(folder / "policy.pdf"),
        "adjuster_report": extractor.adjuster_report(folder / "adjuster_report.pdf"),
        "proof_of_loss": extractor.proof_of_loss(folder / "proof_of_loss.pdf"),
        "photos": extractor.photos(folder / "photos"),
        "payments": read_payments(folder / "payments.csv"),
    }
    return {"mode": extractor.mode, "how": extractor.label, "documents": docs, "calls": extractor.calls}
