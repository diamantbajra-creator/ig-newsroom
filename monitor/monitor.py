#!/usr/bin/env python3
"""Deterministic, zero-LLM news monitor for the @diamantbajra newsroom.

Polls RSS/Atom feeds and link listings with conditional HTTP requests,
dedupes and clusters items, scores them 0-100 with fixed rules, and fires
the Claude routine only for events that cross the threshold.

Exit codes: 0 ok, 2 attention needed (budget reached, paused, auth error).
GitHub Actions emails the repo owner when a run fails, which is the
notification channel for budget and pause events.
"""
import datetime as dt, hashlib, html, json, os, re, socket, sqlite3, sys, time
import urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UA = "ig-newsroom-monitor/1.0 (+github actions)"
STOP = set("the a an of to in on for and or with by is are at from as its it this that new how why what your you we our "
           "dhe në të i e për me nga një që se si është janë ka kanë do po".split())


def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


# ---------- storage ----------
SCHEMA = """
create table if not exists sources(id text primary key, etag text, last_modified text, body_hash text,
  baselined integer default 0, last_status integer, last_checked text, fail_count integer default 0);
create table if not exists items(url text primary key, source text, title text, published text, fp text,
  event_id integer, seen_at text);
create table if not exists events(id integer primary key autoincrement, title text, tokens text, first_seen text,
  last_seen text, score integer default 0, status text default 'new', domains text default '[]',
  primary_url text, fired_at text, fire_count integer default 0, reasons text);
create table if not exists outbox(id integer primary key autoincrement, event_id integer, payload text,
  status text default 'pending', attempts integer default 0, created text, last_error text, session_url text,
  sent_at text, est_tokens integer default 0);
create table if not exists published(key text primary key, title text, url text, date text);
create table if not exists notices(day text, kind text, primary key(day, kind));
create table if not exists gate(key text primary key, value text);
"""


