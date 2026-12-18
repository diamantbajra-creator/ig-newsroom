"""Token gate: the monitor must not wake Claude unless a new, relevant, authorised event exists."""
import datetime as dt, json, os, sqlite3, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "monitor"))
sys.path.insert(0, os.path.dirname(__file__))
import monitor as M
from test_scenarios import Fake, Fire, SRC, OLD, rss

UTC = dt.timezone.utc


class Gate(unittest.TestCase):
    def setUp(self, start=dt.datetime(2026, 12, 16, 8, 0, tzinfo=UTC)):  # 09:00 in Prishtina
        self.cfg = M.load("config.json")
        self.con = sqlite3.connect(":memory:"); self.con.executescript(M.SCHEMA)
        self.f, self.fire = Fake(), Fire()
        self.f.bodies = {SRC[0]["url"]: rss(OLD), SRC[1]["url"]: rss([]), SRC[2]["url"]: rss([]),
                         SRC[3]["url"]: b'<a href="/news/old-thing">An older Anthropic announcement here</a>'}
        self.clock = [start]
        self.step(0)  # baseline

    def step(self, minutes=30):
        self.clock[0] += dt.timedelta(minutes=minutes)
        m = M.Monitor(self.con, self.cfg, SRC, fetch=self.f.fetch, fire=self.fire, clock=lambda: self.clock[0], log=lambda *_: None)
        return m, m.run()

    def add(self, src, title, url, summary=""):
        self.f.bodies[SRC[src]["url"]] = rss(OLD + [(title, url, self.clock[0], summary)]) if src == 0 else \
            self.f.bodies[SRC[src]["url"]].replace(b"</channel>", rss([(title, url, self.clock[0], summary)]).split(b"<channel><title>x</title>")[1].replace(b"</channel></rss>", b"") + b"</channel>")

    def test_100_cycles_without_relevant_event_make_zero_ai_calls(self):
        noise = ["Best headphone deals of the week", "Champions league recap", "Horoscope for Tuesday",
                 "Podcast: how we hire engineers", "Kledja dhe Bejta shkëmbejnë puthje në shtëpinë e Big Brother",
                 "Policia arreston dy persona në Prizren", "Opinion: the future of the office chair"]
        total_calls = 0
        for i in range(100):
            if i % 3 == 0:  # every third cycle a feed changes, but only with noise
                t = self.clock[0]
                self.f.bodies[SRC[1]["url"]] = rss([(f"{noise[i % len(noise)]} #{i}", f"https://theverge.com/n/{i}", t, "")])
            m, s = self.step()
            total_calls += s["ai_calls"]
        self.assertEqual(total_calls, 0)
        self.assertEqual(self.fire.calls, [])

    def test_backlog_does_not_burst_after_midnight(self):
        # reproduces 17.12 01:24 UTC: 9 runs started in one minute from events queued the evening before
        self.clock[0] = dt.datetime(2026, 12, 16, 18, 0, tzinfo=UTC)
        titles = ["Introducing GPT-6.4 for all ChatGPT users", "Instagram launches a new Reels editor for creators",
                  "YouTube introduces AI dubbing for all creators", "TikTok launches a new monetization program",
                  "Anthropic releases Claude 6 with computer use"]
        items = [(t, f"https://openai.com/index/x{i}/", self.clock[0], "available today") for i, t in enumerate(titles)]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + items)
        m, s = self.step(0)
        self.assertEqual(s["ai_calls"], 1)                      # one run per cycle, not five
        for _ in range(12):                                     # until 00:24 UTC next day
            m, s = self.step(30)
        self.clock[0] = dt.datetime(2026, 12, 17, 0, 24, tzinfo=UTC)
        m, s = self.step(0)                                     # 01:24 in Prishtina: quiet hours
        self.assertEqual(s["ai_calls"], 0)
        self.clock[0] = dt.datetime(2026, 12, 17, 6, 7, tzinfo=UTC)
        m, s = self.step(0)                                     # 07:07 local, but events are >12h old
        self.assertEqual(s["ai_calls"], 0); self.assertGreater(s["expired"], 0)
        per_day = {}
        for (sent,) in self.con.execute("select sent_at from outbox where status='sent'"):
            per_day[sent[:10]] = per_day.get(sent[:10], 0) + 1
        self.assertTrue(all(v <= self.cfg["budget"]["max_fires_per_day"] for v in per_day.values()), per_day)

    def test_budget_counts_fire_day_not_queue_day(self):
        self.con.execute("insert into outbox(event_id,payload,status,created,sent_at,est_tokens) values(1,'{}','sent','2026-12-15T22:00:00Z','2026-12-16T06:00:00Z',1000000)")
        self.con.execute("insert into outbox(event_id,payload,status,created,sent_at,est_tokens) values(2,'{}','sent','2026-12-15T22:00:00Z','2026-12-16T03:00:00Z',1000000)")
        self.con.execute("insert into outbox(event_id,payload,status,created,sent_at,est_tokens) values(3,'{}','sent','2026-12-15T22:00:00Z','2026-12-16T00:30:00Z',1000000)")
        m = M.Monitor(self.con, self.cfg, SRC, clock=lambda: self.clock[0], log=lambda *_: None)
        self.assertIn(m.budget_ok(dt.datetime(2026, 12, 16, 12, 0, tzinfo=UTC)), ("limit", "cost"))   # 3 sent today
        self.assertEqual(m.budget_ok(dt.datetime(2026, 12, 17, 12, 0, tzinfo=UTC)), "ok")

    def test_one_run_per_cycle_and_minimum_gap(self):
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, ""),
                                                  ("YouTube introduces AI dubbing for all creators", "https://openai.com/index/b/", t, "")])
        m, s = self.step(0); self.assertEqual(s["ai_calls"], 1)
        m, s = self.step(30); self.assertEqual(s["ai_calls"], 0)      # 30 min later: gap not over
        m, s = self.step(150); self.assertEqual(s["ai_calls"], 1)     # 3 h after the first run

    def test_political_event_goes_to_review_without_ai(self):
        payload = {"event_id": 9, "kind": "review", "score": 80, "reasons": [], "title": "Qeveria miraton vendimin",
                   "source": "https://telegrafi.com/x", "published": "", "excerpt": "", "supporting": [], "domains": []}
        self.con.execute("insert into outbox(event_id,payload,created) values(9,?,?)", (json.dumps(payload), M.iso(self.clock[0])))
        m, s = self.step(0)
        self.assertEqual(self.fire.calls, []); self.assertEqual(s["review"], 1)
        self.assertEqual(self.con.execute("select status from outbox where event_id=9").fetchone()[0], "review")

    def test_same_product_reported_differently_wakes_claude_once(self):
        # Gemini Titanium came three times (deepmind, two Google News titles) and cost three runs on 17.12
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing Gemini Titanium for frontier cyber defense", "https://openai.com/index/t1/", t, "")])
        m, s = self.step(0); self.assertEqual(s["ai_calls"], 1)
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing Gemini Titanium for frontier cyber defense", "https://openai.com/index/t1/", t, ""),
                                                  ("Google launches Gemini Titanium cybersecurity model and two new Gemini Live voice models", "https://openai.com/index/t2/", t, "")])
        m, s = self.step(200); self.assertEqual(s["ai_calls"], 0); self.assertEqual(s["duplicates"], 1)

    def test_timeout_is_never_retried(self):
        self.fire.results = [(False, "uncertain timeout")]
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, "")])
        m, s = self.step(0)
        for _ in range(10):
            self.step(200)
        self.assertEqual(len(self.fire.calls), 1)

    def test_payload_carries_recent_topics(self):
        self.con.execute("insert into published values('p1','Kosova te Eurostat','x','2026-12-15')")
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, "")])
        self.step(0)
        txt = M.build_text(json.dumps(self.fire.calls[0]))
        self.assertIn("Kosova te Eurostat", txt); self.assertLess(len(txt), 2000)

    def test_growth_brief_line_is_appended_when_present(self):
        path = os.path.join(M.ROOT, "data", "growth_brief.txt")
        existed = os.path.exists(path)
        old = open(path, encoding="utf-8").read() if existed else None
        try:
            open(path, "w", encoding="utf-8").write("GROWTH 7d: reach 1200, follows 14; E2: radhazi B\nignored second line\n")
            txt = M.build_text(json.dumps({"event_id": 1, "kind": "news", "score": 80, "reasons": [], "title": "T",
                                           "source": "https://x", "published": "", "excerpt": "", "supporting": []}))
            self.assertTrue(txt.endswith("GROWTH 7d: reach 1200, follows 14; E2: radhazi B"))
        finally:
            if existed:
                open(path, "w", encoding="utf-8").write(old)
            else:
                os.remove(path)

    def test_token_share_cap_stops_new_runs_and_notifies(self):
        # measured usage of runs already fired this week leaves no room for another run: no AI, a notice, monitoring goes on
        for i, sid in enumerate(("session_a", "session_b")):
            self.con.execute("insert into outbox(event_id,payload,status,created,sent_at,session_url,est_tokens) values(?,?,?,?,?,?,?)",
                             (100 + i, "{}", "sent", "2026-12-14T09:00:00Z", "2026-12-14T09:00:00Z", "https://claude.ai/code/" + sid, 1000000))
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, "")])
        self.clock[0] += dt.timedelta(minutes=30)
        m = M.Monitor(self.con, self.cfg, SRC, fetch=self.f.fetch, fire=self.fire, clock=lambda: self.clock[0], log=lambda *_: None,
                      usage={"session_a": 6_000_000, "session_b": 6_500_000})  # 12.5M this week, week cap 12M
        s = m.run()
        self.assertEqual(s["ai_calls"], 0); self.assertEqual(self.fire.calls, [])
        self.assertEqual(s["new_items"], 1)          # monitoring still ran
        self.assertTrue(any("subscription" in a for a in m.attention))

    def test_unmeasured_runs_count_at_the_estimate(self):
        m = M.Monitor(self.con, self.cfg, SRC, log=lambda *_: None, usage={})
        self.con.execute("insert into outbox(event_id,payload,status,created,sent_at,session_url,est_tokens) values(1,'{}','sent','x','2026-12-16T05:00:00Z','https://claude.ai/code/s1',?)",
                         (self.cfg["budget"]["est_tokens_per_run"],))
        n, tok = m.used("2026-12-16T00:00:00Z")
        self.assertEqual((n, tok), (1, self.cfg["budget"]["est_tokens_per_run"]))

    def test_rate_limit_waits_for_retry_after_without_retries(self):
        self.fire.results = [(False, "http 429 retry-after=7200")]
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, "")])
        m, s = self.step(0)
        self.assertEqual(len(self.fire.calls), 1); self.assertTrue(any("waits until" in a or "waiting until" in a for a in m.attention))
        for _ in range(3):                                    # 30, 60, 90 minutes later: still inside the 2 h window
            m, s = self.step(30)
            self.assertEqual(s["ai_calls"], 0)
        self.assertEqual(len(self.fire.calls), 1)
        m, s = self.step(40)                                  # 130 minutes after the failure: window over, one retry
        self.assertEqual(len(self.fire.calls), 2); self.assertEqual(s["fired"], 1)

    def test_backoff_grows_and_resets_after_success(self):
        self.fire.results = [(False, "http 503"), (False, "http 503"), (True, "https://claude.ai/code/session_ok")]
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, "")])
        self.step(0)                                          # fail 1 -> hold 60 min
        self.step(61)                                         # fail 2 -> hold 120 min
        self.step(60)                                         # still held
        self.assertEqual(len(self.fire.calls), 2)
        m, s = self.step(61)                                  # success
        self.assertEqual(len(self.fire.calls), 3); self.assertEqual(s["fired"], 1)
        self.assertEqual(self.con.execute("select value from gate where key='hold_level'").fetchone()[0], "0")

    def test_manual_hold_file_pauses_activation_but_not_monitoring(self):
        path = os.path.join(M.ROOT, "data", "hold_until.txt")
        t = self.clock[0]
        open(path, "w").write(M.iso(t + dt.timedelta(days=1)))
        try:
            self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/a/", t, "")])
            m, s = self.step(0)
            self.assertEqual(self.fire.calls, []); self.assertEqual(s["new_items"], 1); self.assertEqual(s["held_for_capacity"], 1)
        finally:
            os.remove(path)
        m, s = self.step(30)
        self.assertEqual(len(self.fire.calls), 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
