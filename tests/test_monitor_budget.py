"""Budget/exit-code regression tests: only in-memory SQLite and fake callbacks."""
import datetime as dt
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "monitor"))
import monitor as M


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.con = M.db_open(":memory:")
        self.addCleanup(self.con.close)
        self.cfg = M.load("config.json")
        self.cfg["budget"] = {"max_fires_per_day": 1, "max_fires_per_month": 60}
        self.t = dt.datetime(2026, 12, 17, 12, tzinfo=dt.timezone.utc)
        self.logs, self.calls = [], []
        self.result = (True, "fake-session")

    def fake_fire(self, payload):
        self.calls.append(payload)
        return self.result

    def put(self, status="pending", created="2026-12-16T12:00:00Z", attempts=0, sent_at=None):
        self.con.execute(
            "insert into outbox(event_id,payload,status,created,attempts,sent_at) values(1,'{}',?,?,?,?)",
            (status, created, attempts, sent_at))
        self.con.commit()

    def run_monitor(self, sources=(), fetch=None):
        m = M.Monitor(self.con, self.cfg, sources, fetch=fetch, fire=self.fake_fire,
                      clock=lambda: self.t, log=self.logs.append)
        m.run()
        return m

    def run_main(self, m):
        # The actual CLI result is used by the workflow. No live database or network.
        with patch.object(M, "load", side_effect=[self.cfg, []]), \
             patch.object(M, "db_open", return_value=self.con), \
             patch.object(M, "sync_published"), \
             patch.object(M, "Monitor", return_value=m), \
             patch.object(m, "run", return_value=m.stats), redirect_stdout(io.StringIO()):
            return M.main()

    def test_daily_budget_success_and_persisted_queue(self):
        self.put("sent", created=M.iso(self.t))
        self.put()
        self.put("retry", attempts=2)
        m = self.run_monitor()
        self.assertEqual(self.calls, [])
        self.assertEqual(m.stats["budget_waiting"], 2)
        self.assertEqual(m.stats["budget_reason"], "daily")
        self.assertEqual(self.run_main(m), 0)
        self.assertEqual(self.con.execute("select status, attempts from outbox order by id").fetchall(),
                         [("sent", 0), ("pending", 0), ("retry", 2)])
        m = self.run_monitor()
        self.assertEqual(self.run_main(m), 0)
        self.assertEqual(sum("WARNING:" in line for line in self.logs), 1)

    def test_backlog_uses_dispatch_day_and_resumes_within_limit(self):
        self.put()
        self.put()
        m = self.run_monitor()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(m.stats["budget_waiting"], 1)
        self.assertEqual(self.con.execute("select sent_at from outbox where status='sent'").fetchone()[0], M.iso(self.t))
        self.run_monitor()
        self.assertEqual(len(self.calls), 1)
        self.t += dt.timedelta(days=1)
        m = self.run_monitor()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(m.stats["budget_waiting"], 0)

    def test_monthly_budget_success_and_next_month_resumes(self):
        self.cfg["budget"]["max_fires_per_month"] = 1
        self.put("sent", created="2026-12-01T12:00:00Z")
        self.put()
        m = self.run_monitor()
        self.assertEqual(m.stats["budget_reason"], "monthly")
        self.assertEqual(self.run_main(m), 0)
        self.assertEqual(self.calls, [])
        self.t = dt.datetime(2027, 1, 1, 12, tzinfo=dt.timezone.utc)
        m = self.run_monitor()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(m.stats["budget_waiting"], 0)

    def test_auth_still_fails_and_retains_retry(self):
        self.put()
        self.result = (False, "auth")
        m = self.run_monitor()
        self.assertEqual(self.run_main(m), 2)
        self.assertEqual(self.con.execute("select status, attempts, last_error from outbox").fetchone(),
                         ("retry", 1, "auth"))

    def test_exhausted_retry_still_fails(self):
        self.put("retry", attempts=5)
        self.result = (False, "http 503")
        m = self.run_monitor()
        self.assertEqual(self.run_main(m), 2)
        self.assertEqual(self.con.execute("select status, attempts from outbox").fetchone(), ("failed", 6))

    def test_pause_still_sends_nothing(self):
        self.put()
        self.cfg["paused"] = True
        m = self.run_monitor()
        self.assertEqual(self.run_main(m), 2)
        self.assertEqual(self.calls, [])

    def test_source_http_failure_is_visible(self):
        src = [{"id": "fake-feed", "type": "rss", "tier": "primary", "url": "https://example.invalid/feed"}]
        m = self.run_monitor(src, lambda *_: (503, b"", None, None))
        self.assertEqual(m.stats["errors"], 1)
        self.assertIn("source error fake-feed: HTTP status 503", self.logs)
        self.assertEqual(self.calls, [])

    def test_legacy_database_additive_migration(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "test.db")
            with sqlite3.connect(path) as old:
                old.executescript(M.SCHEMA.replace(", sent_at text", ""))
                old.execute("insert into outbox(event_id,payload,status,created) values(1,'{}','sent',?)",
                            (M.iso(self.t),))
            old.close()
            for _ in range(2):
                con = M.db_open(path)
                try:
                    self.assertEqual(con.execute("select status,created,sent_at from outbox").fetchone(),
                                     ("sent", M.iso(self.t), None))
                    m = M.Monitor(con, self.cfg, [], fire=self.fake_fire)
                    self.assertEqual(m.budget_reason(self.t), "daily")
                finally:
                    con.close()


if __name__ == "__main__":
    unittest.main()
