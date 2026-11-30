"""
Intake: pull a claim's documents from Google Drive or Gmail and arrange them into a claim folder.

    python -m claims intake drive --folder <folder id or Drive URL> [--run]
    python -m claims intake gmail --query 'subject:CLM-2026-04417 has:attachment' [--run]

Both are read-only: the Google scopes requested are drive.readonly and gmail.readonly, so this code can't change,
send or delete anything in the account. Files whose names say what they are go straight to their place; anything
else is sorted by the words on its first page. Anything still unclear, missing or duplicated is reported rather
than guessed, so a person can fix the folder before the claim is processed.

Setup (once): create an OAuth client of type "Desktop app" in Google Cloud, enable the Drive and Gmail APIs,
download the client file and set GOOGLE_OAUTH_CLIENT=/path/to/client.json. The first run opens a browser to
sign in; the token is kept in .google_token.json (git-ignored).
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
TOKEN = ROOT / ".google_token.json"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/gmail.readonly"]
SHEET = "application/vnd.google-apps.spreadsheet"
FOLDER = "application/vnd.google-apps.folder"

# Where each kind of document goes in the claim folder, and the words that identify it.
TARGETS = {  # checked in this order, most specific first
    "proof_of_loss": ("proof_of_loss.pdf", ["proof of loss", "sworn statement"]),
    "adjuster_report": ("adjuster_report.pdf", ["adjuster", "field report", "inspection report"]),
    "policy": ("policy.pdf", ["declarations", "dec page", "policy period", "policy"]),
    "estimate": ("estimate.pdf", ["estimate", "xactimate", "line item", "scope of loss"]),
}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".heic", ".webp"}


# ---------------------------------------------------------------- Google services (read-only)

def services():
    """Authorised Drive and Gmail clients. Opens a browser for consent the first time."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        client = os.environ.get("GOOGLE_OAUTH_CLIENT")
        if not client or not Path(client).exists():
            raise SystemExit("Set GOOGLE_OAUTH_CLIENT to your OAuth client file (Desktop app). See claims/intake.py.")
        creds = InstalledAppFlow.from_client_secrets_file(client, SCOPES).run_local_server(port=0)
        TOKEN.write_text(creds.to_json())
        TOKEN.chmod(0o600)
    return build("drive", "v3", credentials=creds, static_discovery=True), build("gmail", "v1", credentials=creds, static_discovery=True)


def folder_id(text: str) -> str:
    """Accept a bare folder id or any Drive folder URL."""
    m = re.search(r"/folders/([A-Za-z0-9_-]+)", text) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", text)
    return m.group(1) if m else text.strip()


def download_drive_folder(drive, folder: str, dest: Path) -> List[Path]:
    """Download every file in the folder and one level of subfolders (e.g. photos/). Sheets come as CSV."""
    dest.mkdir(parents=True, exist_ok=True)
    got: List[Path] = []

    def listing(fid: str) -> List[Dict[str, Any]]:
        items, token = [], None
        while True:
            r = drive.files().list(q=f"'{fid}' in parents and trashed = false", pageToken=token, pageSize=200,
                                   fields="nextPageToken, files(id, name, mimeType)").execute()
            items += r.get("files", [])
            token = r.get("nextPageToken")
            if not token:
                return items

    def fetch(item: Dict[str, Any], into: Path) -> None:
        if item["mimeType"] == SHEET:
            data, name = drive.files().export(fileId=item["id"], mimeType="text/csv").execute(), item["name"] + ".csv"
        elif item["mimeType"].startswith("application/vnd.google-apps."):
            return  # other Google-native types (Docs, Slides) aren't claim inputs here
        else:
            data, name = drive.files().get_media(fileId=item["id"]).execute(), item["name"]
        path = into / safe_name(name)
        path.write_bytes(data)
        got.append(path)

    for item in listing(folder_id(folder)):
        if item["mimeType"] == FOLDER:
            sub = dest / safe_name(item["name"])
            sub.mkdir(exist_ok=True)
            for child in listing(item["id"]):
                if child["mimeType"] != FOLDER:
                    fetch(child, sub)
        else:
            fetch(item, dest)
    return got


def download_gmail_attachments(gmail, query: str, dest: Path, max_messages: int = 20) -> List[Path]:
    """Download the attachments of every message matching a Gmail search."""
    dest.mkdir(parents=True, exist_ok=True)
    got: List[Path] = []
    msgs = gmail.users().messages().list(userId="me", q=query, maxResults=max_messages).execute().get("messages", [])
    for ref in msgs:
        msg = gmail.users().messages().get(userId="me", id=ref["id"], format="full").execute()
        stack = [msg.get("payload", {})]
        while stack:
            part = stack.pop()
            stack += part.get("parts", []) or []
            name, body = part.get("filename"), part.get("body", {})
            if not name:
                continue
            data = body.get("data")
            if data is None and body.get("attachmentId"):
                data = gmail.users().messages().attachments().get(userId="me", messageId=ref["id"],
                                                                  id=body["attachmentId"]).execute()["data"]
            if data:
                path = dest / safe_name(name)
                if path.exists():  # the same file name in two emails: keep both
                    path = dest / f"{path.stem}_{ref['id'][:6]}{path.suffix}"
                path.write_bytes(base64.urlsafe_b64decode(data))
                got.append(path)
    return got


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip() or "file"


