#!/usr/bin/env python3
"""Where every event is: QUEUED / PROCESSING / PUBLISHED / SKIPPED / FAILED / EXPIRED / REVIEW (no AI)."""
import os, sqlite3, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "monitor"))
import monitor as M

con = M.db_open(os.path.join(M.ROOT, "data", "state.db"))
m = M.Monitor(con, M.load("config.json"), M.load("sources.json"))
print(json.dumps(m.states(), indent=1))
for oid, st, oc, ev, pl, sent in con.execute("select id,status,outcome,event_id,payload,sent_at from outbox order by id desc limit 15"):
    p = json.loads(pl) if pl.startswith("{") and len(pl) > 2 else {}
    print(f"{M.Monitor.label(st, oc):10} #{ev} {p.get('priority') or p.get('kind', ''):12} {(p.get('title') or '')[:70]}  sent={sent}")