def db_open(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    migrate(con)
    return con


def migrate(con):
    """Add the columns of the token gate to databases created before it."""
    cols = {r[1] for r in con.execute("pragma table_info(outbox)")}
    if "sent_at" not in cols:
        con.execute("alter table outbox add column sent_at text")
        # before this column existed the send time was not stored; the queue time is the best estimate
        con.execute("update outbox set sent_at=created where status='sent'")
    if "est_tokens" not in cols:
        con.execute("alter table outbox add column est_tokens integer default 0")


# ---------- normalisation ----------
def canonical(url):
    p = urllib.parse.urlsplit(url.strip())
    host = p.netloc.lower().removeprefix("www.").removeprefix("amp.")
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
         if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref", "oc", "ved"))]
    path = re.sub(r"/(amp|index\.html?)/?$", "/", p.path).rstrip("/") or "/"
    return urllib.parse.urlunsplit(("https", host, path, urllib.parse.urlencode(q), ""))


def norm_title(t):
    t = html.unescape(re.sub(r"<[^>]+>", " ", t or ""))
    t = re.sub(r"\s+[-|–—]\s+[^-|–—]{2,40}$", "", t)  # drop " - Publisher" suffixes (Google News)
    return re.sub(r"\s+", " ", t).strip()


def tokens(t):
    return {w for w in re.findall(r"[\wëçÇË]+", t.lower()) if len(w) > 2 and w not in STOP}


def fingerprint(t):
    return hashlib.sha1(" ".join(sorted(tokens(t))).encode()).hexdigest()


def jaccard(a, b):
    return len(a & b) / max(1, len(a | b))


# ---------- fetching ----------
def http_get(url, etag=None, last_modified=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    if etag:
        req.add_header("If-None-Match", etag)
    if last_modified:
        req.add_header("If-Modified-Since", last_modified)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.headers.get("ETag"), r.headers.get("Last-Modified")
    except urllib.error.HTTPError as e:
        return e.code, b"", None, None


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    for f in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            d = dt.datetime.strptime(s.replace("Z", "+0000") if "T" in s else s, f)
            return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return None


def parse_feed(body):
    root = ET.fromstring(body)
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        g = {c.tag.split("}")[-1]: c for c in el}
        title = (g.get("title").text if g.get("title") is not None else "") or ""
        link = ""
        if g.get("link") is not None:
            link = g["link"].text or g["link"].get("href") or ""
        for c in el:
            if c.tag.split("}")[-1] == "link" and c.get("rel", "alternate") == "alternate" and c.get("href"):
                link = c.get("href")
        date = None
        for k in ("pubDate", "published", "updated", "date"):
            if g.get(k) is not None:
                date = parse_date(g[k].text)
                if date:
                    break
        desc = ""
        for k in ("description", "summary", "content"):
            if g.get(k) is not None and g[k].text:
                desc = g[k].text
                break
        src = g.get("source")
        out.append({"title": norm_title(title), "url": link.strip(), "published": date,
                    "summary": norm_title(desc)[:400], "publisher": (src.text if src is not None else None)})
    return out


class LinkParser(HTMLParser):
    def __init__(self, base, pattern):
        super().__init__()
        self.base, self.rx, self.links, self._href, self._txt = base, re.compile(pattern), {}, None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._href, self._txt = urllib.parse.urljoin(self.base, href).split("#")[0], []

    def handle_data(self, d):
        if self._href:
            self._txt.append(d)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            t = norm_title(" ".join(self._txt))
            if self.rx.match(self._href) and len(t) > 12:
                self.links.setdefault(self._href, t)
            self._href = None


def parse_links(body, base, pattern):
    p = LinkParser(base, pattern)
    p.feed(body.decode("utf-8", "replace"))
    return [{"title": t, "url": u, "published": None, "summary": "", "publisher": None} for u, t in p.links.items()]


# ---------- scoring ----------
def score_event(ev_text, tier, cfg, published, n_domains, t_now):
    text = ev_text.lower()
    reasons, s = [], cfg["tiers"].get(tier, 10)
    reasons.append(f"tier:{tier}+{s}")
    ent = max([w for k, w in cfg["entities"].items() if k in text] or [0])
    if ent:
        s += min(ent, 25); reasons.append(f"entity+{min(ent, 25)}")
    if any(k in text for k in cfg["action_terms"]):
        s += cfg["action_bonus"]; reasons.append(f"action+{cfg['action_bonus']}")
    kosovo = any(k in text for k in cfg["kosovo_terms"])
    topic = any(k in text for k in cfg["kosovo_topic_terms"])
    ks_topic = kosovo and topic
    regional = (not kosovo) and any(k in text for k in cfg["regional_terms"])
    if kosovo:
        s += cfg["kosovo_bonus"]; reasons.append(f"kosovo+{cfg['kosovo_bonus']}")
        if ks_topic:
            s += cfg["kosovo_topic_bonus"]; reasons.append(f"kosovo-topic+{cfg['kosovo_topic_bonus']}")
    elif regional:
        s += cfg["regional_bonus"]; reasons.append(f"regional+{cfg['regional_bonus']}")
    if any(k in text for k in cfg.get("political_terms", [])):
        s -= cfg["political_penalty"]; reasons.append(f"political-{cfg['political_penalty']}")
    if any(k in text for k in cfg["noise_terms"]):
        s -= cfg["noise_penalty"]; reasons.append(f"noise-{cfg['noise_penalty']}")
    age_h = (t_now - published).total_seconds() / 3600 if published else 0
    if age_h > cfg["window_hours"]:
        return 0, reasons + ["stale"]
    for lim, b in cfg["recency_bonus"]:
        if age_h <= lim:
            s += b; reasons.append(f"recency+{b}"); break
    extra = min(cfg["extra_source_cap"], cfg["extra_source_bonus"] * max(0, n_domains - 1))
    if extra:
        s += extra; reasons.append(f"sources+{extra}")
    if not ent and not ks_topic and not (regional and topic):
        s = min(s, 45); reasons.append("off-topic-cap")
    return max(0, min(100, s)), reasons


def is_risk(text, cfg):
    t = text.lower()
    return any(k in t for k in cfg["risk_terms"])


# ---------- core ----------
class Monitor:
    def __init__(self, con, cfg, sources, fetch=http_get, fire=None, clock=now, log=print, usage=None):
        self.con, self.cfg, self.sources, self.fetch, self.clock, self.log = con, cfg, sources, fetch, clock, log
        self.usage = usage if usage is not None else {}  # session id -> measured total tokens
        self.fire = fire or fire_routine
        self.stats = {"checked": 0, "not_modified": 0, "new_items": 0, "ignored": 0, "held": 0, "duplicates": 0,
                      "review": 0, "expired": 0, "deferred": 0, "fired": 0, "ai_calls": 0, "est_tokens": 0, "held_for_capacity": 0, "errors": 0}
        self.attention = []

    def published_match(self, toks):
        for (key, title) in self.con.execute("select key,title from published"):
            if jaccard(toks, tokens(title)) >= self.cfg["cluster_similarity"]:
                return True
        return False

    def find_event(self, url, toks, t_now):
        r = self.con.execute("select event_id from items where url=?", (url,)).fetchone()
        if r:
            return r[0]
        since = iso(t_now - dt.timedelta(hours=self.cfg["window_hours"]))
        best, bid = 0, None
        for eid, tk in self.con.execute("select id,tokens from events where last_seen>=?", (since,)):
            j = jaccard(toks, set(json.loads(tk)))
            if j > best:
                best, bid = j, eid
        return bid if best >= self.cfg["cluster_similarity"] else None

    def ingest(self, src, it, t_now):
        url = canonical(it["url"]) if it["url"] else None
        if not url or not it["title"]:
            return None
        if self.con.execute("select 1 from items where url=?", (url,)).fetchone():
            return None
        fp = fingerprint(it["title"])
        dup = self.con.execute("select event_id from items where fp=?", (fp,)).fetchone()
        toks = tokens(it["title"])
        eid = dup[0] if dup else self.find_event(url, toks, t_now)
        domain = (it.get("publisher") or urllib.parse.urlsplit(url).netloc).lower()
        if eid is None:
            cur = self.con.execute("insert into events(title,tokens,first_seen,last_seen,domains,primary_url) values(?,?,?,?,?,?)",
                                   (it["title"], json.dumps(sorted(toks)), iso(t_now), iso(t_now), json.dumps([domain]), url))
            eid = cur.lastrowid
        else:
            doms = set(json.loads(self.con.execute("select domains from events where id=?", (eid,)).fetchone()[0]))
            doms.add(domain)
            self.con.execute("update events set last_seen=?, domains=? where id=?", (iso(t_now), json.dumps(sorted(doms)), eid))
            if src["tier"] == "primary":
                self.con.execute("update events set primary_url=? where id=?", (url, eid))
        self.con.execute("insert into items values(?,?,?,?,?,?,?)",
                         (url, src["id"], it["title"], iso(it["published"]) if it["published"] else None, fp, eid, iso(t_now)))
        self.stats["new_items"] += 1
        return eid, url

    def evaluate(self, eid, src, it, t_now):
        ev = self.con.execute("select title,status,domains,fire_count,primary_url from events where id=?", (eid,)).fetchone()
        title, status, doms, fires, purl = ev
        n = len(json.loads(doms))
        text = f"{title} {it['title']} {it.get('summary','')}"
        sc, reasons = score_event(text, src["tier"], self.cfg, it["published"] or t_now, n, t_now)
        risk = is_risk(text, self.cfg) and src["tier"] in ("primary", "media")
        th = self.cfg["thresholds"]
        if self.published_match(tokens(title)) and not risk:
            self.con.execute("update events set status='published_before', score=? where id=?", (sc, eid)); return
        if status == "fired":
            material = any(k in text.lower() for k in self.cfg["material_terms"])
            if not (material and sc >= th["refire_at"] and fires < 2):
                return
            reasons.append("material-update")
        if risk:
            sc = max(sc, th["fire_at"]); reasons.append("risk")
        elif sc >= th["fire_at"] and "material-update" not in reasons:
            dup = self.recently_fired(eid, title, t_now)
            if dup:
                self.con.execute("update events set status='duplicate', score=max(score,?), reasons=? where id=? and status!='fired'",
                                 (sc, json.dumps(reasons + [dup]), eid)); self.stats["duplicates"] += 1; return
        if sc < th["ignore_below"]:
            self.con.execute("update events set status=?, score=max(score,?), reasons=? where id=? and status!='fired'",
                             ("ignored", sc, json.dumps(reasons), eid)); self.stats["ignored"] += 1; return
        if sc < th["fire_at"]:
            self.con.execute("update events set status='held', score=max(score,?), reasons=? where id=? and status!='fired'",
                             (sc, json.dumps(reasons), eid)); self.stats["held"] += 1; return
        self.queue(eid, sc, reasons, risk, it)

    def product_keys(self, text):
        """Named products in a title: a known entity plus the word after it ("gemini titanium", "gemini live")."""
        words = [w for w in re.findall(r"[\wëçÇË.-]+", text.lower()) if w not in STOP]
        min_w = self.cfg["gate"]["product_min_entity_weight"]
        keys = set()
        for i, w in enumerate(words[:-1]):
            for k, weight in self.cfg["entities"].items():
                if weight >= min_w and w == k.strip():
                    keys.add(f"{w} {words[i + 1]}")
        return keys

    def recently_fired(self, eid, title, t_now):
        """Deterministic duplicate check against events that already woke Claude (not only published ones)."""
        g = self.cfg["gate"]
        toks, keys = tokens(title), self.product_keys(title)
        since = iso(t_now - dt.timedelta(days=g["fired_lookback_days"]))
        for fid, ftitle in self.con.execute("select id,title from events where status='fired' and id!=? and fired_at>=?", (eid, since)):
            if jaccard(toks, tokens(ftitle)) >= g["fired_similarity"]:
                return f"dup-of:{fid}"
            same = keys & self.product_keys(ftitle)
            if same:
                return f"same-product:{sorted(same)[0]}:{fid}"
        return None

    def gate_get(self, key, default=None):
        r = self.con.execute("select value from gate where key=?", (key,)).fetchone()
        return r[0] if r else default

    def gate_set(self, key, value):
        self.con.execute("insert or replace into gate values(?,?)", (key, str(value)))

    @staticmethod
    def window_start(t, kind):
        d = t.date()
        d = {"day": d, "week": d - dt.timedelta(days=d.weekday()), "month": d.replace(day=1)}[kind]
        return d.isoformat() + "T00:00:00Z"

    def used(self, since):
        """Runs and tokens fired since a window start. Measured tokens of the session when known, otherwise the estimate."""
        n = tokens = 0
        for url, est in self.con.execute("select session_url, est_tokens from outbox where status in ('sent','uncertain') and sent_at>=?", (since,)):
            n += 1
            tokens += self.usage.get((url or "").rsplit("/", 1)[-1], est or self.cfg["budget"]["est_tokens_per_run"])
        return n, tokens

    def hold_until(self, t_now):
        """When Claude activation may resume: the later of the automatic back-off and a manual hold (data/hold_until.txt)."""
        holds = [self.gate_get("hold_until")]
        path = os.path.join(ROOT, "data", "hold_until.txt")
        if os.path.exists(path):
            holds.append(open(path, encoding="utf-8").read().strip() or None)
        holds = [h for h in holds if h and h > iso(t_now)]
        return max(holds) if holds else None

    def register_failure(self, t_now, info):
        """Capacity-aware back-off: one retry window that grows, instead of a retry on every 30-minute cycle."""
        h = self.cfg["budget"]["hold"]
        level = int(self.gate_get("hold_level", 0)) + 1
        delay = min(h["base_minutes"] * 2 ** (level - 1), h["max_minutes"]) * 60
        m = re.search(r"retry-after=(\d+)", info)
        if m:
            delay = max(delay, min(int(m.group(1)), h["max_minutes"] * 60))
        until = iso(t_now + dt.timedelta(seconds=delay))
        self.gate_set("hold_level", level); self.gate_set("hold_until", until)
        return until

    def budget_ok(self, t_now):
        """Runs and tokens are counted on the day/week/month they were SENT (fire time), never the queue day.
        These are limits on the share of the Claude subscription this routine may use; dollars play no role."""
        b = self.cfg["budget"]
        est = b["est_tokens_per_run"]
        for kind in ("day", "week", "month"):
            n, tok = self.used(self.window_start(t_now, kind))
            if n >= b[f"max_fires_per_{kind}"] or tok + est > b[f"max_tokens_per_{kind}"]:
                return "limit"
        last = self.con.execute("select max(sent_at) from outbox where status in ('sent','uncertain')").fetchone()[0]
        if last and (t_now - dt.datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)).total_seconds() < b["min_gap_minutes"] * 60:
            return "gap"
        return "ok"

    def route(self, kind, created, t_now):
        """Event Router for the newsroom: decides without AI whether an event may wake Claude now."""
        g = self.cfg["gate"]
        if kind == "risk":
            return "fire"                      # account safety is never deferred
        if kind == "review" and g["review_without_ai"]:
            return "review"                    # political/institutional: Diamant decides, no AI run
        age_h = (t_now - dt.datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)).total_seconds() / 3600
        if age_h > g["max_queue_age_hours"]:
            return "expired"                   # waited too long to still be news
        h = t_now.astimezone(ZoneInfo(g["timezone"])).hour
        qs, qe = g["quiet_start_hour"], g["quiet_end_hour"]
        if (h >= qs or h < qe) if qs > qe else (qs <= h < qe):
            return "defer"                     # nothing gets posted at night; wait for the morning
        return "fire"

    def notice_once(self, kind, t_now, msg):
        day = t_now.strftime("%Y-%m-%d")
        if self.con.execute("insert or ignore into notices values(?,?)", (day, kind)).rowcount:
            self.attention.append(msg)
        self.log("NOTICE " + msg)

    def queue(self, eid, sc, reasons, risk, it):
        title, purl, doms, first = self.con.execute("select title,primary_url,domains,first_seen from events where id=?", (eid,)).fetchone()
        support = [u for (u,) in self.con.execute("select url from items where event_id=? and url!=? limit 5", (eid, purl))]
        political = any(k in (title or "").lower() or k in (it.get("summary") or "").lower() for k in self.cfg.get("political_terms", []))
        payload = {"event_id": eid, "kind": "risk" if risk else ("review" if political else "news"), "score": sc, "reasons": reasons, "title": title,
                   "source": purl, "published": iso(it["published"]) if it["published"] else first,
                   "excerpt": (it.get("summary") or "")[:400], "supporting": support, "domains": json.loads(doms),
                   "recent": self.recent_topics()}
        self.con.execute("update events set status='fired', score=?, reasons=?, fired_at=?, fire_count=fire_count+1 where id=?",
                         (sc, json.dumps(reasons), iso(self.clock()), eid))
        self.con.execute("insert into outbox(event_id,payload,created) values(?,?,?)", (eid, json.dumps(payload, ensure_ascii=False), iso(self.clock())))

    def recent_topics(self):
        """Titles already handled, so the run can check duplicates without reading the whole log."""
        n = self.cfg["gate"]["recent_topics_in_payload"]
        rows = self.con.execute("select title from published order by date desc limit ?", (n,)).fetchall()
        rows += self.con.execute("select title from events where status='fired' order by fired_at desc limit ?", (n,)).fetchall()
        seen, out = set(), []
        for (t,) in rows:
            if t and t not in seen:
                seen.add(t); out.append(t[:90])
        return out[:n]

    def flush(self, t_now):
        paused = self.cfg.get("paused") or os.path.exists(os.path.join(ROOT, "PAUSED"))
        rows = self.con.execute("select o.id,o.payload,o.attempts,o.created from outbox o where o.status in ('pending','retry') "
                                "order by json_extract(o.payload,'$.kind')='risk' desc, json_extract(o.payload,'$.score') desc, o.id").fetchall()
        if rows and paused:
            self.notice_once("paused", t_now, f"Paused: {len(rows)} event(s) waiting, nothing sent."); return
        est = self.cfg["budget"]["est_tokens_per_run"]
        sent_now = 0
        hold = self.hold_until(t_now)
        if rows and hold:
            self.stats["held_for_capacity"] = len(rows)
            self.notice_once("capacity", t_now, f"Claude activation waits until {hold} (subscription capacity / rate limit); "
                             f"{len(rows)} event(s) queued. Monitoring continues without AI; no retries until then.")
            return
        for oid, payload, att, created in rows:
            kind = json.loads(payload).get("kind")
            decision = self.route(kind, created, t_now)
            if decision == "review":
                self.con.execute("update outbox set status='review' where id=?", (oid,)); self.stats["review"] += 1
                self.notice_once("review", t_now, "Political/institutional event(s) wait for Diamant's manual review (data/review.json); no AI was used.")
                continue
            if decision == "expired":
                self.con.execute("update outbox set status='expired' where id=?", (oid,)); self.stats["expired"] += 1; continue
            if decision == "defer":
                self.stats["deferred"] += 1; continue
            budget = self.budget_ok(t_now)
            if budget == "limit":
                self.notice_once("budget", t_now, "Run/token share of the subscription reached for the day, week or month; events wait in outbox, no AI until it allows one."); return
            if budget == "gap" or sent_now >= self.cfg["budget"]["max_fires_per_run"]:
                self.stats["deferred"] += 1; continue
            ok, info = self.fire(payload)
            if ok:
                sent_now += 1
                self.stats["fired"] += 1; self.stats["ai_calls"] += 1; self.stats["est_tokens"] += est
                self.con.execute("update outbox set status='sent', attempts=?, session_url=?, sent_at=?, est_tokens=? where id=?",
                                 (att + 1, info, iso(t_now), est, oid))
                self.gate_set("hold_level", 0); self.gate_set("hold_until", "")
            elif info == "auth":
                self.con.execute("update outbox set status='retry', attempts=?, last_error=? where id=?", (att + 1, info, oid))
                self.notice_once("auth", t_now, "Routine token rejected (401/403). Regenerate it and update the secret."); return
            elif info.startswith("uncertain"):
                # the request may have started a run; never retry, or the same event could start a second session
                self.stats["ai_calls"] += 1; self.stats["est_tokens"] += est
                self.con.execute("update outbox set status='uncertain', attempts=?, last_error=?, sent_at=?, est_tokens=? where id=?",
                                 (att + 1, info, iso(t_now), est, oid))
                self.notice_once("uncertain", t_now, f"Routine call timed out; not retried to avoid a duplicate run: {info}")
            else:
                st = "failed" if att + 1 >= 6 else "retry"
                self.con.execute("update outbox set status=?, attempts=?, last_error=? where id=?", (st, att + 1, info, oid))
                until = self.register_failure(t_now, info)
                self.notice_once("capacity", t_now, f"Claude activation failed ({info}); waiting until {until} before any retry. Monitoring continues without AI.")
                if st == "failed":
                    self.notice_once("failed", t_now, f"Gave up firing event after 6 attempts: {info}")
                return

    def run(self):
        t_now = self.clock()
        for src in self.sources:
            row = self.con.execute("select etag,last_modified,body_hash,baselined,fail_count from sources where id=?", (src["id"],)).fetchone()
            if not row:
                self.con.execute("insert into sources(id) values(?)", (src["id"],)); row = (None, None, None, 0, 0)
            etag, lm, bh, baselined, fails = row
            self.stats["checked"] += 1
            if "news.google." in src["url"] and self.fetch is http_get:
                time.sleep(2)  # Google News rate-limits bursts
            try:
                status, body, n_etag, n_lm = self.fetch(src["url"], etag, lm)
            except Exception as e:  # network
                status, body, n_etag, n_lm = 0, b"", None, None
                self.log(f"fetch error {src['id']}: {e}")
            self.con.execute("update sources set last_status=?, last_checked=? where id=?", (status, iso(t_now), src["id"]))
            if status == 304:
                self.stats["not_modified"] += 1; continue
            if status != 200:
                self.stats["errors"] += 1
                self.con.execute("update sources set fail_count=fail_count+1 where id=?", (src["id"],)); continue
            h = hashlib.sha256(body).hexdigest()
            self.con.execute("update sources set etag=?, last_modified=?, body_hash=?, fail_count=0 where id=?", (n_etag, n_lm, h, src["id"]))
            if h == bh:
                self.stats["not_modified"] += 1; continue
            try:
                items = parse_feed(body) if src["type"] == "rss" else parse_links(body, src["url"], src["pattern"])
            except ET.ParseError as e:
                self.stats["errors"] += 1; self.log(f"parse error {src['id']}: {e}"); continue
            for it in items:
                r = self.ingest(src, it, t_now)
                if r and baselined:
                    self.evaluate(r[0], src, it, t_now)
            if not baselined:
                self.con.execute("update sources set baselined=1 where id=?", (src["id"],))
                self.con.execute("update events set status='baseline' where status='new'")
        self.flush(t_now)
        self.con.commit()
        return self.stats


