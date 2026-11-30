"""
    python -m claims generate                      # write the sample claim file and its answer key
    python -m claims run [--live] [--folder DIR]   # extract, check, package, score
    python -m claims approve --by NAME [--live] [--override --note WHY]
    python -m claims intake drive --folder URL_OR_ID [--run] [--live]   # pull a claim folder from Google Drive
    python -m claims intake gmail --query 'subject:CLM-123 has:attachment' [--run] [--live]
    python -m claims site                          # build the demo page in docs/
    python -m claims mcp                           # start the MCP server (stdio)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m claims", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate")
    r = sub.add_parser("run")
    r.add_argument("--live", action="store_true", help="use Claude (needs ANTHROPIC_API_KEY)")
    r.add_argument("--folder", default=None, help="claim folder (default: sample_claim/)")
    a = sub.add_parser("approve")
    a.add_argument("--by", required=True)
    a.add_argument("--live", action="store_true")
    a.add_argument("--override", action="store_true", help="approve although blocking issues are open")
    a.add_argument("--note", default="")
    i = sub.add_parser("intake")
    i.add_argument("source", choices=["drive", "gmail"])
    i.add_argument("--folder", default="", help="Drive folder id or URL")
    i.add_argument("--query", default="", help="Gmail search, e.g. 'subject:CLM-2026-04417 has:attachment'")
    i.add_argument("--name", default="", help="name for the local claim folder under inbox/")
    i.add_argument("--run", action="store_true", help="process the claim straight away if nothing is missing")
    i.add_argument("--live", action="store_true", help="with --run: use Claude")
    sub.add_parser("site")
    sub.add_parser("mcp")
    args = ap.parse_args(argv)

    if args.cmd == "generate":
        from claims.generate import main as gen
        k = gen()
        print(f"sample_claim/: {len(k['estimate']['line_items'])} line items, {len(k['photos'])} photos, "
              f"{len(k['planted_errors'])} planted mistakes")
    elif args.cmd == "run":
        from claims.pipeline import SAMPLE, run
        s = run(Path(args.folder) if args.folder else SAMPLE, live=args.live)
        print(json.dumps(s, indent=2))
    elif args.cmd == "approve":
        from claims.pipeline import RUNS, approve
        print(json.dumps(approve(RUNS / ("live" if args.live else "offline"), args.by, args.note, args.override), indent=2))
    elif args.cmd == "intake":
        from claims import intake
        if args.source == "drive":
            if not args.folder:
                ap.error("intake drive needs --folder")
            report = intake.from_drive(args.folder, args.name)
        else:
            if not args.query:
                ap.error("intake gmail needs --query")
            report = intake.from_gmail(args.query, args.name)
        print(json.dumps(report, indent=2))
        if args.run and report["ready"]:
            from claims.pipeline import RUNS, run
            claim = Path(report["claim_folder"])
            print(json.dumps(run(claim, live=args.live, out=RUNS / claim.parent.name / ("live" if args.live else "offline")), indent=2))
        elif args.run:
            print("Not processed: the claim folder is missing documents (see needs_a_person).")
    elif args.cmd == "site":
        from claims.site import build_site
        print(build_site())
    elif args.cmd == "mcp":
        from claims.mcp_server import main as serve
        serve()


if __name__ == "__main__":
    main(sys.argv[1:])
