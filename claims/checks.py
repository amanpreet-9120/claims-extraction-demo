"""
Checks in code: nothing reaches a carrier because the AI said so.

1. Source check: every extracted value must be found, word for word, on the page it claims to come from.
   Values read from a scanned page (no text layer) can't be proven by code, so they are marked for a person.
2. Maths: each line (qty x price + tax), each room subtotal, and the estimate's own summary page.
3. Across documents: one date of loss everywhere, inside the policy period; amount claimed vs the estimate;
   totals within the coverage limits; the deductible applied exactly once in the payments.
4. Photos: every damaged room has a photo, and no photo was taken before the loss.

Each problem becomes a finding with its sources (document, page, quote). High and medium findings stop the
package until a person has looked.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from claims.extract import page_texts

TOL = 0.02  # a cent or two of rounding is fine


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def money(v: float) -> str:
    return f"{v:,.2f}"


def value_forms(v: Any) -> List[str]:
    """Ways a value can be printed, so we can confirm the quote really contains it."""
    if v is None:
        return []
    if isinstance(v, bool):
        return [str(v).lower()]
    if isinstance(v, (int, float)):
        forms = {f"{v:,.2f}", f"{v:.2f}"}
        if float(v).is_integer():
            forms |= {f"{int(v):,}", str(int(v))}
        return sorted(forms)
    s = str(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        y, m, d = s.split("-")
        return [s, f"{m}/{d}/{y}", f"{int(m)}/{int(d)}/{y}"]
    return [s]


class Findings:
    def __init__(self):
        self.items: List[Dict[str, Any]] = []

    def add(self, check: str, severity: str, title: str, detail: str, sources: List[Dict[str, Any]]):
        self.items.append({"id": f"F{len(self.items) + 1:02d}", "check": check, "severity": severity, "title": title,
                           "detail": detail, "sources": sources,
                           "needs_person": severity in ("high", "medium")})


def src(doc: str, page: int, quote: str) -> Dict[str, Any]:
    return {"doc": doc, "page": page, "quote": quote}


# ---------------------------------------------------------------- 1. source check

def source_check(extraction: Dict[str, Any], folder: Path, f: Findings) -> Dict[str, Any]:
    docs = extraction["documents"]
    texts = {name: [norm(t) for t in page_texts(folder / f"{name}.pdf")]
             for name in ("estimate", "policy", "adjuster_report", "proof_of_loss")}
    stats = {"checked": 0, "verified": 0, "not_found": 0, "scanned_unverifiable": 0, "missing": 0}
    unsupported: List[Dict[str, Any]] = []

    def verify(doc: str, label: str, value: Any, page: int, quote: str, numbers: Optional[List[Any]] = None):
        if value is None:
            stats["missing"] += 1
            return
        stats["checked"] += 1
        pages = texts[doc]
        if not (1 <= page <= len(pages)):
            unsupported.append(src(doc, page, quote) | {"field": label, "why": f"page {page} doesn't exist"})
            stats["not_found"] += 1
            return
        if not pages[page - 1]:  # scanned page: code has nothing to compare against
            stats["scanned_unverifiable"] += 1
            return
        q = norm(quote)
        found = bool(q) and q in pages[page - 1]
        contains = all(any(norm(form) in q for form in value_forms(v)) for v in (numbers if numbers is not None else [value]))
        if found and contains:
            stats["verified"] += 1
        else:
            stats["not_found"] += 1
            unsupported.append(src(doc, page, quote) | {"field": label,
                               "why": "quote not on that page" if not found else "value not in the quote"})

    e = docs["estimate"]
    for key in ("claim_no", "insured", "date_of_loss"):
        if key in e:
            verify("estimate", f"estimate.{key}", e[key]["value"], e[key]["page"], e[key]["quote"])
    for ln in e.get("line_items", []):
        verify("estimate", f"estimate line {ln['no']}", ln["rcv"], ln["page"], ln["quote"],
               [ln["qty"], ln["unit_price"], ln["tax"], ln["rcv"], ln["depreciation"], ln["acv"]])
    for rt in e.get("room_totals", []):
        verify("estimate", f"estimate totals {rt['room']}", rt["rcv"], rt["page"], rt["quote"],
               [rt["rcv"], rt["depreciation"], rt["acv"]])
    for key, fld in e.get("summary", {}).items():
        verify("estimate", f"estimate summary {key}", fld["value"], fld["page"], fld["quote"])
    for doc in ("policy", "adjuster_report", "proof_of_loss"):
        for key, fld in docs[doc].items():
            if isinstance(fld, dict) and "quote" in fld:
                verify(doc, f"{doc}.{key}", fld["value"], fld["page"], fld["quote"])

    for u in unsupported:
        f.add("source", "high", f"Not found in the source: {u['field']}",
              f"The extracted value could not be matched to the document ({u['why']}). It is left out of the package.",
              [src(u["doc"], u["page"], u["quote"])])
    pol = docs["proof_of_loss"]
    if pol.get("_unreadable"):
        f.add("scanned", "medium", "Scanned proof of loss could not be read",
              pol["_unreadable"] + " A person must read it and confirm the date of loss and the amount claimed.",
              [src("proof_of_loss", 1, "")])
    elif stats["scanned_unverifiable"]:
        f.add("scanned", "low", "Values read from a scanned page",
              f"{stats['scanned_unverifiable']} values on the proof of loss were read from a scan, so code can't match "
              "them to a text layer. Shown with the page for a person to confirm at sign-off.", [src("proof_of_loss", 1, "")])
    stats["unsupported"] = unsupported
    return stats


# ---------------------------------------------------------------- 2. maths inside the estimate

def estimate_math(e: Dict[str, Any], f: Findings) -> None:
    lines = e.get("line_items", [])
    for ln in lines:
        expect = round(ln["qty"] * ln["unit_price"] + ln["tax"], 2)
        if abs(expect - ln["rcv"]) > TOL:
            f.add("line_math", "high", f"Line {ln['no']} doesn't add up ({ln['room']})",
                  f"{ln['qty']:g} {ln['unit']} x ${money(ln['unit_price'])} + tax ${money(ln['tax'])} = ${money(expect)}, "
                  f"but the estimate says ${money(ln['rcv'])} (${money(ln['rcv'] - expect)} more).",
                  [src("estimate", ln["page"], ln["quote"])])
        if abs(ln["rcv"] - ln["depreciation"] - ln["acv"]) > TOL:
            f.add("line_math", "high", f"Line {ln['no']}: RCV minus depreciation isn't the ACV",
                  f"${money(ln['rcv'])} - ${money(ln['depreciation'])} should be ${money(ln['rcv'] - ln['depreciation'])}, "
                  f"the estimate says ${money(ln['acv'])}.", [src("estimate", ln["page"], ln["quote"])])

    by_room: Dict[str, List[Dict]] = defaultdict(list)
    for ln in lines:
        by_room[ln["room"]].append(ln)
    for rt in e.get("room_totals", []):
        for key, label in (("rcv", "RCV"), ("acv", "ACV"), ("depreciation", "depreciation")):
            total = round(sum(ln[key] for ln in by_room.get(rt["room"], [])), 2)
            if abs(total - rt[key]) > TOL:
                f.add("room_subtotal", "high", f"{rt['room']} {label} subtotal doesn't match its lines",
                      f"The {len(by_room.get(rt['room'], []))} lines add up to ${money(total)}, the subtotal says "
                      f"${money(rt[key])} (${money(rt[key] - total)} more).", [src("estimate", rt["page"], rt["quote"])])
                break  # one finding per room

    seen: Dict[tuple, Dict] = {}
    for ln in lines:
        k = (ln["room"], ln["code"], ln["qty"], ln["unit_price"])
        if k in seen:
            first = seen[k]
            f.add("duplicate_line", "medium", f"Possible duplicate: lines {first['no']} and {ln['no']} ({ln['room']})",
                  f"Same item, quantity and price twice: {ln['description']}, {ln['qty']:g} {ln['unit']}. "
                  f"If it is a duplicate the estimate is ${money(ln['rcv'])} too high.",
                  [src("estimate", first["page"], first["quote"]), src("estimate", ln["page"], ln["quote"])])
        seen.setdefault(k, ln)

    s = {k: v["value"] for k, v in e.get("summary", {}).items() if v["value"] is not None}
    if {"line_item_total", "sales_tax", "overhead", "profit", "rcv", "depreciation", "acv", "net_claim", "deductible"} <= set(s):
        checks = [
            ("RCV", s["line_item_total"] + s["sales_tax"] + s["overhead"] + s["profit"], s["rcv"], "rcv"),
            ("ACV", s["rcv"] - s["depreciation"], s["acv"], "acv"),
            ("Net claim", s["acv"] - s["deductible"], s["net_claim"], "net_claim"),
        ]
        rooms_rcv = sum(rt["rcv"] for rt in e.get("room_totals", []))
        checks.append(("Line item total", rooms_rcv - s["sales_tax"], s["line_item_total"], "line_item_total"))
        for label, expect, got, key in checks:
            if abs(expect - got) > TOL:
                fld = e["summary"][key]
                f.add("summary_math", "high", f"Summary: {label} doesn't add up",
                      f"Should be ${money(expect)}, the summary says ${money(got)}.", [src("estimate", fld["page"], fld["quote"])])


# ---------------------------------------------------------------- 3. across documents

def _d(fld: Optional[Dict]) -> Optional[str]:
    return fld["value"] if fld and fld.get("value") else None


def cross_documents(docs: Dict[str, Any], f: Findings) -> None:
    e, pol, rep, pof = docs["estimate"], docs["policy"], docs["adjuster_report"], docs["proof_of_loss"]
    dates = [(name, fld) for name, fld in (("estimate", e.get("date_of_loss")), ("adjuster_report", rep.get("date_of_loss")),
                                           ("proof_of_loss", pof.get("date_of_loss"))) if _d(fld)]
    values = {fld["value"] for _, fld in dates}
    if len(values) > 1:
        counts = defaultdict(list)
        for name, fld in dates:
            counts[fld["value"]].append(name)
        majority = max(counts, key=lambda v: len(counts[v]))
        odd = [n for n, fld in dates if fld["value"] != majority]
        f.add("date_mismatch", "high", "Date of loss doesn't match across documents",
              f"{', '.join(n.replace('_', ' ') for n in odd)} says {', '.join(fld['value'] for n, fld in dates if n in odd)}; "
              f"the others say {majority}. The carrier will reject a package with two dates of loss.",
              [src(n, fld["page"], fld["quote"]) for n, fld in dates])
    start, end = _d(pol.get("policy_start")), _d(pol.get("policy_end"))
    for name, fld in dates:
        if start and end and not (start <= fld["value"] < end):
            f.add("coverage", "high", "Date of loss is outside the policy period",
                  f"{fld['value']} is not between {start} and {end}.", [src(name, fld["page"], fld["quote"])])

    s = e.get("summary", {})
    rcv = s.get("rcv", {}).get("value")
    claimed = pof.get("amount_claimed", {}).get("value") if isinstance(pof.get("amount_claimed"), dict) else None
    if rcv is not None and claimed is not None and abs(rcv - claimed) > TOL:
        f.add("amount_mismatch", "medium", "Amount claimed differs from the estimate",
              f"Proof of loss claims ${money(claimed)}; the estimate's replacement cost is ${money(rcv)}.",
              [src("proof_of_loss", pof["amount_claimed"]["page"], pof["amount_claimed"]["quote"]),
               src("estimate", s["rcv"]["page"], s["rcv"]["quote"])])

    ded = pol.get("deductible", {}).get("value")
    est_ded = s.get("deductible", {}).get("value")
    if ded is not None and est_ded is not None and abs(ded - est_ded) > TOL:
        f.add("deductible", "high", "Estimate uses a different deductible from the policy",
              f"Policy ${money(ded)}, estimate ${money(est_ded)}.",
              [src("policy", pol["deductible"]["page"], pol["deductible"]["quote"]), src("estimate", s["deductible"]["page"], s["deductible"]["quote"])])

    by_cov: Dict[str, float] = defaultdict(float)
    for ln in e.get("line_items", []):
        by_cov[ln["coverage"]] += ln["rcv"]
    for cov, key in (("A", "coverage_a"), ("B", "coverage_b")):
        limit = pol.get(key, {}).get("value")
        if limit is not None and by_cov.get(cov, 0) > limit:
            f.add("coverage", "high", f"Coverage {cov} items exceed the limit",
                  f"${money(by_cov[cov])} against a limit of ${money(limit)}.", [src("policy", pol[key]["page"], pol[key]["quote"])])

    acv = s.get("acv", {}).get("value")
    pays = docs.get("payments", [])
    if acv is not None and ded is not None and pays:
        expected = round(acv - ded, 2)
        paid = round(sum(p["amount"] for p in pays), 2)
        diff = round(expected - paid, 2)
        ded_rows = [p for p in pays if "deductible" in p["description"].lower() and p["amount"] < 0]
        less_ded = [p for p in pays if "less deductible" in p["description"].lower()]
        rows = [src("payments", p["row"], f"{p['date']}, {p['description']}, {money(p['amount'])}") for p in pays]
        if abs(diff - ded) <= TOL and ded_rows and less_ded:
            f.add("deductible_twice", "high", "Deductible taken twice in the payments",
                  f"The ACV payment already has the ${money(ded)} deductible taken off, and the ledger charges it again "
                  f"as its own line. The insured is underpaid by ${money(diff)}.", rows)
        elif diff > TOL:
            f.add("underpaid", "high", "Payments are less than ACV minus the deductible",
                  f"Expected ${money(expected)}, paid ${money(paid)}: ${money(diff)} short.", rows)
        elif diff < -TOL:
            f.add("overpaid", "medium", "Payments are more than ACV minus the deductible",
                  f"Expected ${money(expected)}, paid ${money(paid)}: ${money(-diff)} over.", rows)


# ---------------------------------------------------------------- 4. photos

def photo_checks(docs: Dict[str, Any], f: Findings) -> None:
    photos = docs.get("photos", [])
    loss = next((fld["value"] for fld in (docs["estimate"].get("date_of_loss"), docs["adjuster_report"].get("date_of_loss"))
                 if fld and fld.get("value")), None)
    rooms_with_photos = {p["room"] for p in photos if p.get("room")}
    lines_by_room: Dict[str, List] = defaultdict(list)
    for ln in docs["estimate"].get("line_items", []):
        lines_by_room[ln["room"]].append(ln)
    for room, lns in lines_by_room.items():
        if room not in rooms_with_photos:
            f.add("missing_photo", "medium", f"No photo of the {room}",
                  f"The estimate has {len(lns)} lines (${money(sum(l['rcv'] for l in lns))}) for the {room} but no photo "
                  "shows it. Carriers usually ask for photo support before paying.",
                  [src("estimate", lns[0]["page"], lns[0]["quote"])])
    for p in photos:
        if loss and p.get("taken") and p["taken"] < loss:
            f.add("photo_before_loss", "high", f"Photo taken before the loss: {p['file']}",
                  f"Taken {p['taken']}, but the date of loss is {loss}. It may show damage that was already there.",
                  [src("photos", 0, p["file"])])
        if not p.get("room"):
            f.add("photo_room", "low", f"Couldn't tell which room {p['file']} shows",
                  "A person should label it before it goes into the package.", [src("photos", 0, p["file"])])


def run_checks(extraction: Dict[str, Any], folder: Path) -> Dict[str, Any]:
    f = Findings()
    stats = source_check(extraction, Path(folder), f)
    # Only values that passed the source check feed the maths (a value we can't find is not used).
    bad = {(u["doc"], u["page"], u["quote"]) for u in stats["unsupported"]}
    docs = extraction["documents"]
    clean = dict(docs)
    clean["estimate"] = dict(docs["estimate"])
    clean["estimate"]["line_items"] = [ln for ln in docs["estimate"].get("line_items", [])
                                       if ("estimate", ln["page"], ln["quote"]) not in bad]
    estimate_math(clean["estimate"], f)
    cross_documents(clean, f)
    photo_checks(clean, f)
    blocking = [x for x in f.items if x["needs_person"]]
    return {"source_check": {k: v for k, v in stats.items() if k != "unsupported"}, "findings": f.items,
            "status": "needs_review" if blocking else "ready_to_approve", "blocking": len(blocking)}
