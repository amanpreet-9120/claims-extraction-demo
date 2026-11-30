"""
The carrier-ready claim package: every figure footnoted to the document, page and exact text it came from.

Only values that passed the source check are used. Until every blocking finding is resolved and a person
approves, the package is marked DRAFT and lists what must be fixed first.
"""
from __future__ import annotations

import html
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional

DOC_NAMES = {"estimate": "Contractor estimate", "policy": "Policy declarations", "adjuster_report": "Adjuster report",
             "proof_of_loss": "Proof of loss (scanned)", "payments": "Payment ledger", "photos": "Photos"}


def esc(v: Any) -> str:
    return html.escape(str(v if v is not None else ""))


def money(v: Optional[float]) -> str:
    return "" if v is None else (f"−${-v:,.2f}" if v < 0 else f"${v:,.2f}")


class Notes:
    """Numbered source footnotes."""

    def __init__(self):
        self.items: List[Dict[str, Any]] = []

    def ref(self, doc: str, page: int, quote: str) -> str:
        """A placeholder; numbers are assigned in reading order by renumber() once the page is built."""
        key = (doc, page, quote)
        for i, n in enumerate(self.items):
            if (n["doc"], n["page"], n["quote"]) == key:
                return f"\x00{i}\x00"
        self.items.append({"doc": doc, "page": page, "quote": quote})
        return f"\x00{len(self.items) - 1}\x00"

    def renumber(self, body: str) -> str:
        order: Dict[int, int] = {}
        for m in re.finditer(r"\x00(\d+)\x00", body):
            order.setdefault(int(m.group(1)), len(order) + 1)
        self.items = [self.items[i] for i in sorted(order, key=order.get)]
        return re.sub(r"\x00(\d+)\x00", lambda m: f'<sup><a href="#n{order[int(m.group(1))]}">[{order[int(m.group(1))]}]</a></sup>', body)

    def fld(self, doc: str, fld: Optional[Dict], fmt=lambda v: esc(v)) -> str:
        if not fld or fld.get("value") is None:
            return '<span class="gap">not read</span>'
        return fmt(fld["value"]) + self.ref(doc, fld["page"], fld["quote"])


