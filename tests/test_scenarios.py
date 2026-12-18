import datetime as dt, json, os, sqlite3, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "monitor"))
import monitor as M

T0 = dt.datetime(2026, 12, 16, 9, 0, tzinfo=dt.timezone.utc)


def rss(items):
    x = "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>{d.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>"
                f"<description>{s}</description></item>" for t, u, d, s in items)
    return f"<?xml version='1.0'?><rss><channel><title>x</title>{x}</channel></rss>".encode()


class Fake:
    def __init__(self):
        self.bodies, self.calls = {}, []

    def fetch(self, url, etag=None, lm=None):
        body = self.bodies.get(url, b"")
        tag = str(hash(body))
        if etag == tag:
            return 304, b"", tag, None
        return 200, body, tag, None


class Fire:
    def __init__(self, results=None):
        self.calls, self.results = [], list(results or [])

    def __call__(self, payload):
        self.calls.append(json.loads(payload))
        return self.results.pop(0) if self.results else (True, "https://claude.ai/code/session_x")


SRC = [{"id": "openai", "tier": "primary", "type": "rss", "url": "https://openai.com/news/rss.xml"},
       {"id": "verge", "tier": "media", "type": "rss", "url": "https://theverge.com/rss"},
       {"id": "telegrafi", "tier": "media", "type": "rss", "url": "https://telegrafi.com/feed/"},
       {"id": "anthropic", "tier": "primary", "type": "links", "url": "https://www.anthropic.com/news",
        "pattern": r"^https://www\.anthropic\.com/news/[a-z0-9-]+$"}]
OLD = [("Our approach to safety research", "https://openai.com/index/old-post/", T0 - dt.timedelta(days=9), "")]


