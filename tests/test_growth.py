import datetime as dt, json, os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "growth"))
import metrics as g  # noqa: E402

CFG = json.load(open(os.path.join(os.path.dirname(g.__file__), "config.json"), encoding="utf-8"))
T0 = dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc)


def post(i, days_ago, tag, reach, shares=0, saves=0, follows=0, video=False):
    t = (T0 - dt.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": "p%d" % i, "text": "t%d" % i, "sentAt": t, "dueAt": t, "tags": [{"name": tag}] if tag else [],
            "assets": [{"type": "video"}] if video else [{"type": "image"}, {"type": "image"}],
            "metrics": [{"type": "reach", "value": reach}, {"type": "shares", "value": shares},
                        {"type": "saves", "value": saves}, {"type": "follows", "value": follows}]}


class Growth(unittest.TestCase):
    def test_snapshots_once(self):
        s = g.update_store({}, [post(1, 4, None, 100)], CFG, T0)
        self.assertEqual(set(s["p1"]["snapshots"]), {"24", "72"})
        s = g.update_store(s, [post(1, 4, None, 500)], CFG, T0)
        self.assertEqual(s["p1"]["snapshots"]["72"]["reach"], 100)  # not overwritten
        self.assertEqual(s["p1"]["metrics"]["reach"], 500)

    def test_old_posts_ignored(self):
        s = g.update_store({}, [post(1, 30, None, 100)], CFG, T0)
        self.assertEqual(s, {})

    def test_next_arm_alternates_and_verdict(self):
        s = g.update_store({}, [post(1, 4, "E2-A-lajm", 1000, shares=1)], CFG, T0)
        self.assertEqual(g.experiments(s, CFG)["E2"]["next"], "B")
        ps = [post(i, 4, "E2-A-lajm", 1000, shares=1) for i in range(3)] + \
             [post(10 + i, 4, "E2-B-praktik", 1000, shares=5, saves=5) for i in range(3)]
        e = g.experiments(g.update_store({}, ps, CFG, T0), CFG)["E2"]
        self.assertTrue(e["complete"])
        self.assertEqual(e["verdict"], "B")

    def test_brief_and_report(self):
        s = g.update_store({}, [post(1, 2, None, 200, follows=1)], CFG, T0)
        rep, brief = g.report(s, CFG, {"history": [CFG["followers_baseline"]]}, g.experiments(s, CFG), T0)
        self.assertIn("follows/1k 5,0", brief)
        self.assertLess(len(brief), 600)
        self.assertIn("| carousel |", rep)


if __name__ == "__main__":
    unittest.main()