# ---------- routine call ----------
def build_text(payload):
    p = json.loads(payload)
    lines = [f"NGJARJE {p['kind'].upper()} #{p['event_id']} (pikë {p['score']}/100: {', '.join(p['reasons'])})",
             f"Titulli: {p['title']}", f"Burimi: {p['source']}", f"Data: {p['published']}"]
    if p["excerpt"]:
        lines.append(f"Ekstrakti: {p['excerpt']}")
    if p["supporting"]:
        lines.append("Burime mbështetëse: " + " | ".join(p["supporting"]))
    if p.get("recent"):
        lines.append("Tema të trajtuara së fundmi (kontrolli i dyfishimit, mos lexo gjithë log.json për këtë): " + " | ".join(p["recent"]))
    brief = os.path.join(ROOT, "data", "growth_brief.txt")
    if os.path.exists(brief):
        line = open(brief, encoding="utf-8").read().strip().splitlines()
        if line:
            lines.append(line[0][:400])  # one line of KPIs from growth/metrics.py, computed without AI
    if p["kind"] == "review":
        lines.append("POLITIKË/INSTITUCION: REQUIRES_MANUAL_REVIEW. Mos planifiko në Buffer; ruaje vetëm si draft dhe kërko aprovimin e Diamantit (redaksia.md).")
    return "\n".join(lines)


