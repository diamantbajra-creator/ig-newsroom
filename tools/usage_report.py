#!/usr/bin/env python3
"""Token and cost report from data/usage.json, split by input, output, cache read and cache write.

Each run's numbers are copied from the session's own usage record (Claude Code session -> usage),
never estimated. Usage: python3 tools/usage_report.py [phase]
"""
import json, os, sys

KEYS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def main(phase=None):
    runs = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "usage.json")))["runs"]
    groups = {}
    for r in runs:
        if phase and r.get("phase") != phase:
            continue
        groups.setdefault((r.get("phase"), r["kind"]), []).append(r)
    for (ph, kind), rs in sorted(groups.items()):
        tot = {k: sum(r.get(k, 0) for r in rs) for k in KEYS}
        allt = sum(tot.values()); cost = sum(r.get("cost_usd") or 0 for r in rs)
        pub = sum(1 for r in rs if r.get("published"))
        print(f"[{ph}] {kind}: runs={len(rs)} published={pub} total_tokens={allt:,} cost=${cost:.2f} avg/run={allt // max(1, len(rs)):,} tokens ${cost / max(1, len(rs)):.2f}")
        print("   " + "  ".join(f"{k}={v:,}" for k, v in tot.items()))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
