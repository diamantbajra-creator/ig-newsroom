import datetime as dt
import os
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'monitor'))
import monitor as m


class RecoveryTests(unittest.TestCase):
    def test_recovery_once_and_explicit_rescan(self):
        con = m.db_open(":memory:")
        self.addCleanup(con.close)
        clock = lambda: dt.datetime(2026,12,18,18,tzinfo=dt.timezone.utc)
        mon = m.Monitor(con, {}, [], clock=clock)
        with patch.object(mon, "bootstrap_products"), patch.object(mon, "rescan") as scan, patch.object(mon, "flush"), patch.object(mon, "alerts"), patch.object(mon, "apply_outcomes"):
            mon.run()
            mon.run()
            scan.assert_called_once_with(24, clock())
            mon.run(rescan_hours=12)
            self.assertEqual(scan.call_count, 2)
            scan.assert_called_with(12, clock())

    def test_missing_token_no_success(self):
        with patch.dict(os.environ, {"ROUTINE_FIRE_TOKEN": ""}):
            with patch.object(m, "build_text", return_value="test"), patch.object(m.urllib.request, "urlopen") as request:
                self.assertEqual(m.fire_routine("{}"), (False, "auth"))
                request.assert_not_called()

    def test_missing_session_receipt_is_uncertain(self):
        with patch.dict(os.environ, {"ROUTINE_FIRE_TOKEN": "fake", "ROUTINE_FIRE_URL": "https://example.invalid"}):
            with patch.object(m, "build_text", return_value="test"), patch.object(m.urllib.request, "urlopen") as request:
                request.return_value.__enter__.return_value.read.return_value = b'{}'
                ok, result = m.fire_routine("{}")
                self.assertFalse(ok)
                self.assertTrue(result.startswith("uncertain"))
