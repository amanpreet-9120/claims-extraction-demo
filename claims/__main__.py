"""
    python -m claims generate                      # write the sample claim file and its answer key
    python -m claims run [--live] [--folder DIR]   # extract, check, package, score
    python -m claims approve --by NAME [--live] [--override --note WHY]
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
    elif args.cmd == "site":
        from claims.site import build_site
        print(build_site())
    elif args.cmd == "mcp":
        from claims.mcp_server import main as serve
        serve()


if __name__ == "__main__":
    main(sys.argv[1:])
