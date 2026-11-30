"""
Run a claim folder end to end: extract -> check -> package -> (accuracy report when an answer key exists).

    python -m claims run                 # offline, no API key needed
    python -m claims run --live          # Claude reads the documents (needs ANTHROPIC_API_KEY)
    python -m claims approve --by "A. Reviewer"   # a person signs off; the package loses its DRAFT mark
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from claims.checks import run_checks
from claims.evaluate import evaluate
from claims.extract import LiveExtractor, OfflineExtractor, extract_claim
from claims.package import build_package

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "sample_claim"
RUNS = ROOT / "runs"
CHROME = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium"]


def _save(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, default=str) + "\n")


def _load(path: Path) -> Optional[Any]:
    return json.loads(path.read_text()) if path.exists() else None


def to_pdf(html_path: Path, pdf_path: Path) -> bool:
    """Print the package to PDF with a local Chrome, if there is one (optional)."""
    chrome = next((c for c in CHROME if Path(c).exists()), shutil.which("google-chrome") or shutil.which("chromium"))
    if not chrome:
        return False
    with tempfile.TemporaryDirectory() as profile:
        r = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}",
                            "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()],
                           capture_output=True, timeout=120)
    return r.returncode == 0 and pdf_path.exists()


def write_package(run_dir: Path) -> None:
    extraction, checks = _load(run_dir / "extraction.json"), _load(run_dir / "checks.json")
    html_path = run_dir / "package.html"
    html_path.write_text(build_package(extraction, checks, _load(run_dir / "approval.json")))
    to_pdf(html_path, run_dir / "package.pdf")


def run(folder: Path = SAMPLE, live: bool = False, out: Optional[Path] = None, client=None) -> Dict[str, Any]:
    folder = Path(folder)
    run_dir = Path(out or RUNS / ("live" if live else "offline"))
    run_dir.mkdir(parents=True, exist_ok=True)
    extractor = LiveExtractor(client=client) if live else OfflineExtractor()
    started = datetime.now(timezone.utc)
    extraction = extract_claim(folder, extractor)
    extraction["ran_at"] = started.isoformat(timespec="seconds")
    checks = run_checks(extraction, folder)
    _save(run_dir / "extraction.json", extraction)
    _save(run_dir / "checks.json", checks)
    (run_dir / "approval.json").unlink(missing_ok=True)  # a new run needs a new sign-off
    summary = {"mode": extraction["mode"], "how": extraction["how"], "ran_at": extraction["ran_at"],
               "status": checks["status"], "blocking": checks["blocking"], "findings": len(checks["findings"]),
               "source_check": checks["source_check"]}
    key = _load(folder / "answer_key.json")
    if key:
        ev = evaluate(extraction, checks, key)
        _save(run_dir / "evaluation.json", ev)
        summary["evaluation"] = {"accuracy": ev["fields"]["accuracy"], "correct": ev["fields"]["correct"],
                                 "fields": ev["fields"]["total"], "wrong": ev["fields"]["wrong"],
                                 "not_read": ev["fields"]["not_read"], "planted_caught": ev["planted"]["caught"],
                                 "planted_total": ev["planted"]["total"], "false_alarms": len(ev["false_alarms"])}
    calls = extraction.get("calls", [])
    if any("input_tokens" in c for c in calls):
        summary["tokens"] = {"input": sum(c.get("input_tokens", 0) for c in calls),
                             "output": sum(c.get("output_tokens", 0) for c in calls),
                             "seconds": round(sum(c.get("seconds", 0) for c in calls), 1)}
    _save(run_dir / "summary.json", summary)
    write_package(run_dir)
    return summary


def approve(run_dir: Path, by: str, note: str = "", force: bool = False) -> Dict[str, Any]:
    """A person signs off. Refused while blocking findings remain, unless the reviewer explicitly overrides."""
    checks = _load(Path(run_dir) / "checks.json")
    if checks is None:
        raise FileNotFoundError(f"No run in {run_dir}")
    if checks["blocking"] and not force:
        return {"approved": False, "reason": f"{checks['blocking']} blocking issue(s) are still open. Resolve them, "
                                             "or approve with an override and a note saying why."}
    if force and not note:
        return {"approved": False, "reason": "An override needs a note explaining why."}
    record = {"approved": True, "by": by, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "note": note, "override": bool(checks["blocking"])}
    _save(Path(run_dir) / "approval.json", record)
    write_package(Path(run_dir))
    return record