def fire_routine(payload):
    url = os.environ.get("ROUTINE_FIRE_URL") or "https://api.anthropic.com/v1/claude_code/routines/trig_017DoZb4Vg1gBu1T4JTWxjjd/fire"
    tok = (os.environ.get("ROUTINE_FIRE_TOKEN") or "").strip()
    text = build_text(payload)
    if not url or not tok:
        print("DRY-RUN fire:\n" + text)
        return True, "dry-run"
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(), method="POST", headers={
        "Authorization": f"Bearer {tok}", "anthropic-version": "2026-10-21", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return True, json.loads(r.read()).get("claude_code_session_url", "")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "auth"
        ra = e.headers.get("Retry-After") if e.headers else None
        return False, f"http {e.code}" + (f" retry-after={int(ra)}" if ra and ra.strip().isdigit() else "")
    except (TimeoutError, socket.timeout) as e:
        return False, f"uncertain timeout {e}"
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            return False, f"uncertain timeout {e.reason}"
        return False, f"net {e.reason}"  # no connection was made: safe to retry
    except Exception as e:
        return False, f"uncertain {e}"


def sync_published(con):
    path = os.path.join(ROOT, "data", "published.json")
    if os.path.exists(path):
        for p in json.load(open(path, encoding="utf-8")):
            con.execute("insert or ignore into published values(?,?,?,?)", (p.get("id") or p["title"], p["title"], p.get("url"), p.get("date")))


def load_usage():
    """Measured tokens per session from data/usage.json (filled by tools/record_usage.py from the sessions' own usage).
    The dollar figures in that file are an API-price equivalent for comparison only; nothing here is billed."""
    path = os.path.join(ROOT, "data", "usage.json")
    if not os.path.exists(path):
        return {}
    keys = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    return {r["session"]: sum(r.get(k, 0) for k in keys) for r in json.load(open(path, encoding="utf-8"))["runs"]}


def write_review(con):
    """Events that need Diamant's decision, as a small file instead of an AI run."""
    rows = [json.loads(p) for (p,) in con.execute("select payload from outbox where status='review' order by id desc limit 30")]
    out = [{k: r.get(k) for k in ("event_id", "title", "source", "published", "score")} for r in rows]
    path = os.path.join(ROOT, "data", "review.json")
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    new = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    if new != old:
        open(path, "w", encoding="utf-8").write(new)


def main():
    cfg, sources = load("config.json"), load("sources.json")
    con = db_open(os.path.join(ROOT, "data", "state.db"))
    sync_published(con)
    m = Monitor(con, cfg, sources, usage=load_usage())
    stats = m.run()
    write_review(con)
    con.commit()
    print(json.dumps(stats))
    if m.attention:
        print("ATTENTION: " + " | ".join(m.attention))
        sys.exit(2)


if __name__ == "__main__":
    main()
