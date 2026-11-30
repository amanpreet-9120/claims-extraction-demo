"""
MCP server: the claims pipeline as tools for Claude Desktop, Claude Code or any MCP client.

    python -m claims mcp        # stdio

Tools
    process_claim_folder   run extraction + checks on a folder of claim documents
    list_issues            the findings, with their sources
    get_value              look up any extracted value with the page and exact text it came from
    import_from_drive      download a Google Drive folder (read-only) and sort it into a claim folder
    import_from_gmail      download the attachments of matching emails (read-only) and sort them the same way
    approve_package        preview by default; only confirm=True records the approval (refused while issues are open
                           unless an override note is given)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from mcp.server.mcpserver import MCPServer

from claims import pipeline

server = MCPServer("claims-extraction", instructions=(
    "Tools for turning a property insurance claim folder into a checked, carrier-ready package. "
    "Every value comes with its source page and exact text. Never present a value as confirmed unless "
    "its source check passed, and never approve a package without the user's explicit go-ahead."))


def _run_dir(live: bool) -> Path:
    return pipeline.RUNS / ("live" if live else "offline")


@server.tool()
def process_claim_folder(folder: str = "", live: bool = False) -> Dict[str, Any]:
    """Extract every document in a claim folder, check it, and build the draft package.

    folder: path to a claim folder with estimate.pdf, policy.pdf, adjuster_report.pdf, proof_of_loss.pdf,
            photos/ and payments.csv. Empty means the bundled sample claim.
    live:   True to have Claude read the documents (needs ANTHROPIC_API_KEY); False uses the offline parser.
    """
    summary = pipeline.run(Path(folder) if folder else pipeline.SAMPLE, live=live)
    return summary | {"package": str(_run_dir(live) / "package.html")}


@server.tool()
def import_from_drive(folder: str, name: str = "") -> Dict[str, Any]:
    """Download a claim's documents from a Google Drive folder (read-only access) into a local claim folder.

    folder: Drive folder URL or id. Returns what was placed where and anything a person must sort out.
    Pass the returned claim_folder to process_claim_folder once nothing is missing.
    """
    from claims import intake
    return intake.from_drive(folder, name)


@server.tool()
def import_from_gmail(query: str, name: str = "") -> Dict[str, Any]:
    """Download the attachments of emails matching a Gmail search (read-only access) into a local claim folder.

    query: Gmail search, e.g. 'subject:CLM-2026-04417 has:attachment'.
    """
    from claims import intake
    return intake.from_gmail(query, name)


@server.tool()
def list_issues(live: bool = False, only_blocking: bool = True) -> Dict[str, Any]:
    """The findings from the last run: what's wrong, how serious, and where in which document."""
    checks = pipeline._load(_run_dir(live) / "checks.json")
    if checks is None:
        return {"error": "No run yet. Call process_claim_folder first."}
    items = [f for f in checks["findings"] if f["needs_person"] or not only_blocking]
    return {"status": checks["status"], "blocking": checks["blocking"], "issues": items}


@server.tool()
def get_value(document: str, field: str, live: bool = False, line_no: Optional[int] = None) -> Dict[str, Any]:
    """One extracted value with its source.

    document: estimate, policy, adjuster_report or proof_of_loss.
    field:    e.g. 'date_of_loss', 'coverage_a', a summary key such as 'rcv', or 'line' with line_no for an estimate line.
    """
    ex = pipeline._load(_run_dir(live) / "extraction.json")
    if ex is None:
        return {"error": "No run yet. Call process_claim_folder first."}
    doc = ex["documents"].get(document)
    if doc is None:
        return {"error": f"Unknown document {document!r}."}
    if document == "estimate" and field == "line":
        ln = next((x for x in doc.get("line_items", []) if x["no"] == line_no), None)
        return ln or {"error": f"No line {line_no}."}
    fld = doc.get(field) or (doc.get("summary", {}).get(field) if document == "estimate" else None)
    if not isinstance(fld, dict) or "value" not in fld:
        return {"error": f"No field {field!r} in {document}."}
    return {"document": document, "field": field} | fld


@server.tool()
def approve_package(reviewer: str, confirm: bool = False, live: bool = False, override_note: str = "") -> Dict[str, Any]:
    """Approve the claim package for submission.

    Without confirm=True this only previews what would be approved. Approval is refused while blocking issues are
    open, unless override_note explains why the reviewer accepts them.
    """
    run_dir = _run_dir(live)
    checks = pipeline._load(run_dir / "checks.json")
    if checks is None:
        return {"error": "No run yet. Call process_claim_folder first."}
    if not confirm:
        return {"preview": True, "status": checks["status"], "blocking": checks["blocking"],
                "would_approve": not checks["blocking"] or bool(override_note),
                "next": "Call again with confirm=True once the user has said to approve."}
    return pipeline.approve(run_dir, reviewer, override_note, force=bool(override_note))


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
