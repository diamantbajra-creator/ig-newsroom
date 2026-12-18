#!/usr/bin/env python3
"""Replay the real fired events from data/state.db through the current gate, without any AI call.

Answers: of the events that woke Claude before the token gate, which would wake it now, and when?
Usage: python3 tools/replay_gate.py [path/to/state.db]
"""
import datetime as dt, json, os, sqlite3, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "monitor"))
import monitor as M

UTC = dt.timezone.utc
P = lambda s: dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def main(path):
    cfg = M.load("config.json")
    old = sqlite3.connect(path)
    hist = old.execute("select o.id,o.event_id,o.payload,o.created,o.session_url,e.title from outbox o join events e on e.id=o.event_id order by o.created,o.id").fetchall()
    sim = sqlite3.connect(":memory:"); sim.executescript(M.SCHEMA)
    for row in old.execute("select key,title,url,date from published"):
        sim.execute("insert into published values(?,?,?,?)", row)
    fired = []
    clock = [P(hist[0][3])]
    mon = M.Monitor(sim, cfg, [], fire=lambda p: (fired.append((clock[0], json.loads(p))) or (True, "sim")), clock=lambda: clock[0], log=lambda *_: None)
    decisions = {}
    pending = list(hist)
    t, end = P(hist[0][3]), max(P(h[3]) for h in hist) + dt.timedelta(hours=14)
    while t <= end:
        clock[0] = t
        while pending and P(pending[0][3]) <= t:
            oid, eid, payload, created, sess, title = pending.pop(0)
            p = json.loads(payload)
            tier = p["reasons"][0].split(":")[1].split("+")[0]
            pub = P(p["published"]) if p.get("published") else P(created)
            sc, reasons = M.score_event(f"{title} {p.get('excerpt','')}", tier, cfg, pub, len(p.get("domains", [])), P(created))
            political = any(k in f"{title} {p.get('excerpt','')}".lower() for k in cfg["political_terms"])
            sim.execute("insert into events(id,title,tokens,first_seen,last_seen,status,score) values(?,?,?,?,?,?,?)",
                        (eid, title, json.dumps(sorted(M.tokens(title))), created, created, "new", sc))
            if sc < cfg["thresholds"]["fire_at"] and p["kind"] != "risk":
                decisions[eid] = f"score {sc} < 75 (noise/political rules)"; continue
            dup = mon.recently_fired(eid, title, P(created))
            if dup:
                decisions[eid] = dup; continue
            if political:
                p["kind"] = "review"
            sim.execute("update events set status='fired', fired_at=? where id=?", (created, eid))
            sim.execute("insert into outbox(event_id,payload,created) values(?,?,?)", (eid, json.dumps(p, ensure_ascii=False), created))
        mon.flush(t)
        t += dt.timedelta(minutes=30)
    for (eid, st) in sim.execute("select event_id,status from outbox"):
        decisions.setdefault(eid, st)
    fired_ids = {p["event_id"]: when for when, p in fired}
    print(f"before: {len(hist)} AI runs | after: {len(fired)} AI runs")
    for oid, eid, payload, created, sess, title in hist:
        d = f"FIRE at {M.iso(fired_ids[eid])}" if eid in fired_ids else decisions.get(eid)
        print(f"#{eid:<5} queued {created}  {d:<34} {title[:70]}")
    return len(hist), len(fired)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "state.db"))
