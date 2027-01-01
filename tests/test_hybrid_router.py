import unittest
from hybrid.router import Capacity, Event, decide

R, H, U = Capacity.READY, Capacity.HELD, Capacity.UNKNOWN


class HybridRouterTests(unittest.TestCase):
    def test_breaking_prefers_chatgpt(self):
        d = decide(Event("one", "breaking", verified=True), R, R)
        self.assertEqual((d.action, d.provider), ("propose", "chatgpt"))
        self.assertEqual(d.idempotency_key, "newsroom:one")

    def test_normal_prefers_claude(self):
        self.assertEqual(decide(Event("one", "normal", verified=True), R, R).provider, "claude")

    def test_fallback_only_to_verified_capacity(self):
        self.assertEqual(decide(Event("one", "normal", verified=True), H, R).provider, "chatgpt")
        self.assertEqual(decide(Event("one", "normal", verified=True), H, U).action, "hold")

    def test_breaking_no_capacity_alerts(self):
        self.assertEqual(decide(Event("one", "breaking", verified=True), H, U).action, "alert_hold")

    def test_no_duplicate_after_dispatch(self):
        for status in ("processing", "dispatched", "uncertain"):
            self.assertEqual(decide(Event("one", "breaking", status, True), R, R).action, "reconcile")

    def test_terminal_states(self):
        for status in ("published", "scheduled", "draft_ready", "expired", "skipped"):
            self.assertEqual(decide(Event("one", "normal", status, True), R, R).action, "noop")

    def test_active_lease_blocks_second_owner(self):
        self.assertEqual(decide(Event("one", "breaking", verified=True, lease_active=True), R, R).action, "reconcile")

    def test_political_and_risk_are_not_auto_assigned(self):
        self.assertEqual(decide(Event("one", "review"), R, R).action, "review")
        self.assertEqual(decide(Event("one", "risk"), R, R).action, "alert")

    def test_unverified_news_needs_verification(self):
        self.assertEqual(decide(Event("one", "breaking"), R, R).action, "verify")

    def test_failed_run_needs_proven_safe_retry(self):
        self.assertEqual(decide(Event("one", "normal", "failed", True), R, R).action, "reconcile")
        self.assertEqual(decide(Event("one", "normal", "failed", True, False, "claude", True), R, R).provider, "chatgpt")

    def test_invalid_event_id(self):
        self.assertEqual(decide(Event("", "breaking", verified=True), R, R).action, "hold")


if __name__ == "__main__":
    unittest.main()
