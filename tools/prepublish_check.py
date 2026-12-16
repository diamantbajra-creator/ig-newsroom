"""Kontroll i detyrueshëm para publikimit: vitet dhe datat.

Çdo sllajd deklaron periudhën e të dhënave (data_years) që vjen nga burimi,
jo nga data e publikimit. Kontrolli bllokon postimin kur:
  1. një sllajd nuk e deklaron periudhën e të dhënave;
  2. sllajdi nuk e tregon periudhën e të dhënave në tekst ("TË DHËNAT: 2025");
  3. në një sllajd ose në caption del një vit që nuk është periudhë e të dhënave
     (data e publikimit lejohet vetëm e shënuar si "botuar dd.mm.yyyy");
  4. data "botuar" nuk përputhet me datën e publikimit të burimit të atij sllajdi;
  5. viti i të dhënave është pas datës së publikimit të burimit.
Përdorimi: python3 prepublish_check.py spec.json   (exit 1 = mos publiko)
"""
import html, json, re, sys

YEAR = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")
BOTUAR = re.compile(r"botuar\s+(\d{2})\.(\d{2})\.(\d{4})", re.I)
BARE_DATE = re.compile(r"(?<!\d)\d{1,2}\.\d{1,2}\.(19|20)\d{2}(?!\d)")


def text_of(markup):
    t = re.sub(r"<style.*?</style>", " ", markup, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t))


def label(years):
    ys = sorted(set(years))
    return str(ys[0]) if len(ys) == 1 else f"{ys[0]}–{ys[-1]}"


def check(spec):
    errs = []
    all_years = set()
    for n, sl in enumerate(spec["slides"], 1):
        pub = sl.get("source_published") or spec.get("source_published")
        if not pub or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub):
            errs.append(f"sllajdi {n}: source_published mungon ose nuk është YYYY-MM-DD"); continue
        py, pm, pd = pub.split("-")
        ys = [int(y) for y in sl.get("data_years") or []]
        if not ys:
            errs.append(f"sllajdi {n}: data_years mungon"); continue
        all_years |= set(ys)
        if max(ys) > int(py):
            errs.append(f"sllajdi {n}: viti i të dhënave {max(ys)} është pas publikimit të burimit {pub}")
        t = text_of(sl["html"])
        if f"TË DHËNAT: {label(ys)}" not in t.upper():
            errs.append(f"sllajdi {n}: nuk e tregon 'TË DHËNAT: {label(ys)}'")
        for d, m, y in BOTUAR.findall(t):
            if (y, m, d) != (py, pm, pd):
                errs.append(f"sllajdi {n}: 'botuar {d}.{m}.{y}' nuk përputhet me publikimin e burimit {pub}")
        rest = BOTUAR.sub(" ", t)
        if BARE_DATE.search(rest):
            errs.append(f"sllajdi {n}: datë pa etiketë '{BARE_DATE.search(rest).group(0)}' (lejohet vetëm 'botuar dd.mm.yyyy' e burimit)")
        bad = sorted({int(y) for y in YEAR.findall(rest)} - set(ys))
        if bad:
            errs.append(f"sllajdi {n}: vite që nuk janë periudha e të dhënave: {bad} (lejohen {sorted(set(ys))})")
    cap = BOTUAR.sub(" ", spec.get("caption", ""))
    cap = re.sub(r"\b(ddn-\d{8}-\d+|https?://\S+|\S+\.(?:pdf|html?)\S*)", " ", cap)
    bad = sorted({int(y) for y in YEAR.findall(cap)} - all_years)
    if bad:
        errs.append(f"caption: vite që nuk janë te të dhënat: {bad}")
    return errs


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    errs = check(spec)
    for e in errs:
        print("BLLOKUAR:", e)
    print("OK: vitet përputhen me burimin" if not errs else f"{len(errs)} gabime. Mos publiko.")
    sys.exit(1 if errs else 0)
