#!/usr/bin/env python3
"""Growth Engine metrics for @diamantbajra, without any LLM.

Reads post metrics from the Buffer API (personal key in BUFFER_API_KEY) and,
when IG_ACCESS_TOKEN is set, account numbers from the Instagram API.
Writes, all under data/:
  metrics.json       every sent post since config.since, latest metrics and
                     the 24h / 72h / 7d snapshots
  followers.json     follower history (only real readings, with the source)
  growth_report.md   KPIs, by format, by experiment arm, verdicts
  growth_brief.txt   about 400 characters that the monitor can append to the
                     text it sends to the editorial task (next E2/E3 arm)
Exit codes: 0 ok, 2 attention (API error, missing key).
"""
import datetime as dt, json, os, sys, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
BUFFER_URL = "https://api.buffer.com"
IG_URL = "https://graph.instagram.com"

QUERY = """query Posts($org: OrganizationId!, $ch: [ChannelId!], $after: String) {
  posts(first: 100, after: $after, input: {organizationId: $org, filter: {status: [sent], channelIds: $ch}}) {
    edges { node { id text dueAt sentAt tags { id name } assets { type } metrics { type value } metricsUpdatedAt } }
    pageInfo { endCursor hasNextPage } } }"""


def now():
    return dt.datetime.now(dt.timezone.utc)