# ---------------------------------------------------------------- sort downloads into a claim folder

def first_page_text(path: Path) -> str:
    try:
        pages = PdfReader(str(path)).pages
        return (pages[0].extract_text() or "").lower() if pages else ""
    except Exception:
        return ""


def classify(path: Path) -> Tuple[Optional[str], str]:
    """(kind, how) for one downloaded file. kind is a TARGETS key, 'photo', 'payments' or None."""
    suffix, name = path.suffix.lower(), path.stem.lower().replace("_", " ").replace("-", " ")
    if suffix in IMAGE_TYPES:
        return "photo", "image file"
    if suffix in (".csv",) and any(w in name for w in ("payment", "ledger", "paid", "transactions")):
        return "payments", "file name"
    if suffix == ".csv":
        return "payments", "only spreadsheet"
    if suffix != ".pdf":
        return None, f"unsupported file type {suffix or '(none)'}"
    for kind, (_, words) in TARGETS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", name) for w in words):
            return kind, "file name"
    text = first_page_text(path)
    if not text.strip():
        return "proof_of_loss", "scanned PDF with no text (assumed to be the signed proof of loss; please confirm)"
    title = " ".join(text.splitlines()[:2])  # the document's own heading is the strongest signal
    for kind, (_, words) in TARGETS.items():
        if any(w in title for w in words if len(w) > 3):
            return kind, "document title"
    scores = {kind: sum(text.count(w) for w in words if len(w) > 3) for kind, (_, words) in TARGETS.items()}
    best = max(scores, key=scores.get)
    if scores[best] and list(scores.values()).count(scores[best]) == 1:
        return best, "words on the first page"
    return None, "couldn't tell what it is"


def arrange(files: List[Path], claim: Path) -> Dict[str, Any]:
    """Copy downloads into the layout the pipeline expects. Returns what went where and what needs a person."""
    claim.mkdir(parents=True, exist_ok=True)
    (claim / "photos").mkdir(exist_ok=True)
    placed: Dict[str, Dict[str, str]] = {}
    problems: List[str] = []
    for path in sorted(files):
        kind, how = classify(path)
        if kind == "photo":
            shutil.copy(path, claim / "photos" / path.name)
            placed.setdefault("photos", {})[path.name] = how
            continue
        if kind is None:
            problems.append(f"{path.name}: {how}")
            continue
        target = "payments.csv" if kind == "payments" else TARGETS[kind][0]
        if (claim / target).exists():
            problems.append(f"{path.name}: looks like a second {kind.replace('_', ' ')}; kept the first, please check")
            continue
        shutil.copy(path, claim / target)
        placed[kind] = {"file": path.name, "how": how}
        if "please confirm" in how:
            problems.append(f"{path.name}: {how}")
    for kind, (target, _) in TARGETS.items():
        if not (claim / target).exists():
            problems.append(f"missing: {kind.replace('_', ' ')} ({target})")
    if not (claim / "payments.csv").exists():
        problems.append("missing: payment ledger (payments.csv)")
    if not placed.get("photos"):
        problems.append("missing: photos")
    report = {"claim_folder": str(claim), "placed": placed, "needs_a_person": problems, "ready": not any(p.startswith("missing") for p in problems)}
    (claim / "intake.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def from_drive(folder: str, name: str = "", drive=None) -> Dict[str, Any]:
    drive = drive or services()[0]
    name = name or folder_id(folder)[:12]
    raw = INBOX / name / "_downloads"
    if raw.exists():
        shutil.rmtree(raw)
    return arrange(download_drive_folder(drive, folder, raw), INBOX / name / "claim") | {"source": "Google Drive"}


def from_gmail(query: str, name: str = "", gmail=None) -> Dict[str, Any]:
    gmail = gmail or services()[1]
    name = name or re.sub(r"[^A-Za-z0-9-]+", "_", query)[:40].strip("_")
    raw = INBOX / name / "_downloads"
    if raw.exists():
        shutil.rmtree(raw)
    files = download_gmail_attachments(gmail, query, raw)
    return arrange([f for f in raw.rglob("*") if f.is_file()] if files else [], INBOX / name / "claim") | {"source": "Gmail"}