class Scenarios(unittest.TestCase):
    def setUp(self):
        self.cfg = M.load("config.json")
        self.cfg["budget"]["count_from"] = ""
        self.con = sqlite3.connect(":memory:"); self.con.executescript(M.SCHEMA)
        self.f, self.fire = Fake(), Fire()
        self.f.bodies = {SRC[0]["url"]: rss(OLD), SRC[1]["url"]: rss([]), SRC[2]["url"]: rss([]),
                         SRC[3]["url"]: b'<a href="/news/old-thing">An older Anthropic announcement here</a><nav><a href="/careers">Careers</a></nav>'}
        self.clock = [T0]
        self.step()  # baseline run

    def step(self, dt_min=30):
        self.clock[0] += dt.timedelta(minutes=dt_min)
        m = M.Monitor(self.con, self.cfg, SRC, fetch=self.f.fetch, fire=self.fire, clock=lambda: self.clock[0], log=lambda *_: None)
        return m, m.run()

    def test_1_nothing_new_zero_ai(self):
        m, s = self.step()
        self.assertEqual(s["ai_calls"], 0); self.assertEqual(self.fire.calls, [])
        self.assertEqual(s["not_modified"], 4)

    def test_1b_baseline_backlog_not_fired(self):
        self.assertEqual(self.fire.calls, [])

    def test_2_irrelevant_zero_ai(self):
        t = self.clock[0]
        self.f.bodies[SRC[1]["url"]] = rss([("Best headphone deals of the week", "https://theverge.com/deals/1", t, "discount"),
                                            ("Champions league recap", "https://theverge.com/sport/2", t, "")])
        self.f.bodies[SRC[3]["url"]] += b'<footer><a href="/news/old-thing?utm_source=x">An older Anthropic announcement here</a></footer>'
        m, s = self.step()
        self.assertEqual(self.fire.calls, []); self.assertEqual(s["ai_calls"], 0)

    def test_3_important_one_cycle(self):
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing Skydive: ChatGPT can now operate your Mac", "https://openai.com/index/meet-skydive/?utm_source=rss", t, "Available today for Pro users")])
        m, s = self.step()
        self.assertEqual(len(self.fire.calls), 1); self.assertGreaterEqual(self.fire.calls[0]["score"], 75)
        self.assertEqual(self.fire.calls[0]["source"], "https://openai.com/index/meet-skydive")
        text = M.build_text(json.dumps(self.fire.calls[0]))
        self.assertLess(len(text), 1500)

    def test_4_repeated_reports_no_extra_calls(self):
        self.test_3_important_one_cycle()
        t = self.clock[0]
        self.f.bodies[SRC[1]["url"]] = rss([("OpenAI's Skydive lets ChatGPT operate your Mac", "https://theverge.com/ai/skydive", t, "")])
        self.f.bodies[SRC[2]["url"]] = rss([("ChatGPT Skydive: OpenAI lets ChatGPT operate your Mac", "https://telegrafi.com/skydive", t, "")])
        m, s = self.step()
        self.assertEqual(len(self.fire.calls), 1)
        self.clock[0] += dt.timedelta(minutes=180)  # past the minimum gap between runs
        # a material update (EU availability) may refire once
        self.f.bodies[SRC[1]["url"]] += b""
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing Skydive: ChatGPT can now operate your Mac", "https://openai.com/index/meet-skydive/", t, ""),
                                                  ("Skydive now available in Europe: ChatGPT can operate your Mac", "https://openai.com/index/skydive-europe/", self.clock[0], "now available in the EEA")])
        m, s = self.step()
        self.assertEqual(len(self.fire.calls), 2)
        self.assertIn("material-update", self.fire.calls[1]["reasons"])

    def test_4b_already_published_topic_not_fired(self):
        self.con.execute("insert into published values('p1','ChatGPT Skydive operate your Mac','x','2026-12-15')")
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Skydive: ChatGPT can operate your Mac", "https://openai.com/index/skydive-2/", t, "")])
        m, s = self.step()
        self.assertEqual(self.fire.calls, [])

    def test_5_fire_failure_retries_without_regeneration(self):
        self.fire.results = [(False, "http 503"), (True, "https://claude.ai/code/session_ok")]
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/gpt-6-4/", t, "rolling out")])
        m, s = self.step()
        self.assertEqual(s["fired"], 0); self.assertEqual(len(self.fire.calls), 1)
        m, s = self.step(30)  # 30 min later the capacity back-off (60 min) still holds: no retry
        self.assertEqual(s["fired"], 0); self.assertEqual(len(self.fire.calls), 1)
        m, s = self.step(60)  # back-off over; outbox retried with identical payload
        self.assertEqual(s["fired"], 1); self.assertEqual(self.fire.calls[0], self.fire.calls[1])
        m, s = self.step()
        self.assertEqual(len(self.fire.calls), 2)

    def test_6_risk_pauses_and_notifies(self):
        open(os.path.join(M.ROOT, "PAUSED"), "w").close()
        try:
            t = self.clock[0]
            self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/gpt-6-4/", t, "")])
            m, s = self.step()
            self.assertEqual(self.fire.calls, []); self.assertTrue(m.attention)
        finally:
            os.remove(os.path.join(M.ROOT, "PAUSED"))
        m, s = self.step()  # unpaused: queued event goes out once
        self.assertEqual(len(self.fire.calls), 1)

    def test_6b_risk_event_forces_activation(self):
        t = self.clock[0]
        self.f.bodies[SRC[1]["url"]] = rss([("Instagram outage hits scheduling tools; Content Publishing API errors", "https://theverge.com/ig-outage", t, "")])
        m, s = self.step()
        self.assertEqual(len(self.fire.calls), 1); self.assertEqual(self.fire.calls[0]["kind"], "risk")

    def test_7_budget_cap(self):
        self.cfg["budget"]["max_fires_per_day"] = 1; self.cfg["budget"]["priority_extra_per_day"] = 0
        t = self.clock[0]
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Introducing GPT-6.4 for all ChatGPT users", "https://openai.com/index/gpt-6-4/", t, "")])
        m, s = self.step(); self.assertEqual(len(self.fire.calls), 1)
        self.f.bodies[SRC[0]["url"]] = rss(OLD + [("Instagram launches a new Reels editor for creators", "https://openai.com/index/reels-editor/", t, "")])
        m, s = self.step(); self.assertEqual(len(self.fire.calls), 1); self.assertTrue(m.attention)   # daily pacing reached: waits, notifies

    def test_kosovo_first_scoring(self):
        cfg, t = self.cfg, T0
        ks_tech = M.score_event("Kosova lanson platformën digjitale për bizneset, BQK prezanton pagesat e reja", "media", cfg, t, 1, t)[0]
        ks_politics = M.score_event("Kuvendi i Kosovës mbledh seancën e radhës për zgjedhjet", "media", cfg, t, 1, t)[0]
        al_tech = M.score_event("Shqipëria lanson platformën digjitale për bizneset", "media", cfg, t, 1, t)[0]
        self.assertGreaterEqual(ks_tech, 75)      # Kosovo + economy/tech: activates
        self.assertLess(ks_politics, 50)          # Kosovo politics, no tech/economy: ignored
        self.assertLess(al_tech, ks_tech)         # Albania ranks below Kosovo
        self.assertLess(al_tech, 75)

    def test_political_institutional_not_auto_activated(self):
        cfg, t = self.cfg, T0
        gov = M.score_event("Qeveria e Kosovës miraton akcizën e re për veturat, Murati prezanton normat", "media", cfg, t, 3, t)
        self.assertLess(gov[0], 75); self.assertIn("political-25", gov[1])
        tech = M.score_event("Kosova lanson platformën digjitale për bizneset, BQK prezanton pagesat e reja", "media", cfg, t, 1, t)[0]
        self.assertGreaterEqual(tech, 75)

    def test_review_flag_in_payload_text(self):
        txt = M.build_text(json.dumps({"event_id": 1, "kind": "review", "score": 80, "reasons": [], "title": "Qeveria miraton",
                                        "source": "https://x", "published": "", "excerpt": "", "supporting": []}))
        self.assertIn("REQUIRES_MANUAL_REVIEW", txt)

if __name__ == "__main__":
    unittest.main(verbosity=2)
