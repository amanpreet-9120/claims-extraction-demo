"""
Build the static demo page in docs/ (ready for GitHub Pages): what arrived -> what the AI did -> what came out,
plus the accuracy report. Shows every run found in runs/ (offline, and live once it has been run with Claude).

    python -m claims site
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict

from claims.extract import page_texts
from claims.pipeline import ROOT, RUNS, SAMPLE, _load

DOCS = ROOT / "docs"


def build_site(out: Path = DOCS) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    if (out / "sample_claim").exists():
        shutil.rmtree(out / "sample_claim")
    shutil.copytree(SAMPLE, out / "sample_claim", ignore=shutil.ignore_patterns("answer_key.json"))
    runs: Dict[str, Any] = {}
    for mode in ("live", "offline"):
        d = RUNS / mode
        if not (d / "summary.json").exists():
            continue
        (out / "runs" / mode).mkdir(parents=True, exist_ok=True)
        for name in ("package.html", "package.pdf"):
            if (d / name).exists():
                shutil.copy(d / name, out / "runs" / mode / name)
        ex = _load(d / "extraction.json")
        runs[mode] = {"summary": _load(d / "summary.json"), "checks": _load(d / "checks.json"),
                      "evaluation": _load(d / "evaluation.json"), "calls": ex.get("calls", []),
                      "lines": ex["documents"]["estimate"].get("line_items", [])[:8],
                      "proof": {k: v for k, v in ex["documents"]["proof_of_loss"].items() if isinstance(v, dict)},
                      "photos": ex["documents"]["photos"], "has_pdf": (d / "package.pdf").exists()}
    docs = []
    for name, label in (("estimate", "Contractor estimate"), ("policy", "Policy declarations"),
                        ("adjuster_report", "Adjuster report"), ("proof_of_loss", "Proof of loss")):
        texts = page_texts(SAMPLE / f"{name}.pdf")
        docs.append({"file": f"{name}.pdf", "label": label, "pages": len(texts), "scanned": not any(t.strip() for t in texts)})
    data = {"runs": runs, "docs": docs, "photos": sorted(p.name for p in (SAMPLE / "photos").glob("*.jpg")),
            "key": {"planted": json.loads((SAMPLE / "answer_key.json").read_text())["planted_errors"]}}
    (out / "index.html").write_text(PAGE.replace("/*DATA*/null", json.dumps(data).replace("</", "<\\/")))
    (out / ".nojekyll").write_text("")
    return out / "index.html"


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Claims extraction demo</title>
<meta name="description" content="Claude reads a property insurance claim file (estimate, policy, report, scanned proof of loss, photos, payments) and produces a carrier-ready package where every figure is checked against its source.">
<style>
:root{--bg:#f4f3ef;--panel:#fff;--ink:#1d2328;--muted:#5d6770;--line:#e2e4e0;--accent:#1f5a6e;--accent-soft:#e1edf1;
--ok:#2c7a4b;--ok-soft:#e2f2e7;--warn:#8a5d00;--warn-soft:#fbefd2;--bad:#a5372a;--bad-soft:#f8e0db}
@media (prefers-color-scheme:dark){:root{--bg:#121414;--panel:#1b1e1f;--ink:#e8eaea;--muted:#a2abb0;--line:#2d3235;--accent:#8cc6d8;
--accent-soft:#1d2f35;--ok:#7fd19d;--ok-soft:#1d3024;--warn:#e8b54f;--warn-soft:#3a2f19;--bad:#f0907e;--bad-soft:#3d221d}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:28px 20px 60px}a{color:var(--accent)}
.k{font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--accent)}
h1{font-size:clamp(26px,4vw,38px);line-height:1.15;margin:6px 0 8px;letter-spacing:-.01em}.lead{color:var(--muted);max-width:70ch;margin:0}
.note{margin-top:14px;font-size:13px;color:var(--muted);background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.tabs{display:flex;gap:8px;margin:22px 0 14px;flex-wrap:wrap}.tabs button{font:inherit;font-size:14px;border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:999px;padding:7px 14px;cursor:pointer}
.tabs button.on{background:var(--accent);border-color:var(--accent);color:var(--panel);font-weight:600}
.cols{display:grid;grid-template-columns:1fr 30px 1.1fr 30px 1fr;align-items:stretch}.arrow{display:grid;place-items:center;color:var(--accent);font-size:22px;font-weight:700}
.col{background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden;min-width:0}.col.mid{border-color:var(--accent)}
.col h2{margin:0;padding:12px 16px;font-size:15px;display:flex;gap:10px;align-items:center;border-bottom:1px solid var(--line)}
.col.mid h2{background:var(--accent-soft);color:var(--accent)}.n{width:24px;height:24px;border-radius:50%;background:var(--accent);color:var(--panel);display:grid;place-items:center;font-size:13px}
.body{padding:14px 16px;display:grid;gap:10px}
.doc{display:flex;gap:10px;align-items:center;border:1px solid var(--line);border-radius:10px;padding:9px 11px;text-decoration:none;color:inherit}
.doc b{display:block;font-size:14px}.doc span{font-size:12.5px;color:var(--muted)}.doc .ic{width:30px;height:36px;border-radius:5px;background:var(--accent-soft);color:var(--accent);display:grid;place-items:center;font-size:10px;font-weight:700;flex:none}
.thumbs{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}.thumbs img{width:100%;aspect-ratio:3/2;object-fit:cover;border-radius:6px;border:1px solid var(--line)}
.step{display:grid;grid-template-columns:26px 1fr;gap:10px}.step .d{width:26px;height:26px;border-radius:50%;display:grid;place-items:center;background:var(--accent-soft);color:var(--accent);font-weight:700;font-size:12px}
.step.ok .d{background:var(--ok-soft);color:var(--ok)}.step.warn .d{background:var(--warn-soft);color:var(--warn)}.step.bad .d{background:var(--bad-soft);color:var(--bad)}
.step b{display:block;font-size:14px;margin-top:2px}.step p{margin:2px 0 0;font-size:13.5px;color:var(--muted)}
.pill{display:inline-block;font-size:12.5px;font-weight:600;border-radius:999px;padding:3px 10px}.p-ok{background:var(--ok-soft);color:var(--ok)}.p-hold{background:var(--warn-soft);color:var(--warn)}
.find{border:1px solid var(--line);border-left:4px solid var(--warn);border-radius:8px;padding:7px 10px;font-size:13px}.find.high{border-left-color:var(--bad)}.find.low{border-left-color:var(--muted)}
.find b{display:block;font-size:13.5px}.btns{display:flex;gap:8px;flex-wrap:wrap}.btn{display:inline-block;padding:8px 14px;border-radius:8px;border:1px solid var(--line);text-decoration:none;color:var(--ink);font-weight:600;font-size:14px}
.btn.primary{background:var(--accent);border-color:var(--accent);color:var(--panel)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:16px}.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;min-width:0}
.card h3{margin:0 0 10px;font-size:16px}.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.tile{border-radius:10px;padding:10px 12px;background:var(--accent-soft)}
.tile b{display:block;font-size:24px;line-height:1.1}.tile span{font-size:12.5px;color:var(--muted)}.tile.ok{background:var(--ok-soft)}.tile.ok b{color:var(--ok)}
ul.planted{list-style:none;padding:0;margin:12px 0 0;display:grid;gap:5px;font-size:13.5px}ul.planted li{display:flex;gap:8px}.y{color:var(--ok);font-weight:700}.x{color:var(--bad);font-weight:700}
table{border-collapse:collapse;width:100%;font-size:12.5px}th,td{text-align:left;padding:6px 6px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:600}
td.q{font-family:ui-monospace,Menlo,monospace;font-size:11px;color:var(--muted);word-break:break-word}.r{text-align:right;font-variant-numeric:tabular-nums}
.how{margin-top:16px}.how ul{margin:6px 0 0;padding-left:18px;font-size:14px}.how li{margin:4px 0}
footer{margin-top:28px;font-size:12.5px;color:var(--muted)}
@media (max-width:900px){.cols{grid-template-columns:1fr}.arrow{transform:rotate(90deg);height:26px}.grid2{grid-template-columns:1fr}.tiles{grid-template-columns:repeat(2,1fr)}}
</style></head><body><div class="wrap">
<div class="k">Demo project · sample data</div>
<h1>Claim file in, carrier-ready package out</h1>
<p class="lead">Claude reads a property claim file: a multi-page estimate, the policy, the adjuster's report, a scanned and hand-filled proof of loss, photos and the payment ledger. Code then checks every value against its source page, does the maths, compares the documents with each other, and holds anything doubtful for a person.</p>
<div class="note">All documents are fictional and generated for this demo, with seven mistakes planted on purpose. Because the right answers are known, the page can show exactly how accurate the run was.</div>
<div class="tabs" id="tabs"></div>
<div id="flow"></div>
<div class="grid2"><div class="card" id="acc"></div><div class="card" id="src"></div></div>
<div class="card how"><h3>How it's built</h3><ul>
<li><b>Claude reads the documents</b> (Claude Opus 5.5): PDFs go in as document blocks, photos as images, and the scanned proof of loss is read from the page image. Structured outputs keep every answer to a strict JSON schema.</li>
<li><b>Every value carries its source:</b> page number and the exact text it came from. Code then finds that text on that page; anything it can't find is left out, so a made-up number never reaches the package.</li>
<li><b>Checks in code, not in the prompt:</b> line maths, room subtotals, the summary page, duplicates, one date of loss across documents, policy period and limits, deductible applied once, photo support and photo dates.</li>
<li><b>A person decides:</b> the package stays a draft until a reviewer approves it, and approval is refused while blocking issues are open unless the reviewer records why.</li>
<li><b>Pulls the claim from where it lives:</b> read-only intake from a Google Drive folder or Gmail attachments. Files are sorted by name or by their first page, and anything unclear or missing is reported for a person.</li>
<li><b>MCP server:</b> the same pipeline as tools for Claude Desktop or Claude Code: import from Drive or Gmail, process a claim folder, list issues, look up any value with its source, approve.</li>
</ul></div>
<footer>Source code and how to run it with your own Claude API key: see the repository README. Offline mode uses a rule-based parser instead of Claude, so it runs without a key; it cannot read the scanned page.</footer>
</div>
<script>
const DATA = /*DATA*/null;
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money = (v) => (v < 0 ? "−$" : "$") + Math.abs(v).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const NAMES = {live: "Claude (live run)", offline: "Offline parser (no API key)"};
let mode = Object.keys(DATA.runs)[0];

function render() {
  const R = DATA.runs[mode], S = R.summary, C = R.checks, E = R.evaluation, sc = S.source_check;
  $("#tabs").innerHTML = Object.keys(DATA.runs).map((m) => `<button class="${m === mode ? "on" : ""}" data-m="${m}">${NAMES[m]}</button>`).join("");
  const arrived = DATA.docs.map((d) => `<a class="doc" href="sample_claim/${d.file}" target="_blank" rel="noopener"><span class="ic">PDF</span>
      <div><b>${esc(d.label)}</b><span>${d.pages} page${d.pages > 1 ? "s" : ""} · ${d.scanned ? "scanned image, no text layer" : "text PDF"}</span></div></a>`).join("")
    + `<div class="thumbs">${DATA.photos.map((p) => `<a href="sample_claim/photos/${p}" target="_blank" rel="noopener"><img src="sample_claim/photos/${p}" alt="${esc(p)}" loading="lazy"></a>`).join("")}</div>
    <a class="doc" href="sample_claim/payments.csv" target="_blank" rel="noopener"><span class="ic">CSV</span><div><b>Payment ledger</b><span>payments from the carrier</span></div></a>`;
  const lines = C.findings.length, byCheck = (k) => C.findings.filter((f) => f.check === k).length;
  const live = mode === "live", tok = S.tokens;
  const steps = [
    ["ok", "1", live ? "Claude read every document" : "Read the text layer of each PDF",
      live ? `Five requests: four PDFs and the photos.${tok ? ` ${tok.input.toLocaleString()} tokens in, ${tok.output.toLocaleString()} out, ${tok.seconds}s.` : ""} Each value comes back with its page and the exact text it came from.`
           : "A rule-based parser stands in for Claude so this runs without an API key. It can't read the scanned proof of loss."],
    [sc.not_found ? "bad" : "ok", "2", "Checked every value against its source", `${sc.verified} of ${sc.checked} values found word for word on the page they came from${sc.scanned_unverifiable ? `; ${sc.scanned_unverifiable} read from the scan, for a person to confirm` : ""}${sc.not_found ? `; ${sc.not_found} not found and left out` : ""}.`],
    [byCheck("line_math") + byCheck("room_subtotal") + byCheck("duplicate_line") ? "warn" : "ok", "3", "Did the maths", `Every line (quantity × price + tax), every room subtotal and the summary page. ${byCheck("line_math") + byCheck("room_subtotal") + byCheck("duplicate_line") + byCheck("summary_math")} problem(s) found.`],
    [byCheck("date_mismatch") + byCheck("deductible_twice") ? "warn" : "ok", "4", "Compared the documents", `Date of loss across estimate, report and proof of loss; policy period and limits; amount claimed; deductible applied once in the payments.`],
    [byCheck("missing_photo") + byCheck("photo_before_loss") ? "warn" : "ok", "5", "Checked the photos", `${live ? "Claude identified the room and damage in each photo; " : "Room from the photo caption; "}dates from the photo metadata. Every damaged room needs a photo taken after the loss.`],
  ];
  const did = steps.map(([t, n, b, p]) => `<div class="step ${t}"><span class="d">${n}</span><div><b>${esc(b)}</b><p>${esc(p)}</p></div></div>`).join("");
  const out = `<div><span class="pill ${C.blocking ? "p-hold" : "p-ok"}">${C.blocking ? `Draft · ${C.blocking} issues for a person` : "All checks passed · waiting for approval"}</span></div>
    ${C.findings.map((f) => `<div class="find ${esc(f.severity)}"><b>${esc(f.title)}</b>${esc(f.detail)}</div>`).join("")}
    <div class="btns"><a class="btn primary" href="runs/${mode}/package.html" target="_blank" rel="noopener">Open the claim package</a>${R.has_pdf ? `<a class="btn" href="runs/${mode}/package.pdf" target="_blank" rel="noopener">PDF</a>` : ""}</div>`;
  $("#flow").innerHTML = `<div class="cols"><section class="col"><h2><span class="n">1</span>What arrived</h2><div class="body">${arrived}</div></section>
    <div class="arrow">→</div><section class="col mid"><h2><span class="n">2</span>${live ? "What the AI did" : "What the pipeline did"}</h2><div class="body">${did}</div></section>
    <div class="arrow">→</div><section class="col"><h2><span class="n">3</span>What came out</h2><div class="body">${out}</div></section></div>`;
  if (E) {
    const caught = new Set(E.planted.caught_list.map((p) => p.id));
    $("#acc").innerHTML = `<h3>How accurate was this run?</h3><div class="tiles">
      <div class="tile ok"><b>${(E.fields.accuracy * 100).toFixed(1)}%</b><span>${E.fields.correct} of ${E.fields.total} values right</span></div>
      <div class="tile ${E.fields.wrong ? "" : "ok"}"><b>${E.fields.wrong}</b><span>values read wrong</span></div>
      <div class="tile"><b>${E.fields.not_read}</b><span>left empty, not guessed</span></div>
      <div class="tile ${E.false_alarms.length ? "" : "ok"}"><b>${E.false_alarms.length}</b><span>false alarms</span></div></div>
      <p style="margin:12px 0 0;font-size:14px"><b>${E.planted.caught} of ${E.planted.total} planted mistakes caught</b></p>
      <ul class="planted">${DATA.key.planted.map((p) => `<li><span class="${caught.has(p.id) ? "y" : "x"}">${caught.has(p.id) ? "✓" : "✗"}</span><span>${esc(p.description)}${caught.has(p.id) ? "" : mode === "offline" && p.kind === "date_mismatch" ? " <i>(needs Claude to read the scanned page)</i>" : ""}</span></li>`).join("")}</ul>`;
  }
  $("#src").innerHTML = `<h3>Every value has a source</h3><table><tr><th>#</th><th>Item</th><th class="r">RCV</th><th>Page · exact text</th></tr>
    ${R.lines.map((l) => `<tr><td>${l.no}</td><td>${esc(l.description)}</td><td class="r">${money(l.rcv)}</td><td class="q">p.${l.page} · ${esc(l.quote)}</td></tr>`).join("")}</table>
    <p style="font-size:12.5px;color:var(--muted);margin:8px 0 0">First 8 of the estimate's lines. The claim package footnotes every figure the same way.</p>`;
  document.querySelectorAll("[data-m]").forEach((b) => b.onclick = () => { mode = b.dataset.m; render(); });
}
render();
</script></body></html>"""
