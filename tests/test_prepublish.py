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

    def test_photo_needs_one_image_and_same_rules(self):
        one = slide("TË DHËNAT: 2025", "<p>Kosova 45%</p>", "Eurostat", [2025])
        self.assertEqual(PC.check({"format": "photo", "caption": "", "slides": [one]}), [])
        self.assertTrue(PC.check({"format": "photo", "caption": "", "slides": [one, one]}))
        old = slide("15.12.2026", "<p>Kosova 45%</p>", "Eurostat", [2025])
        self.assertTrue(PC.check({"format": "photo", "caption": "", "slides": [old]}))

    def reel(self, **kw):
        r = {"format": "reel", "data_years": [2025], "source_published": "2026-06-05", "badge": "TË DHËNAT: 2025",
             "cards": [{"text": "45% NË KOSOVË"}, {"text": "33% NË BE"}], "script": "Në vitin 2025, 45%.", "caption": "Të dhënat 2025."}
        r.update(kw); return r

    def test_reel_passes_and_blocks(self):
        self.assertEqual(PC.check(self.reel()), [])
        self.assertTrue(PC.check(self.reel(badge="15.12.2026")))                     # publish date as badge
        self.assertTrue(PC.check(self.reel(script="Në vitin 2026, 45%.")))           # wrong year spoken
        self.assertTrue(PC.check(self.reel(cards=[{"text": "KOSOVA 2026"}])))        # wrong year on screen
        self.assertTrue(PC.check(self.reel(cards=[])))
        mixed = self.reel(cards=[{"text": "45% NË KOSOVË"}, {"text": "FIRMAT BE 32,5%", "data_years": [2026]}])
        self.assertTrue(PC.check(mixed))                                             # 2026 card without its own label
        mixed["cards"][1]["text"] = "TË DHËNAT: 2026 · FIRMAT BE 32,5%"
        self.assertEqual(PC.check(mixed), [])

if __name__ == "__main__":
    unittest.main()