def parse_t(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def http_json(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------- sources ----------
def fetch_buffer(cfg, key):
    posts, after = [], None
    for _ in range(20):
        body = json.dumps({"query": QUERY, "variables": {"org": cfg["organization_id"], "ch": [cfg["channel_id"]], "after": after}})
        out = http_json(BUFFER_URL, body.encode(), {"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                                     "User-Agent": "ig-newsroom-growth/1.0"})
        if out.get("errors"):
            raise RuntimeError("Buffer: " + json.dumps(out["errors"])[:400])
        conn = out["data"]["posts"]
        posts += [e["node"] for e in conn["edges"]]
        if not conn["pageInfo"]["hasNextPage"]:
            break
        after = conn["pageInfo"]["endCursor"]
    return posts


def fetch_instagram(token):
    """Followers and yesterday's account reach split by follow type. Optional."""
    q = lambda path, **p: http_json(IG_URL + path + "?" + urllib.parse.urlencode(dict(p, access_token=token)))
    out = {"followers": q("/me", fields="followers_count,media_count").get("followers_count")}
    try:
        ins = q("/me/insights", metric="reach,follows_and_unfollows,profile_views", period="day",
                metric_type="total_value", breakdown="follow_type")
        out["insights"] = {d["name"]: d.get("total_value") for d in ins.get("data", [])}
    except (urllib.error.URLError, KeyError, ValueError) as e:
        out["insights_error"] = str(e)[:200]
    return out


# ---------- analysis ----------
def fmt_of(p):
    types = [a.get("type") for a in (p.get("assets") or [])]
    if "video" in types:
        return "reel"
    return "carousel" if len(types) > 1 else "photo"


def metrics_of(p):
    return {m["type"]: m["value"] for m in (p.get("metrics") or []) if m.get("value") is not None}


def rates(ms):
    reach = sum(m.get("reach", 0) for m in ms)
    k = lambda f: round(sum(m.get(f, 0) for m in ms) / reach * 1000, 2) if reach else 0.0
    watch = [m["averageTimeWatched"] / m["duration"] for m in ms if m.get("averageTimeWatched") and m.get("duration")]
    return {"posts": len(ms), "reach": reach, "median_reach": sorted(m.get("reach", 0) for m in ms)[(len(ms) - 1) // 2] if ms else 0,
            "follows_per_1k": k("follows"), "shares_saves_per_1k": round(k("shares") + k("saves"), 2),
            "comments_per_1k": k("comments"), "watch_ratio": round(sum(watch) / len(watch), 2) if watch else None}


def update_store(store, posts, cfg, t_now):
    since = parse_t(cfg["since"] + "T00:00:00Z")
    for p in posts:
        sent = parse_t(p.get("sentAt") or p.get("dueAt"))
        if not sent or sent < since:
            continue
        rec = store.setdefault(p["id"], {"id": p["id"], "sent": p.get("sentAt") or p.get("dueAt"), "snapshots": {}})
        rec.update(title=(p.get("text") or "").split("\n")[0][:90], format=fmt_of(p),
                   tags=sorted(t["name"] for t in (p.get("tags") or [])), metrics=metrics_of(p),
                   metrics_at=p.get("metricsUpdatedAt"))
        if rec.get("duration"):
            rec["metrics"]["duration"] = rec["duration"]
        age_h = (t_now - sent).total_seconds() / 3600
        for h in cfg["snapshots_hours"]:
            if age_h >= h and str(h) not in rec["snapshots"]:
                rec["snapshots"][str(h)] = dict(rec["metrics"], taken=t_now.strftime("%Y-%m-%dT%H:%MZ"))
    return store


def best_metrics(rec):
    """Prefer the 7-day snapshot so posts of different ages compare fairly."""
    s = rec.get("snapshots", {})
    return s.get("168") or s.get("72") or rec.get("metrics", {})


def experiments(store, cfg):
    res = {}
    for code, ex in cfg["experiments"].items():
        arms = {}
        for arm, tag in ex["arms"].items():
            recs = sorted((r for r in store.values() if tag in r.get("tags", [])), key=lambda r: r["sent"])
            done = [r for r in recs if "72" in r.get("snapshots", {})]
            arms[arm] = {"tag": tag, "n": len(recs), "n_measured": len(done), "last": recs[-1]["sent"] if recs else "",
                         **rates([best_metrics(r) for r in done])}
        complete = all(a["n_measured"] >= ex["per_arm"] for a in arms.values())
        verdict = None
        if complete and len(arms) == 2:
            (a1, v1), (a2, v2) = arms.items()
            m1, m2 = v1.get(ex["metric"]) or 0, v2.get(ex["metric"]) or 0
            if m2 >= m1 * ex["win_ratio"] and m2 > 0:
                verdict = a2
            elif m1 >= m2 * ex["win_ratio"] and m1 > 0:
                verdict = a1
            else:
                verdict = "pa dallim"
        elif complete and len(arms) == 1:
            a = next(iter(arms.values()))
            verdict = "mbi bazën" if (a.get(ex["metric"]) or 0) >= ex.get("baseline", 0) * 2 else "nën pritjet"
        # next arm: the one with fewer posts; tie -> the one not used last
        if len(arms) == 2 and not complete:
            order = sorted(arms, key=lambda k: (arms[k]["n"], arms[k]["last"]))
            nxt = order[0]
        else:
            nxt = None
        res[code] = {"name": ex["name"], "arms": arms, "complete": complete, "verdict": verdict, "next": nxt}
    return res


def nf(x):
    return ("%.1f" % x).replace(".", ",") if isinstance(x, (int, float)) else "s'ka"


def report(store, cfg, followers, exps, t_now):
    recs = sorted(store.values(), key=lambda r: r["sent"], reverse=True)
    allr = rates([best_metrics(r) for r in recs])
    last = followers["history"][-1]
    nxt = next((s for s in cfg["stages"] if s > last["followers"]), cfg["goal"])
    L = ["# Growth report @diamantbajra", "", "Gjeneruar pa AI më %s UTC nga growth/metrics.py." % t_now.strftime("%d.%m.%Y %H:%M"), "",
         "## KPI", "", "| Metrika | Vlera | Synimi |", "|---|---|---|",
         "| Ndjekës | %s (%s, %s) | etapa %s |" % (last["followers"], last["date"], last["source"], nxt),
         "| Progresi drejt 100K | %s%% | |" % nf(last["followers"] / cfg["goal"] * 100),
         "| Postime (nga %s) | %d | |" % (cfg["since"], allr["posts"]),
         "| Reach gjithsej / median | %d / %d | |" % (allr["reach"], allr["median_reach"]),
         "| Follows për 1.000 reach | %s | %s |" % (nf(allr["follows_per_1k"]), nf(cfg["targets"]["follows_per_1k"])),
         "| Shares + saves për 1.000 reach | %s | %s |" % (nf(allr["shares_saves_per_1k"]), nf(cfg["targets"]["shares_saves_per_1k"])), ""]
    L += ["## Sipas formatit", "", "| Formati | Postime | Reach median | Follows/1k | Shares+saves/1k |", "|---|---|---|---|---|"]
    for f in ("reel", "carousel", "photo"):
        r = rates([best_metrics(x) for x in recs if x["format"] == f])
        if r["posts"]:
            L.append("| %s | %d | %d | %s | %s |" % (f, r["posts"], r["median_reach"], nf(r["follows_per_1k"]), nf(r["shares_saves_per_1k"])))
    L += ["", "## Eksperimentet", ""]
    for code, e in exps.items():
        L.append("**%s %s**: %s" % (code, e["name"], ("VENDIM: " + e["verdict"]) if e["complete"] else "në vazhdim, radhazi: %s" % (e["next"] or "-")))
        for arm, a in e["arms"].items():
            L.append("- %s (%s): %d postime, %d të matura; follows/1k %s; shares+saves/1k %s; shikimi %s" % (
                arm, a["tag"], a["n"], a["n_measured"], nf(a["follows_per_1k"]), nf(a["shares_saves_per_1k"]),
                nf(a["watch_ratio"] * 100) + "%" if a["watch_ratio"] is not None else "s'ka"))
        L.append("")
    L += ["## Postimet", "", "| Data | Formati | Etiketat | Reach | Follows | Shares | Saves | Postimi |", "|---|---|---|---|---|---|---|---|"]
    for r in recs:
        m = best_metrics(r)
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (r["sent"][:10], r["format"], ", ".join(r["tags"]), m.get("reach", ""),
                 m.get("follows", ""), m.get("shares", ""), m.get("saves", ""), r["title"].replace("|", "/")))
    brief = "GROWTH %s: %d postime, reach %d, follows/1k %s, shares+saves/1k %s, ndjekës %s (%s)." % (
        t_now.strftime("%d.%m"), allr["posts"], allr["reach"], nf(allr["follows_per_1k"]), nf(allr["shares_saves_per_1k"]),
        last["followers"], last["date"])
    for code in ("E2", "E3"):
        e = exps.get(code)
        if e:
            brief += " %s: %s." % (code, ("mbyllur, " + e["verdict"]) if e["complete"] else "radhazi %s (etiketa %s)" % (e["next"], e["arms"][e["next"]]["tag"]))
    return "\n".join(L) + "\n", brief


def main(argv):
    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
    t_now = now()
    fixture = argv[1] if len(argv) > 1 else None
    key = os.environ.get("BUFFER_API_KEY", "").strip()
    if fixture:
        posts = json.load(open(fixture, encoding="utf-8"))
    elif not key:
        print("BUFFER_API_KEY mungon: shto sekretin te repo (Settings > Secrets > Actions).")
        return 2
    else:
        try:
            posts = fetch_buffer(cfg, key)
        except (urllib.error.URLError, RuntimeError, KeyError, ValueError) as e:
            print("Gabim nga Buffer:", e)
            return 2
    store = update_store(load_json(os.path.join(DATA, "metrics.json"), {}), posts, cfg, t_now)
    followers = load_json(os.path.join(DATA, "followers.json"), {"history": [cfg["followers_baseline"]]})
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if token and not fixture:
        try:
            ig = fetch_instagram(token)
            if ig.get("followers"):
                day = t_now.strftime("%Y-%m-%d")
                followers["history"] = [h for h in followers["history"] if h["date"] != day]
                followers["history"].append({"date": day, "followers": ig["followers"], "source": "Instagram API",
                                             "insights": ig.get("insights"), "insights_error": ig.get("insights_error")})
        except (urllib.error.URLError, ValueError) as e:
            print("Instagram API nuk u lexua:", str(e)[:200])
    exps = experiments(store, cfg)
    rep, brief = report(store, cfg, followers, exps, t_now)
    os.makedirs(DATA, exist_ok=True)
    save_json(os.path.join(DATA, "metrics.json"), store)
    save_json(os.path.join(DATA, "followers.json"), followers)
    save_json(os.path.join(DATA, "experiments.json"), exps)
    open(os.path.join(DATA, "growth_report.md"), "w", encoding="utf-8").write(rep)
    open(os.path.join(DATA, "growth_brief.txt"), "w", encoding="utf-8").write(brief + "\n")
    print(brief)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
