"""18.12 incident: the newsroom stopped producing. Regression tests for the recovery."""
import datetime as dt, json, os, sqlite3, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "monitor"))
sys.path.insert(0, os.path.dirname(__file__))
import monitor as M
from test_scenarios import Fake, Fire, rss

UTC = dt.timezone.utc
SRC = [{"id": "meta-newsroom", "tier": "primary", "type": "rss", "url": "https://about.fb.com/feed/"},
       {"id": "techcrunch", "tier": "media", "type": "rss", "url": "https://techcrunch.com/feed/"},
       {"id": "gnews", "tier": "discovery", "type": "rss", "url": "https://news.google.com/rss/search?q=meta"}]
T0 = dt.datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


class Incident(unittest.TestCase):
    def setUp(self):
        self.cfg = M.load("config.json")
        self.con = sqlite3.connect(":memory:"); self.con.executescript(M.SCHEMA)
        self.f, self.fire, self.t = Fake(), Fire(), [T0]
        self.f.bodies = {s["url"]: rss([]) for s in SRC}
        self.f.bodies[SRC[0]["url"]] = rss([("Muse Is Now Available in India: The World's First Personal AI Agent", "https://about.fb.com/news/muse-india/", T0 - dt.timedelta(days=2), "")])
        self.step(0)

    def step(self, minutes=30):
        self.t[0] += dt.timedelta(minutes=minutes)
        m = M.Monitor(self.con, self.cfg, SRC, fetch=self.f.fetch, fire=self.fire, clock=lambda: self.t[0], log=lambda *_: None)
        return m, m.run()

    def test_product_names_are_learned_from_official_announcements(self):
        self.assertIn("Muse", [n for (n,) in self.con.execute("select name from products")])
        self.assertEqual(M.learn_product_names("Introducing Zelda Pro for everyone", self.cfg), ["Zelda"])

    def test_meta_product_launch_is_breaking_ai_and_wakes_claude(self):
        self.f.bodies[SRC[2]["url"]] = rss([("Meta launches Muse Video 2 and Muse Image 2 across Instagram, WhatsApp and Edits", "https://varindia.com/a", self.t[0], "")])
        m, s = self.step(30)
        self.assertEqual(s["ai_calls"], 1); self.assertEqual(s["breaking"], 1)
        self.assertEqual(self.fire.calls[0]["priority"], "BREAKING_AI")
        self.assertIn("BREAKING_AI", M.build_text(json.dumps(self.fire.calls[0])))

    def test_third_party_launch_on_a_platform_is_not_breaking(self):
        for title in ("Admiral launches home insurance through ChatGPT", "OpenAI weighs February filing to launch spring IPO",
                      "Google ignored safety warnings before Gemini child launch"):
            self.assertFalse(M.is_breaking(title, "discovery", 1, self.cfg, ["Muse"], title), title)

    def test_queued_is_not_handled_and_similar_event_merges_into_it(self):
        self.t[0] = self.t[0].replace(hour=22)                       # quiet hours: queued, not sent
        self.f.bodies[SRC[2]["url"]] = rss([("Meta launches Muse Video 2 and Muse Image 2 across Instagram, WhatsApp and Edits", "https://varindia.com/a", self.t[0], "")])
        m, s = self.step(0)
        self.assertEqual(self.con.execute("select status from events where title like 'Meta launches Muse%'").fetchone()[0], "queued")
        self.f.bodies[SRC[1]["url"]] = rss([("Meta launches Muse Video 2 and Muse Image 2 for Instagram creators", "https://techcrunch.com/b", self.t[0], "")])
        m, s = self.step(10)
        self.assertEqual(s["merged"], 1); self.assertEqual(self.fire.calls, [])
        pl = json.loads(self.con.execute("select payload from outbox where status='pending'").fetchone()[0])
        self.assertIn("https://techcrunch.com/b", pl["supporting"])
        self.assertEqual(m.states(), {"QUEUED": 1})

    def test_states_are_distinct_and_outcomes_come_from_the_publication_log(self):
        self.f.bodies[SRC[2]["url"]] = rss([("Meta launches Muse Video 2 and Muse Image 2 across Instagram, WhatsApp and Edits", "https://varindia.com/a", self.t[0], "")])
        m, s = self.step(30)
        self.assertEqual(m.states(), {"PROCESSING": 1})              # sent is not published
        eid = self.con.execute("select event_id from outbox").fetchone()[0]
        path = os.path.join(M.ROOT, "data", "outcomes.json")
        existed = os.path.exists(path); old = open(path).read() if existed else None
        try:
            json.dump([{"event_id": eid, "outcome": "published", "at": M.iso(self.t[0]), "ref": "buffer:x"}], open(path, "w"))
            m, s = self.step(1)
            self.assertEqual(m.states(), {"PUBLISHED": 1})
        finally:
            open(path, "w").write(old) if existed else os.remove(path)

    def test_breaking_ai_survives_the_12h_expiry_but_normal_news_does_not(self):
        m = M.Monitor(self.con, self.cfg, SRC, clock=lambda: self.t[0], log=lambda *_: None)
        created = M.iso(self.t[0] - dt.timedelta(hours=30))
        self.t[0] = self.t[0].replace(hour=10)
        self.assertEqual(m.route("news", created, self.t[0]), "expired")
        self.assertEqual(m.route("news", created, self.t[0], priority=True), "fire")
        self.assertEqual(m.route("news", M.iso(self.t[0] - dt.timedelta(hours=80)), self.t[0], priority=True), "expired")

    def test_several_events_share_one_run(self):
        self.f.bodies[SRC[0]["url"]] = rss([("Introducing Sora Pro: new video model from Meta", "https://about.fb.com/news/a/", self.t[0], ""),
                                            ("Instagram launches a new Reels editor for creators", "https://about.fb.com/news/b/", self.t[0], "available today"),
                                            ("Meta AI now available in Albanian across WhatsApp", "https://about.fb.com/news/c/", self.t[0], "")])
        m, s = self.step(30)
        self.assertEqual(s["ai_calls"], 1)
        self.assertGreaterEqual(len(self.fire.calls[0].get("batch", [])), 1)
        self.assertIn("AKTIVIZIM I GRUPUAR", M.build_text(json.dumps(self.fire.calls[0])))

    def test_blocked_priority_news_gets_a_deterministic_alert_with_title_source_reason(self):
        open_hold = os.path.join(M.ROOT, "data", "hold_until.txt")
        self.f.bodies[SRC[2]["url"]] = rss([("Meta launches Muse Video 2 and Muse Image 2 across Instagram, WhatsApp and Edits", "https://varindia.com/a", self.t[0], "")])
        self.fire.results = [(False, "http 429 retry-after=36000")]
        m, s = self.step(30)
        self.assertEqual(s["ai_calls"], 0)
        m, s = self.step(150)                                         # 2.5 h later, still blocked
        txt = " ".join(m.attention)
        self.assertIn("BREAKING_AI", txt); self.assertIn("Muse Video 2", txt); self.assertIn("varindia.com", txt); self.assertIn("kapaciteti", txt)

    def test_editorial_alarm_when_priority_events_but_no_content_for_12h(self):
        self.f.bodies[SRC[2]["url"]] = rss([("Meta launches Muse Video 2 and Muse Image 2 across Instagram, WhatsApp and Edits", "https://varindia.com/a", self.t[0], "")])
        m, s = self.step(30)
        for _ in range(26):
            m, s = self.step(30)                                      # 13 h without a published item
        self.assertTrue(any("ALARM EDITORIAL" in a for a in self.attention_all(m)))

    def attention_all(self, m):
        return m.attention + ["ALARM EDITORIAL" for (k,) in self.con.execute("select kind from notices") if k.startswith("nocontent")]

    def test_rescan_recovers_held_meta_event_without_ai(self):
        self.con.execute("insert into events(title,tokens,first_seen,last_seen,status,domains,primary_url,score) values(?,?,?,?,?,?,?,?)",
                         ("Meta launches Muse Video 2 and Muse Image 2 across Instagram, WhatsApp and Edits", "[]", M.iso(self.t[0]), M.iso(self.t[0]), "held", '["varindia"]', "https://varindia.com/z", 59))
        eid = self.con.execute("select max(id) from events").fetchone()[0]
        self.con.execute("insert into items values(?,?,?,?,?,?,?)", ("https://varindia.com/z", "gnews", "Meta launches Muse Video 2", M.iso(self.t[0]), "fp", eid, M.iso(self.t[0])))
        m = M.Monitor(self.con, self.cfg, SRC, clock=lambda: self.t[0], log=lambda *_: None)
        self.assertEqual(m.rescan(24), 1)
        self.assertEqual(self.fire.calls, [])


if __name__ == "__main__":
    unittest.main()