def build_package(extraction: Dict[str, Any], checks: Dict[str, Any], approval: Optional[Dict[str, Any]] = None) -> str:
    d = extraction["documents"]
    e, pol, rep, pof = d["estimate"], d["policy"], d["adjuster_report"], d["proof_of_loss"]
    n = Notes()
    blocking = [f for f in checks["findings"] if f["needs_person"]]
    approved = bool(approval and approval.get("approved"))
    if approved:
        status = f'<div class="status ok">Approved by {esc(approval["by"])} on {esc(approval["at"][:10])}. Ready to submit.</div>'
    elif blocking:
        status = (f'<div class="status hold">DRAFT · not ready to submit. {len(blocking)} issue{"s" if len(blocking) != 1 else ""} '
                  'below must be resolved by a person first.</div>')
    else:
        status = '<div class="status wait">DRAFT · all checks passed. Waiting for a person to approve.</div>'

    s = e.get("summary", {})
    by_cov: Dict[str, Dict[str, float]] = defaultdict(lambda: {"rcv": 0.0, "dep": 0.0, "acv": 0.0, "lines": 0})
    for ln in e.get("line_items", []):
        c = by_cov[ln["coverage"]]
        c["rcv"] += ln["rcv"]; c["dep"] += ln["depreciation"]; c["acv"] += ln["acv"]; c["lines"] += 1
    limits = {"A": pol.get("coverage_a"), "B": pol.get("coverage_b")}
    cov_rows = "".join(
        f"<tr><td>Coverage {k} · {'Dwelling' if k == 'A' else 'Other Structures'}</td><td class=r>{c['lines']}</td>"
        f"<td class=r>{money(c['rcv'])}</td><td class=r>{money(c['dep'])}</td><td class=r>{money(c['acv'])}</td>"
        f"<td class=r>{n.fld('policy', limits[k], money)}</td></tr>" for k, c in sorted(by_cov.items()))

    pays = d.get("payments", [])
    pay_rows = "".join(f"<tr><td>{esc(p['date'])}</td><td>{esc(p['description'])}</td><td class=r>{money(p['amount'])}"
                       f"{n.ref('payments', p['row'], p['description'])}</td></tr>" for p in pays)
    acv, ded = (s.get("acv") or {}).get("value"), (pol.get("deductible") or {}).get("value")
    expected = round(acv - ded, 2) if acv is not None and ded is not None else None
    paid = round(sum(p["amount"] for p in pays), 2)

    issues = "".join(
        f'<li class="{esc(f["severity"])}"><b>{esc(f["title"])}</b> <span class="sev">{esc(f["severity"])}</span><br>{esc(f["detail"])}'
        + "".join(n.ref(x["doc"], x["page"], x["quote"]) for x in f["sources"] if x["quote"]) + "</li>"
        for f in checks["findings"])

    photos = "".join(f"<tr><td>{esc(p['file'])}</td><td>{esc(p.get('room') or '?')}</td><td>{esc(p.get('taken') or '?')}</td>"
                     f"<td>{esc(p.get('damage') or '')}</td></tr>" for p in d.get("photos", []))

    sc = checks["source_check"]
    body = n.renumber(f"""
<header><div><div class="k">Claim package · {esc(DOC_NAMES['estimate'])}, policy, report, proof of loss, photos, payments</div>
<h1>Claim {n.fld('estimate', e.get('claim_no'))}</h1></div>{status}</header>

<section><h2>Claim details</h2><table class="kv">
<tr><th>Insured</th><td>{n.fld('policy', pol.get('insured'))}</td></tr>
<tr><th>Property</th><td>{n.fld('policy', pol.get('property'))}</td></tr>
<tr><th>Policy</th><td>{n.fld('policy', pol.get('policy_no'))}, {n.fld('policy', pol.get('policy_start'))} to {n.fld('policy', pol.get('policy_end'))}</td></tr>
<tr><th>Date of loss</th><td>{n.fld('adjuster_report', rep.get('date_of_loss'))} (adjuster) · {n.fld('estimate', e.get('date_of_loss'))} (estimate) · {n.fld('proof_of_loss', pof.get('date_of_loss'))} (proof of loss)</td></tr>
<tr><th>Cause of loss</th><td>{n.fld('adjuster_report', rep.get('cause_of_loss'))}</td></tr>
<tr><th>Inspected</th><td>{n.fld('adjuster_report', rep.get('date_inspected'))}</td></tr>
</table></section>

<section><h2>Estimate by coverage</h2><table>
<tr><th>Coverage</th><th class=r>Lines</th><th class=r>RCV</th><th class=r>Depreciation</th><th class=r>ACV</th><th class=r>Policy limit</th></tr>
{cov_rows}</table>
<table class="kv narrow">
<tr><th>Replacement cost value</th><td class=r>{n.fld('estimate', s.get('rcv'), money)}</td></tr>
<tr><th>Less depreciation</th><td class=r>{n.fld('estimate', s.get('depreciation'), money)}</td></tr>
<tr><th>Actual cash value</th><td class=r>{n.fld('estimate', s.get('acv'), money)}</td></tr>
<tr><th>Less deductible (policy)</th><td class=r>{n.fld('policy', pol.get('deductible'), money)}</td></tr>
<tr><th>Net claim (estimate)</th><td class=r>{n.fld('estimate', s.get('net_claim'), money)}</td></tr>
<tr><th>Amount claimed (proof of loss)</th><td class=r>{n.fld('proof_of_loss', pof.get('amount_claimed'), money)}</td></tr>
</table></section>

<section><h2>Payments reconciliation</h2><table>
<tr><th>Date</th><th>Payment</th><th class=r>Amount</th></tr>{pay_rows}
<tr class="tot"><td></td><td>Total paid</td><td class=r>{money(paid)}</td></tr>
<tr class="tot"><td></td><td>Owed at ACV (ACV less one deductible)</td><td class=r>{money(expected)}</td></tr>
<tr class="tot"><td></td><td>Difference</td><td class=r>{money(None if expected is None else round(expected - paid, 2))}</td></tr>
</table></section>

<section><h2>Issues to resolve before submission</h2>
{'<ul class="issues">' + issues + '</ul>' if issues else '<p>None.</p>'}</section>

<section><h2>Photo log</h2><table><tr><th>File</th><th>Room</th><th>Taken</th><th>Damage shown</th></tr>{photos}</table></section>

<section><h2>Sources</h2><p class="small">Every figure above links to the document, page and exact text it was read from.
{sc['verified']} of {sc['checked']} values were matched word for word to the document's text by code;
{sc['scanned_unverifiable']} were read from a scanned page and are for a person to confirm;
{sc['not_found']} could not be matched and are left out.</p>
</section>
<footer>Sample claim with fictional data. Generated by the claims extraction demo ({esc(extraction['how'])}).</footer>""")
    notes = "".join(f'<li id="n{i}"><b>{esc(DOC_NAMES.get(x["doc"], x["doc"]))}</b>, {"row" if x["doc"] == "payments" else "page"} '
                    f'{x["page"]}: “{esc(x["quote"])}”</li>' for i, x in enumerate(n.items, 1))
    body = body.replace("</section>\n<footer>", f'<ol class="notes">{notes}</ol></section>\n<footer>')
    return PAGE.replace("/*BODY*/", body)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Claim package</title><style>
