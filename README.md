# Claims extraction demo

**Claim file in, carrier-ready package out.** Claude reads a property insurance claim file and code checks every value
against its source before anything goes to a carrier.

The claim file contains:
- a multi-page contractor estimate (Xactimate-style line items)
- the policy declarations
- the adjuster's report
- a scanned, hand-filled proof of loss
- damage photos
- the payment ledger

Everything is fictional sample data, generated with **seven planted mistakes**. Because the right answers are known,
every run is scored.

| | |
|---|---|
| **Read** | Claude (Opus 5.5) reads each PDF as a document, the photos as images and the scan from the page image. Structured outputs keep every answer to a strict JSON schema. |
| **Source every value** | Each value comes back with its page and the exact text it was read from. Code finds that text on that page; anything it can't find is left out of the package. |
| **Check in code** | Line maths, room subtotals, the summary page, duplicates, one date of loss across documents, policy period and limits, the deductible applied once, photo support and photo dates. |
| **A person decides** | The package is a draft until a reviewer approves it. Approval is refused while blocking issues are open, unless the reviewer records why. |
| **Pull it from where it lives** | Read-only intake from a Google Drive folder or from Gmail attachments. Files are sorted by name, then by their title or first-page words. Anything unclear, duplicated or missing is reported for a person, not guessed. |
| **Use it from Claude** | An MCP server exposes the same pipeline as tools: import from Drive or Gmail, process a folder, list issues, look up any value with its source, approve (preview first). |

## Results on the sample claim

| Mode | Values right | Read wrong | Planted mistakes caught | False alarms |
|---|---|---|---|---|
| Offline parser (no API key) | 354 / 360 | 0 | 6 / 7 | 0 |
| Claude (live) | run `python -m claims run --live` | | | |

The offline parser can't read the scanned proof of loss, so it misses the one mistake on it: a different date of loss.
It reports that page as unreadable for a person instead of guessing. In live mode Claude reads the scan. Values read
from a scan can't be matched to a text layer by code, so they are shown with the page for a person to confirm.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m claims run                 # offline: no API key needed
.venv/bin/python -m claims site                # rebuild the demo page in docs/
```

With Claude (needs `ANTHROPIC_API_KEY`):

```bash
ANTHROPIC_API_KEY=... .venv/bin/python -m claims run --live
.venv/bin/python -m claims site                # the page now shows the live run next to the offline one
```

Each run writes to `runs/<mode>/`:
- `extraction.json`: every value, with its page and quote
- `checks.json`: the findings
- `evaluation.json`: accuracy against the answer key
- `package.html` and `package.pdf`: the claim package, every figure footnoted to its source

Sign-off:

```bash
.venv/bin/python -m claims approve --by "A. Reviewer"                                   # refused while issues are open
.venv/bin/python -m claims approve --by "A. Reviewer" --override --note "Supplement filed"
```

### From Google Drive or Gmail

Intake is read-only: it asks only for the `drive.readonly` and `gmail.readonly` scopes.

One-time setup in Google Cloud:
1. Enable the Drive and Gmail APIs.
2. Create an OAuth client of type **Desktop app** and download its JSON file.
3. Point `GOOGLE_OAUTH_CLIENT` at that file.

The first run opens a browser to sign in. The token is kept in `.google_token.json`, which is git-ignored.

```bash
export GOOGLE_OAUTH_CLIENT=~/client_secret.json
.venv/bin/python -m claims intake drive --folder "https://drive.google.com/drive/folders/..." --run
.venv/bin/python -m claims intake gmail --query "subject:CLM-2026-04417 has:attachment" --run --live
```

Downloads are sorted into `inbox/<name>/claim/` in the layout the pipeline expects, with an `intake.json` saying:
- what went where, and how it was recognised
- what a person needs to check, such as a scanned PDF assumed to be the proof of loss, an unsupported file, or a missing document

`--run` processes the claim only when nothing is missing.

### MCP server

```bash
.venv/bin/python -m claims mcp      # stdio
```

To add it to Claude Code:

```bash
claude mcp add claims -- "$PWD/.venv/bin/python" -m claims mcp
```

Tools: `import_from_drive`, `import_from_gmail`, `process_claim_folder`, `list_issues`, `get_value`, `approve_package`.

## Layout

| Path | What it does |
|---|---|
| `claims/generate.py` | the sample claim file and its answer key (`sample_claim/answer_key.json`) |
| `claims/extract.py` | `LiveExtractor` (Claude) and `OfflineExtractor` (text-layer parser), same output shape |
| `claims/intake.py` | read-only Google Drive and Gmail intake; sorts downloads into a claim folder |
| `claims/checks.py` | source check, maths, cross-document and photo checks |
| `claims/package.py` | the carrier-ready package with numbered source footnotes |
| `claims/evaluate.py` | accuracy against the answer key |
| `claims/pipeline.py` | run end to end; approval |
| `claims/mcp_server.py` | MCP tools |
| `claims/site.py` | the static demo page in `docs/` |

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

No test calls the real Claude API or a real Google account. Intake is tested against fake Drive and Gmail services
that answer the same calls the Google client makes, using real-world file names. Live mode is tested against a mocked HTTP transport. That checks the requests
(model, PDF document blocks, images, JSON schema output) and the pipeline's handling of the answers. It does not
measure Claude's accuracy; the live run does that.
