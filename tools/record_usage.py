#!/usr/bin/env python3
"""Record the measured usage of routine runs and recalibrate the budget estimates. No AI involved.

Input: JSON files with a session record as Claude Code returns it (get_session), one per file.
    python3 tools/record_usage.py add PHASE session1.json [session2.json ...] [--published SESSION_ID ...]
    python3 tools/record_usage.py report [PHASE]       # per run and per publication
    python3 tools/record_usage.py calibrate PHASE      # set est_usd/est_tokens per run from >= 5 measured runs
"""
import json, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = os.path.join(HERE, "..", "data", "usage.json")
CONFIG = os.path.join(HERE, "..", "monitor", "config.json")
KEYS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def load():
    return json.load(open(USAGE, encoding="utf-8"))


def save(d):
    json.dump(d, open(USAGE, "w", encoding="utf-8"), indent=1)
    open(USAGE, "a").write("\n")


def from_session(rec):
    s = rec.get("ccr", rec)
    u = s["external_metadata"]["usage"]
    return {"session": s["id"], "kind": "routine", "model": s["external_metadata"].get("last_served_model") or s.get("configured_model"),
            "created_at": s.get("created_at"), "cost_usd": round(u.get("cost_usd") or 0, 4), **{k: u.get(k, 0) for k in KEYS}}


def add(phase, files, published):
    d = load(); have = {r["session"] for r in d["runs"]}
    for f in files:
        r = from_session(json.load(open(f, encoding="utf-8")))
        r["phase"], r["published"] = phase, r["session"] in published
        if r["session"] not in have:
            d["runs"].append(r); have.add(r["session"])
    save(d)


def report(phase=None):
    rows = [r for r in load()["runs"] if r["kind"] == "routine" and (phase is None or r.get("phase") == phase)]
    out = {}
    for ph in sorted({r.get("phase") for r in rows}):
        rs = [r for r in rows if r.get("phase") == ph]
        tot = {k: sum(r.get(k, 0) for r in rs) for k in KEYS}
        cost = sum(r.get("cost_usd") or 0 for r in rs); pub = sum(1 for r in rs if r.get("published"))
        tokens = sum(tot.values())
        out[ph] = {"runs": len(rs), "published": pub, **tot, "total_tokens": tokens, "cost_usd": round(cost, 2),
                   "tokens_per_run": tokens // max(1, len(rs)), "usd_per_run": round(cost / max(1, len(rs)), 3),
                   "usd_per_publication": round(cost / pub, 2) if pub else None}
        o = out[ph]
        print(f"[{ph}] runs={o['runs']} published={pub} tokens={tokens:,} (input {tot['input_tokens']:,}, output {tot['output_tokens']:,}, "
              f"cache read {tot['cache_read_tokens']:,}, cache write {tot['cache_write_tokens']:,}) cost=${cost:.2f} "
              f"per run=${o['usd_per_run']} / {o['tokens_per_run']:,} tokens; per publication="
              + (f"${o['usd_per_publication']}" if pub else "n/a"))
    return out


def calibrate(phase):
    rs = [r for r in load()["runs"] if r["kind"] == "routine" and r.get("phase") == phase]
    if len(rs) < 5:
        sys.exit(f"only {len(rs)} measured runs in phase {phase}; need 5")
    costs = sorted(r["cost_usd"] for r in rs); toks = sorted(sum(r.get(k, 0) for k in KEYS) for r in rs)
    p80 = lambda xs: xs[min(len(xs) - 1, int(round(0.8 * (len(xs) - 1))))]
    c = json.load(open(CONFIG, encoding="utf-8"))
    c["budget"]["est_usd_per_run"] = round(max(statistics.mean(costs), p80(costs)), 2)
    c["budget"]["est_tokens_per_run"] = int(max(statistics.mean(toks), p80(toks)))
    json.dump(c, open(CONFIG, "w", encoding="utf-8"), ensure_ascii=False, indent=2); open(CONFIG, "a").write("\n")
    print("budget estimates now:", {k: c["budget"][k] for k in ("est_usd_per_run", "est_tokens_per_run")})


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "add":
        pub = a[a.index("--published") + 1:] if "--published" in a else []
        files = a[2:a.index("--published")] if "--published" in a else a[2:]
        add(a[1], files, set(pub))
    elif a and a[0] == "calibrate":
        calibrate(a[1])
    else:
        report(a[1] if len(a) > 1 else None)