body{font:14px/1.5 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif;color:#1d2328;margin:0;background:#fff}
main{max-width:900px;margin:0 auto;padding:32px 28px}
header{display:flex;flex-wrap:wrap;gap:14px;justify-content:space-between;align-items:flex-end;border-bottom:2px solid #1f4558;padding-bottom:14px}
h1{margin:4px 0 0;font-size:24px} h2{font-size:16px;margin:28px 0 10px;color:#1f4558}
.k{font-size:12px;color:#5b6670;text-transform:uppercase;letter-spacing:.05em}
.status{padding:8px 12px;border-radius:8px;font-weight:600;font-size:13px}
.status.hold{background:#fbe3df;color:#9b2d1f}.status.wait{background:#fff1cc;color:#7a5600}.status.ok{background:#e1f2e6;color:#1f6b3c}
table{border-collapse:collapse;width:100%;margin:6px 0 10px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #e3e7ea;vertical-align:top}
th{font-size:12px;color:#5b6670;font-weight:600}.r{text-align:right;font-variant-numeric:tabular-nums}
table.kv th{width:240px}table.narrow{max-width:560px}tr.tot td{font-weight:600;border-bottom:0}
sup a{color:#1f6b8a;text-decoration:none;font-size:10px;margin-left:1px}.gap{color:#9b2d1f;font-style:italic}
ul.issues{list-style:none;padding:0;margin:0;display:grid;gap:8px}ul.issues li{border:1px solid #e3e7ea;border-left:4px solid #c9a227;border-radius:6px;padding:8px 12px}
ul.issues li.high{border-left-color:#c0392b}ul.issues li.low{border-left-color:#8aa0ad}.sev{font-size:11px;text-transform:uppercase;color:#5b6670;margin-left:6px}
ol.notes{font-size:12px;color:#3d474f;padding-left:22px}ol.notes li{margin:2px 0}.small{font-size:12px;color:#5b6670}
footer{margin-top:30px;font-size:11px;color:#8a949b}
@media print{main{padding:0}a{color:inherit}}
</style></head><body><main>/*BODY*/</main></body></html>"""
