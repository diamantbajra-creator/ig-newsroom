import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import prepublish_check as PC

def slide(head, body, foot, years, pub="2026-12-15"):
    return {"data_years": years, "source_published": pub,
            "html": f"<div class=kick><b>LAJM</b><span>{head}</span></div>{body}<div class=ft>Burimi: {foot}</div>"}

class Prepublish(unittest.TestCase):
    def test_old_carousel_is_blocked(self):
        # The 16.12.2026 post: publication date in the header, 2025 data underneath.
        spec = {"caption": "", "slides": [slide("15.12.2026", "<p>mosha 16 deri 74, 2025.</p>", "Eurostat, 2025", [2025])]}
        errs = PC.check(spec)
        self.assertTrue(any("datë pa etiketë" in e for e in errs))
        self.assertTrue(any("TË DHËNAT: 2025" in e for e in errs))

    def test_wrong_year_label_is_blocked(self):
        spec = {"caption": "", "slides": [slide("TË DHËNAT: 2026", "<p>Kosova 45%</p>", "Eurostat", [2025])]}
        self.assertTrue(PC.check(spec))

    def test_year_not_in_data_is_blocked(self):
        spec = {"caption": "", "slides": [slide("TË DHËNAT: 2025", "<p>në vitin 2026</p>", "Eurostat", [2025])]}
        self.assertTrue(any("[2026]" in e for e in PC.check(spec)))

    def test_future_data_year_is_blocked(self):
        spec = {"caption": "", "slides": [slide("TË DHËNAT: 2027", "", "Eurostat", [2027])]}
        self.assertTrue(any("pas publikimit" in e for e in PC.check(spec)))

    def test_caption_year_must_be_a_data_year(self):
        spec = {"caption": "Në 2024 ishte ndryshe.", "slides": [slide("TË DHËNAT: 2025", "", "Eurostat", [2025])]}
        self.assertTrue(any("caption" in e for e in PC.check(spec)))

    def test_labelled_publication_date_must_match_source(self):
        ok = {"caption": "", "slides": [slide("TË DHËNAT: 2026", "<p>botuar 15.12.2026</p>", "Eurostat", [2026])]}
        bad = {"caption": "", "slides": [slide("TË DHËNAT: 2026", "<p>botuar 16.12.2026</p>", "Eurostat", [2026])]}
        self.assertEqual(PC.check(ok), []); self.assertTrue(PC.check(bad))

    def test_corrected_carousel_passes(self):
        spec = {"caption": "Të dhënat e vitit 2025 për njerëzit; për firmat 2026, nga 20,0% në 2025.",
                "slides": [slide("TË DHËNAT: 2025", "<p>viti 2025</p>", "Eurostat (isoc_ai_iaiu)", [2025], "2026-06-05"),
                           slide("TË DHËNAT: 2025–2026", "<svg><text>2025</text><text>2026</text></svg>", "Eurostat, INSTAT", [2025, 2026])]}
        self.assertEqual(PC.check(spec), [])

if __name__ == "__main__":
    unittest.main()
